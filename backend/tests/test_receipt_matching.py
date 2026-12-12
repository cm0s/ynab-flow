"""Receipt matching: scoring scenarios, ambiguity, refunds, partial shipments, user decisions, bank values."""
import json

from src.models import ImportRow, Receipt, ReceiptMatch
from src.receipts.matching import match_active_batches
from tests.swisscard_fixture import build, row


def receipt(env, merchant, total, day="2026-10-03", kind="purchase", items=None, reference="", card=""):
    r = Receipt(content_hash=f"{merchant}-{total}-{day}-{kind}-{reference}-{len(env.db.query(Receipt).all())}",
                status="extracted", kind=kind, merchant=merchant, purchase_date=day, total_milliunits=total,
                currency="CHF", items_json=json.dumps(items or []), reference=reference, card_hint=card)
    env.db.add(r)
    env.db.commit()
    return r


def upload(env, *specs):
    return env.upload(build([row(**s) for s in specs])).json()["rows"]


def matches(env, row_id):
    return {(m.receipt_id, m.state) for m in env.db.query(ReceiptMatch).filter_by(import_row_id=row_id)}


def test_card_purchase_posted_later_is_linked_with_its_signals(env):
    r = receipt(env, "Migros Online", 84900, card="7890")
    rows = upload(env, dict(date="06.10.2026", desc="Migros Online Zuerich", merchant="Migros Online", amount="84.90"))
    view = rows[0]["receipts"][0]                          # matched at upload
    assert view["receipt_id"] == r.id and view["state"] == "linked" and view["origin"] == "auto"
    assert set(view["signals"]) == {"amount", "date", "merchant", "card"} and view["score"] == 1.0


def test_amount_alone_is_only_a_candidate(env):
    r = receipt(env, "Some Other Shop", 84900, day="2026-09-10")
    rows = upload(env, dict(date="06.10.2026", desc="Migros Online Zuerich", merchant="Migros Online", amount="84.90"))
    assert matches(env, rows[0]["id"]) == {(r.id, "proposed")}
    assert rows[0]["receipts"][0]["signals"] == {"amount": 0.45}


def test_two_identical_orders_need_the_user(env):
    a = receipt(env, "Galaxus", 50000)
    b = receipt(env, "Galaxus", 50000)
    rows = upload(env, dict(date="05.10.2026", desc="Galaxus Order", merchant="Galaxus", amount="50.00"),
                  dict(date="05.10.2026", desc="Galaxus Order 2", merchant="Galaxus", amount="50.00"))
    for r in rows:
        assert matches(env, r["id"]) == {(a.id, "proposed"), (b.id, "proposed")}
    resp = env.client.post(f"/import-rows/{rows[0]['id']}/receipts", json={"receipt_id": b.id, "action": "link"})
    assert resp.status_code == 200
    assert [v["state"] for v in resp.json()["receipts"] if v["receipt_id"] == b.id] == ["linked"]


def test_refund_matches_only_the_inflow(env):
    refund = receipt(env, "Zalando", 25000, day="2026-10-08", kind="refund")
    rows = upload(env, dict(date="09.10.2026", desc="Zalando Refund", merchant="Zalando", amount="-25.00", dc="Credit"),
                  dict(date="09.10.2026", desc="Zalando", merchant="Zalando", amount="25.00"))
    inflow, outflow = sorted(rows, key=lambda r: -r["amount_milliunits"])
    assert matches(env, inflow["id"]) == {(refund.id, "linked")}
    assert inflow["receipts"][0]["kind"] == "refund"
    assert matches(env, outflow["id"]) == set()


def test_partial_shipment_offers_the_receipt_to_both_rows_with_item_splits(env):
    items = [{"description": "Monitor arm", "quantity": 1, "amount_milliunits": 50000},
             {"description": "Cable", "quantity": 1, "amount_milliunits": 30000},
             {"description": "Dock", "quantity": 1, "amount_milliunits": 40000}]
    order = receipt(env, "Digitec Galaxus", 120000, items=items)
    rows = upload(env, dict(date="05.10.2026", desc="Digitec Galaxus", merchant="Digitec Galaxus", amount="80.00"),
                  dict(date="07.10.2026", desc="Digitec Galaxus", merchant="Digitec Galaxus", amount="40.00"))
    big, small = sorted(rows, key=lambda r: r["amount_milliunits"])
    assert matches(env, big["id"]) == {(order.id, "proposed")} == {(order.id, s) for _, s in matches(env, small["id"])}
    for r in rows:
        env.client.post(f"/import-rows/{r['id']}/receipts", json={"receipt_id": order.id, "action": "link"})
    active = {r["id"]: r for r in env.client.get("/import-batches/plan-1/active").json()["rows"]}
    assert active[big["id"]]["receipts"][0]["state"] == active[small["id"]]["receipts"][0]["state"] == "linked"
    suggestion = active[big["id"]]["receipts"][0]["split_suggestion"]
    assert [(l["amount_milliunits"], l["memo"], l["origin"]) for l in suggestion] == \
        [(-50000, "Monitor arm", "receipt"), (-30000, "Cable", "receipt")]
    assert active[small["id"]]["receipts"][0]["split_suggestion"] == []      # one item: no split


