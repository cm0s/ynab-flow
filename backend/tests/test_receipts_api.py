"""Receipt endpoints: status with no mailbox, fetch through a fake Bridge, unreachable Bridge."""
import pytest

from src.ai.extract import ReceiptOut
from src.main import app
from tests import mail_fixtures as fx
from tests.ai_fakes import FakeTransport
from tests.fake_imap import FakeAccount, FakeFolder, FakeImapServer


@pytest.fixture()
def no_ai(monkeypatch):
    for key in ("ANTHROPIC_API_KEY", "BRIDGE_MAILBOXES"):
        monkeypatch.setenv(key, "")
    app.state.ai_transport = None
    yield
    app.state.ai_transport = None


def test_status_and_fetch_without_mailbox(env, no_ai):
    status = env.client.get("/receipts/status").json()
    assert status["feature"]["enabled"] is False and status["mailboxes"] == [] and status["receipts"] == {}
    response = env.client.post("/receipts/fetch")
    assert response.status_code == 409 and "BRIDGE_MAILBOXES" in response.json()["detail"]


def test_fetch_through_fake_bridge_with_fake_ai(env, no_ai, monkeypatch, tmp_path):
    inbox = FakeFolder()
    inbox.add(fx.html_order())
    inbox.add(fx.newsletter())
    with FakeImapServer(tmp_path, {"me@proton.me": FakeAccount("bridge-pw", {"INBOX": inbox})}) as server:
        for key, value in {"BRIDGE_IMAP_PORT": str(server.port), "BRIDGE_MAILBOXES": "me",
                           "BRIDGE_ME_USER": "me@proton.me", "BRIDGE_ME_PASSWORD": "bridge-pw"}.items():
            monkeypatch.setenv(key, value)
        app.state.ai_transport = FakeTransport(ReceiptOut(
            is_receipt=True, merchant="Migros Online", reference="MO-551203", kind="purchase",
            purchase_date="2026-10-03", total="84.90", currency="CHF", items=[]))
        body = env.client.post("/receipts/fetch").json()
        assert (body["messages"], body["new_receipts"], body["not_receipts"]) == (2, 1, 1)
        assert body["receipts"] == {"extracted": 1, "not_receipt": 1}
        assert body["mailboxes"][0]["folders"][0]["last_fetch_at"]
        again = env.client.post("/receipts/fetch").json()
        assert again["messages"] == 0
    assert "bridge-pw" not in str(body) and "bridge-pw" not in env.client.get("/receipts/status").text


def test_unreachable_bridge_reports_plain_error(env, no_ai, monkeypatch):
    for key, value in {"BRIDGE_IMAP_PORT": "1", "BRIDGE_MAILBOXES": "me", "BRIDGE_ME_USER": "u",
                       "BRIDGE_ME_PASSWORD": "p"}.items():
        monkeypatch.setenv(key, value)
    body = env.client.post("/receipts/fetch").json()
    assert "Is Bridge running" in body["folders"][0]["error"]
    status = env.client.get("/receipts/status").json()
    assert "Is Bridge running" in status["mailboxes"][0]["folders"][0]["error"]


def test_fetch_links_receipts_to_the_active_import(env, no_ai, monkeypatch, tmp_path):
    from tests.swisscard_fixture import build, row
    uploaded = env.upload(build([row(date="06.10.2026", desc="Migros Online Zuerich", merchant="Migros Online",
                                     amount="84.90")])).json()["rows"][0]
    assert uploaded["receipts"] == []
    inbox = FakeFolder()
    inbox.add(fx.html_order())
    with FakeImapServer(tmp_path, {"me@proton.me": FakeAccount("pw", {"INBOX": inbox})}) as server:
        for key, value in {"BRIDGE_IMAP_PORT": str(server.port), "BRIDGE_MAILBOXES": "me",
                           "BRIDGE_ME_USER": "me@proton.me", "BRIDGE_ME_PASSWORD": "pw"}.items():
            monkeypatch.setenv(key, value)
        body = env.client.post("/receipts/fetch").json()
    assert body["matches"] == {"proposed": 0, "linked": 1}
    view = env.client.get("/import-batches/plan-1/active").json()["rows"][0]["receipts"][0]
    assert view["state"] == "linked" and view["merchant"] == "Migros Online" and view["mailboxes"] == ["me"]


# --- bulk AI read of receipts (background run) ---

def _candidates_from_fake_bridge(env, monkeypatch, server):
    """Fetch with AI off so the orders wait for AI, then turn the fake AI on."""
    for key, value in {"BRIDGE_IMAP_PORT": str(server.port), "BRIDGE_MAILBOXES": "me",
                       "BRIDGE_ME_USER": "me@proton.me", "BRIDGE_ME_PASSWORD": "pw"}.items():
        monkeypatch.setenv(key, value)
    assert env.client.post("/receipts/fetch").json()["receipts"]["candidate"] == 2
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    app.state.ai_transport = FakeTransport(ReceiptOut(
        is_receipt=True, merchant="Migros Online", reference="MO-551203", kind="purchase",
        purchase_date="2026-10-03", total="84.90", currency="CHF", items=[]))


