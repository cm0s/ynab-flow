"""Bulk AI reading of receipts: selection, one run at a time, expiry, and the run itself (fake Claude only)."""
import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.ai.extract import ReceiptOut
from src.models import AIUsage, Base, Receipt, ReceiptAIJob
from src.receipts import reread_jobs as jobs
from tests.ai_fakes import FakeTransport, refusal

ORDER = ReceiptOut(is_receipt=True, merchant="Migros Online", reference="MO-1", kind="purchase",
                   purchase_date="2026-10-03", total="84.90", currency="CHF", items=[])


@pytest.fixture()
def factory(tmp_path):
    """A file database, so the run's session and a stop request use separate connections as in production."""
    engine = create_engine(f"sqlite:///{tmp_path / 'jobs.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


@pytest.fixture()
def db(factory):
    session = factory()
    yield session
    session.close()


@pytest.fixture()
def ai_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("AI_MAX_CONCURRENCY", "1")          # deterministic order


def add(db, n, status="candidate", **fields):
    receipts = [Receipt(content_hash=f"h-{status}-{i}-{datetime.utcnow().timestamp()}", status=status,
                        subject=f"Order {i}", sender="shop@example.com", message_date=f"2026-10-{10 + i:02d}",
                        text_excerpt="Order total CHF 84.90", items_json="[]", **fields) for i in range(n)]
    db.add_all(receipts)
    db.commit()
    return receipts


def start(db, receipts, model="claude-sonnet-5-5"):
    ids, left_out = jobs.resolve(db, [r.id for r in receipts])
    return jobs.start(db, ids, left_out, model)


def run(factory, db, job, transport):
    jobs.run(job.id, factory, transport)
    db.expire_all()
    return db.get(ReceiptAIJob, job.id)


# --- selection, one run at a time, expiry ---

def test_resolve_by_ids_and_by_filter_counts_skipped_messages(db):
    waiting = add(db, 3)
    skipped = add(db, 2, status="not_receipt")
    ids, left_out = jobs.resolve(db, [r.id for r in waiting + skipped] + [waiting[0].id, "missing"])
    assert set(ids) == {r.id for r in waiting} and len(ids) == 3 and left_out == 2
    ids, left_out = jobs.resolve(db, filters={"status": "candidate"})
    assert ids == [r.id for r in reversed(waiting)] and left_out == 0          # newest first, like the list
    ids, left_out = jobs.resolve(db, filters={})
    assert len(ids) == 3 and left_out == 2


def test_only_one_run_at_a_time_and_silent_runs_expire(db):
    receipts = add(db, 2)
    job = start(db, receipts)
    with pytest.raises(jobs.JobRefused, match="already running"):
        start(db, receipts)
    job.updated_at = datetime.utcnow() - timedelta(minutes=11)
    db.commit()
    assert jobs.active(db) is None
    assert job.status == "error" and "restarted" in job.message
    assert start(db, receipts).status == "running"
    with pytest.raises(jobs.JobRefused, match="Nothing to read"):
        jobs.start(db, [], 1, "claude-sonnet-5-5")


# --- the run ---

def test_run_reads_every_receipt_and_records_usage(factory, db, ai_env):
    receipts = add(db, 3)
    job = run(factory, db, start(db, receipts), FakeTransport(ORDER))
    assert (job.status, job.done, job.failed, job.total) == ("success", 3, 0, 3)
    assert job.message == "3 read, 0 failed."
    assert all(db.get(Receipt, r.id).status == "extracted" for r in receipts)
    assert all(db.get(Receipt, r.id).merchant == "Migros Online" for r in receipts)
    assert db.query(AIUsage).filter_by(purpose="extract").count() == 3


def test_refusal_leaves_that_receipt_unchanged_and_is_listed(factory, db, ai_env):
    receipts = add(db, 3)
    job = run(factory, db, start(db, receipts), FakeTransport(ORDER, refusal(), ORDER))
    assert (job.done, job.failed, job.status) == (2, 1, "success")
    errors = json.loads(job.errors_json)
    refused = db.get(Receipt, errors[0]["receipt_id"])
    assert refused.status == "candidate" and refused.merchant == ""
    assert errors[0]["label"] == refused.subject and "declined" in errors[0]["reason"]
    assert jobs.view(job)["errors"] == errors and jobs.view(job)["remaining"] == 0


def test_budget_reached_keeps_what_was_read(factory, db, ai_env, monkeypatch):
    # Each fake answer costs $0.004 with Sonnet 5.5; the first reservation is the $0.012 default estimate
    monkeypatch.setenv("AI_MONTHLY_BUDGET_USD", "0.03")
    receipts = add(db, 8)
    job = run(factory, db, start(db, receipts), FakeTransport(ORDER))
    assert job.budget_reached and job.done == 5 and job.failed == 0 and jobs.view(job)["remaining"] == 3
    assert "budget reached" in job.message and "3 not read" in job.message
    assert sum(db.get(Receipt, r.id).status == "candidate" for r in receipts) == 3


def test_stop_keeps_finished_receipts(factory, db, ai_env):
    receipts = add(db, 5)
    job = start(db, receipts)
    calls = []

    def answer(request, output_type):
        calls.append(1)
        if len(calls) == 2:                                   # the user stops during the second request
            with factory() as other:
                jobs.stop(other, other.get(ReceiptAIJob, job.id))
        return ORDER
    job = run(factory, db, job, FakeTransport(answer))
    assert (job.status, job.done) == ("stopped", 2) and len(calls) == 2
    assert job.message.startswith("Stopped: 2 read, 0 failed, 3 not read")
    assert sum(db.get(Receipt, r.id).status == "extracted" for r in receipts) == 2


def test_user_corrections_are_kept(factory, db, ai_env):
    receipt = add(db, 1, merchant="My corner shop", user_fields_json=json.dumps(["merchant"]))[0]
    run(factory, db, start(db, [receipt]), FakeTransport(ORDER))
    receipt = db.get(Receipt, receipt.id)
    assert receipt.merchant == "My corner shop" and receipt.total_milliunits == 84900


def test_reclassified_meanwhile_is_left_out(factory, db, ai_env):
    receipts = add(db, 2)
    job = start(db, receipts)
    receipts[0].status = "not_receipt"
    db.commit()
    job = run(factory, db, job, FakeTransport(ORDER))
    assert (job.done, job.total, job.left_out) == (1, 1, 1)


def test_ai_off_ends_the_run_with_the_reason(factory, db, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    receipts = add(db, 1)
    job = run(factory, db, start(db, receipts), None)
    assert job.status == "error" and "API key" in job.message