def test_receipt_total_differing_from_bank_amount_keeps_the_bank_amount(env):
    items = [{"description": "Food", "quantity": 1, "amount_milliunits": 60000},
             {"description": "Soap", "quantity": 1, "amount_milliunits": 26000}]   # 86.00 before a 1.10 discount
    receipt(env, "Migros Online", 84900, items=items)
    rows = upload(env, dict(date="06.10.2026", desc="Migros Online", merchant="Migros Online", amount="84.90"))
    lines = rows[0]["receipts"][0]["split_suggestion"]
    assert sum(l["amount_milliunits"] for l in lines) == rows[0]["amount_milliunits"] == -84900
    assert "difference to bank amount" in lines[0]["memo"]


def test_decisions_never_change_bank_values_and_survive_rematching(env):
    r = receipt(env, "Migros Online", 84900)
    rows = upload(env, dict(date="06.10.2026", desc="Migros Online Zuerich", merchant="Migros Online", amount="84.90"))
    fields = ("date", "amount", "amount_milliunits", "account_id", "source_record_id", "reconciliation_state",
              "transfer_state", "write_state", "evidence_json", "original_memo")
    stored = env.db.get(ImportRow, rows[0]["id"])
    before = {f: getattr(stored, f) for f in fields}
    import_id = stored.source_record.import_id
    for action in ("unlink", "link", "reject"):
        assert env.client.post(f"/import-rows/{stored.id}/receipts", json={"receipt_id": r.id, "action": action}).status_code == 200
    match_active_batches(env.db)
    env.db.commit()
    env.db.refresh(stored)
    assert {f: getattr(stored, f) for f in fields} == before and stored.source_record.import_id == import_id
    assert matches(env, stored.id) == {(r.id, "rejected")}
    assert env.client.get("/import-batches/plan-1/active").json()["rows"][0]["receipts"] == []
    bad = env.client.post(f"/import-rows/{stored.id}/receipts", json={"receipt_id": r.id, "action": "delete"})
    assert bad.status_code == 422


def test_shipping_notice_supports_the_linked_purchase(env):
    order = receipt(env, "Digitec Galaxus", 120000, reference="R-2026-88412")
    notice = receipt(env, "Galaxus", None, day="2026-10-04", kind="shipping", reference="R-2026-88412")
    rows = upload(env, dict(date="05.10.2026", desc="Digitec Galaxus", merchant="Digitec Galaxus", amount="120.00"))
    views = {v["receipt_id"]: v for v in rows[0]["receipts"]}
    assert views[order.id]["role"] == "primary" and views[order.id]["state"] == "linked"
    assert views[notice.id]["role"] == "supporting"


# --- Receipt split suggestions: rounding gap, item categories, single category -----------------------------------

def _linked_view(env, r, amount, desc="Digitec Galaxus"):
    rows = upload(env, dict(date="19.11.2026", desc=desc, merchant=desc, amount=amount))
    env.client.post(f"/import-rows/{rows[0]['id']}/receipts", json={"receipt_id": r.id, "action": "link"})
    row = next(x for x in env.client.get("/import-batches/plan-1/active").json()["rows"] if x["id"] == rows[0]["id"])
    return next(v for v in row["receipts"] if v["receipt_id"] == r.id)


GALAXUS = [{"description": "Thermos TC Drinking Mug", "quantity": 1, "amount_milliunits": 15400},
           {"description": "ION Gearbag Changing Mat", "quantity": 1, "amount_milliunits": 47900},
           {"description": "Contribution climatique", "quantity": 1, "amount_milliunits": 220}]