def _two_orders():
    inbox = FakeFolder()
    inbox.add(fx.html_order())
    inbox.add(fx.message("Your Migros Online order", "Migros Online <noreply@migros.ch>",
                         html=fx.HTML_ORDER.replace("MO-551203", "MO-551204"), message_id="<o2@x>"))
    inbox.add(fx.newsletter())
    return inbox


def test_bulk_read_everything_waiting_for_ai_through_fake_bridge(env, no_ai, monkeypatch, tmp_path):
    from src.models import Receipt
    inbox = _two_orders()
    with FakeImapServer(tmp_path, {"me@proton.me": FakeAccount("pw", {"INBOX": inbox})}) as server:
        _candidates_from_fake_bridge(env, monkeypatch, server)
        body = {"filter": {"status": "candidate"}}
        estimate = env.client.post("/receipts/reread-jobs", json={**body, "estimate_only": True}).json()
        assert estimate["requests"] == 2 and estimate["left_out"] == 0 and estimate["model"] == "claude-sonnet-5-5"
        assert estimate["estimate_usd"] > 0 and "remaining_usd" in estimate
        server.commands.clear()
        response = env.client.post("/receipts/reread-jobs", json=body)
        assert response.status_code == 202 and response.json()["total"] == 2
        job = env.client.get("/receipts/reread-jobs/current").json()["job"]
        assert (job["status"], job["done"], job["failed"], job["remaining"]) == ("success", 2, 0, 0)
        assert server.verbs().count("LOGIN") == 1                       # one Bridge login for the whole run
    env.db.expire_all()
    assert {r.status for r in env.db.query(Receipt).all()} == {"extracted", "not_receipt"}
    assert env.client.get(f"/receipts/reread-jobs/{job['id']}").json()["id"] == job["id"]


def test_bulk_read_by_ids_leaves_out_skipped_messages(env, no_ai, monkeypatch, tmp_path):
    from src.models import Receipt
    inbox = _two_orders()
    with FakeImapServer(tmp_path, {"me@proton.me": FakeAccount("pw", {"INBOX": inbox})}) as server:
        _candidates_from_fake_bridge(env, monkeypatch, server)
        ids = [r.id for r in env.db.query(Receipt).all()]
        estimate = env.client.post("/receipts/reread-jobs", json={"receipt_ids": ids, "estimate_only": True}).json()
        assert (estimate["requests"], estimate["left_out"]) == (2, 1)
        job = env.client.post("/receipts/reread-jobs", json={"receipt_ids": ids}).json()
        assert job["left_out"] == 1


def test_bulk_read_refusals(env, no_ai, monkeypatch):
    from src.main import receipt_fetch_lock
    from src.models import Receipt, ReceiptAIJob
    receipt = Receipt(content_hash="h", status="candidate", items_json="[]", text_excerpt="Total CHF 5.00")
    env.db.add(receipt)
    env.db.commit()
    body = {"receipt_ids": [receipt.id]}
    assert env.client.post("/receipts/reread-jobs", json={}).status_code == 422
    response = env.client.post("/receipts/reread-jobs", json=body)
    assert response.status_code == 409 and "API key" in response.json()["detail"]          # AI is off
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    app.state.ai_transport = FakeTransport(ReceiptOut(is_receipt=False, merchant="", reference="", kind="purchase",
                                                      purchase_date="", total="", currency="", items=[]))
    assert receipt_fetch_lock.acquire(blocking=False)
    try:
        response = env.client.post("/receipts/reread-jobs", json=body)
        assert response.status_code == 409 and "fetch is running" in response.json()["detail"]
    finally:
        receipt_fetch_lock.release()
    running = ReceiptAIJob(status="running", total=1, receipt_ids_json="[]")
    env.db.add(running)
    env.db.commit()
    response = env.client.post("/receipts/reread-jobs", json=body)
    assert response.status_code == 409 and "already running" in response.json()["detail"]
    for key, value in {"BRIDGE_MAILBOXES": "me", "BRIDGE_ME_USER": "u", "BRIDGE_ME_PASSWORD": "p"}.items():
        monkeypatch.setenv(key, value)
    response = env.client.post("/receipts/fetch")                                           # no fetch during a run
    assert response.status_code == 409 and "bulk AI read" in response.json()["detail"]
    stopped = env.client.post(f"/receipts/reread-jobs/{running.id}/stop").json()
    assert stopped["status"] == "stopping"
    assert env.client.get("/receipts/reread-jobs/missing").status_code == 404
