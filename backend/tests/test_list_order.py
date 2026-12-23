"""Lists keep the same order on SQLite and PostgreSQL: the API sorts them itself (no reliance on insertion
order, and no SQL ORDER BY on names, whose collation differs between the two)."""
from src.models import Payee, Plan, Transaction


def test_payees_are_sorted_by_name_whatever_the_insertion_order(env):
    env.db.add_all([Payee(id=f"p-{name}", plan_id="plan-1", ynab_payee_id=f"y-{name}", name=name)
                    for name in ("zoo", "Apple", "migros", "Coop")])
    env.db.commit()
    names = [p["name"] for p in env.client.get("/plans/plan-1/payees").json()]
    assert names == ["Apple", "Coop", "migros", "Shop", "Transfer : Post", "zoo"]


def test_plans_with_the_same_amount_of_data_are_sorted_by_name(env):
    env.db.add_all([Plan(id="plan-a", ynab_plan_id="y-a", name="Zurich"), Plan(id="plan-z", ynab_plan_id="y-z", name="annex")])
    env.db.add(Transaction(id="t-1", plan_id="plan-1", account_id="acc-card", ynab_transaction_id="y-t-1",
                           date="2026-10-01", amount=-1000, cleared="cleared"))
    env.db.commit()
    assert [p["id"] for p in env.client.get("/plans").json()] == ["plan-1", "plan-z", "plan-a"]   # ids run opposite to the names