def test_rounding_gap_up_to_five_cents_still_suggests_a_receipt_split(env):
    r = receipt(env, "Galaxus", 63520, day="2026-11-19", items=GALAXUS)
    lines = _linked_view(env, r, "63.50")["split_suggestion"]
    assert [l["amount_milliunits"] for l in lines] == [-15400, -47880, -220]
    assert "difference to bank amount" in lines[1]["memo"]
    assert "difference" not in lines[0]["memo"] + lines[2]["memo"]


def test_gap_above_five_cents_suggests_no_split(env):
    items = [{"description": "A", "quantity": 1, "amount_milliunits": 30000},
             {"description": "B", "quantity": 1, "amount_milliunits": 33600}]
    r = receipt(env, "Galaxus", 63600, day="2026-11-19", items=items)
    assert _linked_view(env, r, "63.50")["split_suggestion"] == []


def test_exact_fit_is_used_unchanged(env):
    r = receipt(env, "Galaxus", 63520, day="2026-11-19", items=GALAXUS)
    lines = _linked_view(env, r, "63.52")["split_suggestion"]
    assert [l["amount_milliunits"] for l in lines] == [-15400, -47900, -220]
    assert not any("difference" in l["memo"] for l in lines)


def test_rounding_gap_is_not_absorbed_across_currencies(env):
    r = receipt(env, "Galaxus", 63520, day="2026-11-19", items=GALAXUS)
    r.currency = "EUR"
    env.db.commit()
    rows = upload(env, dict(date="19.11.2026", desc="Digitec Galaxus", merchant="Digitec Galaxus", amount="63.50"))
    row = env.db.get(ImportRow, rows[0]["id"])
    row.currency = "CHF"
    from src.receipts.matching import suggestions
    assert suggestions(r, row) == ([], None)


def _categories(env):
    from src.models import Category
    env.db.add_all([Category(id="c2", category_group_id="g1", ynab_category_id="y-c2", name="Household"),
                    Category(id="c3", category_group_id="g1", ynab_category_id="y-c3", name="Gifts", deleted=True),
                    Category(id="c4", category_group_id="g1", ynab_category_id="y-c4", name="Kids")])
    env.db.commit()


def item(description, amount, category_id=None, source=None):
    out = {"description": description, "quantity": 1, "amount_milliunits": amount}
    if category_id:
        out.update(category_id=category_id, category_source=source)
    return out


def test_user_and_ai_item_categories_fill_the_split_lines(env):
    _categories(env)
    r = receipt(env, "Coop", 9000, day="2026-11-19", items=[item("Bread", 4000, "c1", "user"),
                                                            item("Soap", 3000, "c2", "ai"),
                                                            item("Toy", 2000)])
    lines = _linked_view(env, r, "9.00", desc="Coop")["split_suggestion"]
    assert [(l["amount_milliunits"], l["category_id"], l["memo"]) for l in lines] == \
        [(-4000, "c1", "Bread"), (-3000, "c2", "Soap"), (-2000, "", "Toy")]


def test_deleted_or_unknown_item_categories_are_left_empty(env):
    _categories(env)
    r = receipt(env, "Coop", 9000, day="2026-11-19", items=[item("Bread", 4000, "c1", "user"),
                                                            item("Card", 3000, "c3", "user"),
                                                            item("Toy", 2000, "nope", "ai")])
    lines = _linked_view(env, r, "9.00", desc="Coop")["split_suggestion"]
    assert [l["category_id"] for l in lines] == ["c1", "", ""]


def test_row_category_is_not_copied_onto_the_lines(env):
    _categories(env)
    r = receipt(env, "Coop", 9000, day="2026-11-19", items=[item("Bread", 4000, "c1", "user"),
                                                            item("Soap", 5000)])
    rows = upload(env, dict(date="19.11.2026", desc="Coop", merchant="Coop", amount="9.00"))
    assert env.client.patch("/import-rows", json={"updates": [{"id": rows[0]["id"], "edited_category": "Kids",
                                                            "edited_category_id": "c4"}]}).status_code == 200
    env.client.post(f"/import-rows/{rows[0]['id']}/receipts", json={"receipt_id": r.id, "action": "link"})
    row = next(x for x in env.client.get("/import-batches/plan-1/active").json()["rows"] if x["id"] == rows[0]["id"])
    assert row["edited_category_id"] == "c4"
    assert [l["category_id"] for l in row["receipts"][0]["split_suggestion"]] == ["c1", ""]


def test_lines_sharing_a_category_are_merged(env):
    _categories(env)
    r = receipt(env, "Coop", 9000, day="2026-11-19", items=[item("Bread", 4000, "c1", "user"),
                                                            item("Soap", 3000, "c2", "user"),
                                                            item("Milk", 2000, "c1", "ai")])
    lines = _linked_view(env, r, "9.00", desc="Coop")["split_suggestion"]
    assert [(l["amount_milliunits"], l["category_id"], l["memo"]) for l in lines] == \
        [(-6000, "c1", "Bread, Milk"), (-3000, "c2", "Soap")]
    assert sum(l["amount_milliunits"] for l in lines) == -9000


def test_one_shared_category_is_suggested_for_the_row_instead_of_a_split(env):
    _categories(env)
    galaxus = [dict(i, category_id="c4", category_source="user") for i in GALAXUS]
    r = receipt(env, "Galaxus", 63520, day="2026-11-19", items=galaxus)
    view = _linked_view(env, r, "63.50")
    assert view["split_suggestion"] == []
    assert view["category_suggestion"] == {"category_id": "c4", "category_name": "Kids"}


def test_one_shared_category_is_suggested_even_when_amounts_do_not_fit(env):
    _categories(env)
    r = receipt(env, "Galaxus", 99000, day="2026-11-19",
                items=[item("Mug", 15400, "c4", "user"), item("Mat", 83600, "c4", "ai")])
    view = _linked_view(env, r, "63.50")
    assert view["split_suggestion"] == []
    assert view["category_suggestion"]["category_id"] == "c4"


def test_no_row_category_when_some_items_are_uncategorized(env):
    _categories(env)
    r = receipt(env, "Coop", 9000, day="2026-11-19", items=[item("Bread", 4000, "c1", "user"),
                                                            item("Milk", 3000, "c1", "user"),
                                                            item("Toy", 2000)])
    view = _linked_view(env, r, "9.00", desc="Coop")
    assert view["category_suggestion"] is None
    assert [(l["amount_milliunits"], l["category_id"]) for l in view["split_suggestion"]] == [(-7000, "c1"), (-2000, "")]


def test_unreviewed_row_prediction_is_not_offered_back_as_the_receipt_category(env):
    r = receipt(env, "Metro Boutique", 139950, day="2026-12-05",
                items=[item("Abelli 2.0 veste bomber ouatee - Jet Black, XL", 139950)])
    rows = upload(env, dict(date="05.12.2026", desc="SP METRO BOUTIQUE", merchant="Metro Boutique", amount="139.95"))
    row = env.db.get(ImportRow, rows[0]["id"])
    row.category_id = row.edited_category_id = "c1"     # unreviewed prediction
    row.category = row.edited_category = "Groceries"
    row.status = "pending"
    env.db.commit()
    env.client.post(f"/import-rows/{row.id}/receipts", json={"receipt_id": r.id, "action": "link"})
    view = next(x for x in env.client.get("/import-batches/plan-1/active").json()["rows"] if x["id"] == row.id)
    linked = next(v for v in view["receipts"] if v["receipt_id"] == r.id)
    assert linked["category_suggestion"] is None and linked["split_suggestion"] == []
    detail = env.client.get(f"/receipts/{r.id}").json()
    assert [i["category_source"] for i in detail["items"]] == ["uncategorized"]


def _metro_view(env, items):
    r = receipt(env, "Metro Boutique", 139950, day="2026-12-05", items=items)
    return _linked_view(env, r, "139.95", desc="Metro Boutique")


def test_can_categorize_items_needs_ai_and_an_item_left_to_categorize(env, monkeypatch):
    from src.main import app
    app.state.ai_transport = None
    _categories(env)
    jacket = [item("Abelli 2.0 veste bomber", 139950)]
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert _metro_view(env, jacket)["can_categorize_items"] is False                       # AI off
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert _metro_view(env, jacket)["can_categorize_items"] is True                        # uncategorized item
    assert _metro_view(env, [item("Jacket", 139950, "c4", "ai")])["can_categorize_items"] is True   # AI may redo
    assert _metro_view(env, [item("Jacket", 139950, "c4", "user")])["can_categorize_items"] is False  # all yours


def _user_categorized_view(env, items):
    """A Metro Boutique receipt linked to a row the user set to Household (its items resolve to source *row*)."""
    r = receipt(env, "Metro Boutique", 139950, day="2026-12-05", items=items)
    rows = upload(env, dict(date="05.12.2026", desc="SP METRO BOUTIQUE", merchant="Metro Boutique", amount="139.95"))
    env.client.patch("/import-rows", json={"updates": [{"id": rows[0]["id"], "edited_category": "Household",
                                                     "edited_category_id": "c2"}]})
    env.client.post(f"/import-rows/{rows[0]['id']}/receipts", json={"receipt_id": r.id, "action": "link"})
    row = next(x for x in env.client.get("/import-batches/plan-1/active").json()["rows"] if x["id"] == rows[0]["id"])
    return r, next(v for v in row["receipts"] if v["receipt_id"] == r.id)


def test_transaction_offers_categorize_with_ai_although_the_user_chose_the_row_category(env, monkeypatch):
    from src.main import app
    app.state.ai_transport = None
    _categories(env)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    r, view = _user_categorized_view(env, [item("Running shoes", 139950)])
    assert view["can_categorize_items"] is True
    assert env.client.get(f"/receipts/{r.id}").json()["can_categorize_items"] is False    # details keep their rule
    _, view = _user_categorized_view(env, [item("Running shoes", 139950, "c4", "user")])
    assert view["can_categorize_items"] is False                                          # only your item choices
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _, view = _user_categorized_view(env, [item("Running shoes", 139950)])
    assert view["can_categorize_items"] is False                                          # AI off


def test_ai_categories_under_a_user_row_category_are_offered_as_suggestions(env):
    _categories(env)
    r, view = _user_categorized_view(env, [item("Running shoes", 139950, "c4", "ai")])
    assert view["category_suggestion"] == {"category_id": "c4", "category_name": "Kids"}
    assert [(i["category_name"], i["category_source"]) for i in env.client.get(f"/receipts/{r.id}").json()["items"]] \
        == [("Household", "row")]                                                         # still counted under the row
    _, view = _user_categorized_view(env, [item("Shoes", 100000, "c4", "ai"), item("Socks", 39950, "c1", "ai")])
    assert view["category_suggestion"] is None
    assert [(l["amount_milliunits"], l["category_id"]) for l in view["split_suggestion"]] == [(-100000, "c4"),
                                                                                          (-39950, "c1")]


# --- Memo suggestion: the item text when the receipt leads to one category, not a split ---

def test_memo_suggestion_for_one_item(env):
    _categories(env)
    view = _metro_view(env, [item("Running  shoes", 139950)])
    assert view["memo_suggestion"] == "Running shoes"


def test_memo_suggestion_for_items_sharing_one_category(env):
    _categories(env)
    r = receipt(env, "Coop", 6000, day="2026-11-19", items=[item("Bread", 4000, "c1", "ai"),
                                                            item("Milk", 2000, "c1", "user")])
    view = _linked_view(env, r, "6.00", desc="Coop")
    assert view["category_suggestion"]["category_id"] == "c1" and view["memo_suggestion"] == "Bread, Milk"


def test_no_memo_suggestion_when_a_split_is_suggested_or_categories_differ(env):
    _categories(env)
    r = receipt(env, "Coop", 6000, day="2026-11-19", items=[item("Bread", 4000, "c1", "ai"),
                                                            item("Soap", 2000, "c2", "ai")])
    view = _linked_view(env, r, "6.00", desc="Coop")
    assert view["split_suggestion"] and view["memo_suggestion"] is None
    r = receipt(env, "Coop", 9900, day="2026-11-20", items=[item("Bread", 4000), item("Soap", 2000)])
    assert _linked_view(env, r, "99.00", desc="Coop")["memo_suggestion"] is None          # no split, no category


def test_no_memo_suggestion_for_a_proposed_receipt_or_items_without_text(env):
    _categories(env)
    r = receipt(env, "Metro Boutique", 139950, day="2026-12-05", items=[item("Running shoes", 139950)])
    rows = upload(env, dict(date="05.12.2026", desc="SP METRO BOUTIQUE", merchant="Metro Boutique", amount="139.95"))
    env.client.post(f"/import-rows/{rows[0]['id']}/receipts", json={"receipt_id": r.id, "action": "unlink"})
    row = next(x for x in env.client.get("/import-batches/plan-1/active").json()["rows"] if x["id"] == rows[0]["id"])
    proposed = [v for v in row["receipts"] if v["receipt_id"] == r.id and v["state"] != "linked"]
    assert proposed and all(v["memo_suggestion"] is None for v in proposed)
    assert _metro_view(env, [item("", 139950)])["memo_suggestion"] is None
