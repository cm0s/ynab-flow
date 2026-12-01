"""Bulk AI reading of receipts as a background run with observable progress.

One run at a time. The run reads each mailbox over one Bridge connection, sends
AI requests in parallel (``ai_max_concurrency``), and stores each receipt and
re-matches it as soon as its answer arrives, on the run's own thread: worker
threads never touch the database session. A stop, a reached budget or a server
restart therefore keeps every receipt already read. A run that stops reporting
progress is marked interrupted.
"""

import json
import logging
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from typing import Callable, List, Optional, Tuple

from sqlalchemy.orm import Session

from src import settings as app_settings
from src.ai.client import AIClient, AIDisabled, AIError, BudgetExceeded, Transport
from src.ai.extract import extract_receipt
from src.mail.extract import analyze
from src.mail.fetch import ConnectionCache, Connector, apply_reread, load_message
from src.mail.imap_source import MailError, connect as imap_connect
from src.models import Receipt, ReceiptAIJob
from src.receipts.browse import filtered_query
from src.receipts.matching import rematch_receipt

logger = logging.getLogger(__name__)

ACTIVE = ("running", "stopping")
EXPIRE_AFTER = timedelta(minutes=10)
MAX_ERRORS = 200


class JobRefused(Exception):
    """A run cannot start now; the message says why."""


def resolve(db: Session, receipt_ids: Optional[List[str]] = None, filters: Optional[dict] = None) -> Tuple[List[str], int]:
    """The receipts to read (newest first) and how many selected messages are left out as not receipts."""
    if filters is not None:
        receipts = filtered_query(db, **filters).all()
    else:
        wanted = list(dict.fromkeys(receipt_ids or []))
        found = {r.id: r for r in db.query(Receipt).filter(Receipt.id.in_(wanted)).all()} if wanted else {}
        receipts = [found[i] for i in wanted if i in found]
    ids = [r.id for r in receipts if r.status != "not_receipt"]
    return ids, len(receipts) - len(ids)


def expire(db: Session, job: ReceiptAIJob) -> ReceiptAIJob:
    if job.status in ACTIVE and job.updated_at < datetime.utcnow() - EXPIRE_AFTER:
        job.status = "error"
        job.message = ("The run stopped reporting progress (the server may have restarted). "
                       "Receipts read so far are kept; start a new run for the rest.")
        db.commit()
    return job


def latest(db: Session) -> Optional[ReceiptAIJob]:
    job = db.query(ReceiptAIJob).order_by(ReceiptAIJob.created_at.desc()).first()
    return expire(db, job) if job else None


def active(db: Session) -> Optional[ReceiptAIJob]:
    job = latest(db)
    return job if job and job.status in ACTIVE else None


def start(db: Session, receipt_ids: List[str], left_out: int, model: str) -> ReceiptAIJob:
    if not receipt_ids:
        raise JobRefused("Nothing to read: the selection has no receipts.")
    if active(db):
        raise JobRefused("A bulk AI read is already running. Wait for it to finish or stop it.")
    job = ReceiptAIJob(status="running", total=len(receipt_ids), left_out=left_out, model=model,
                       receipt_ids_json=json.dumps(receipt_ids), message="Starting…")
    db.add(job)
    db.commit()
    return job


def stop(db: Session, job: ReceiptAIJob) -> ReceiptAIJob:
    if job.status == "running":
        job.status = "stopping"
        job.message = "Stopping: answers already requested are still stored."
        job.updated_at = datetime.utcnow()
        db.commit()
    return job


def view(job: ReceiptAIJob) -> dict:
    return {
        "id": job.id, "status": job.status, "total": job.total, "done": job.done, "failed": job.failed,
        "remaining": max(0, job.total - job.done - job.failed), "left_out": job.left_out,
        "budget_reached": job.budget_reached, "model": job.model, "message": job.message,
        "errors": json.loads(job.errors_json or "[]"),
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def run(job_id: str, session_factory: Callable[[], Session], transport: Optional[Transport] = None,
        connect: Connector = imap_connect) -> None:
    """Background task: read the job's receipts with AI. Never raises; the outcome is stored on the job."""
    with session_factory() as db:
        job = db.get(ReceiptAIJob, job_id)
        if job is None or job.status != "running":
            return
        cache = ConnectionCache(connect)
        try:
            _Run(db, job, transport, cache).execute()
        except Exception:
            db.rollback()
            logger.exception("Bulk AI read failed: %s", job_id)
            job = db.get(ReceiptAIJob, job_id)
            if job:
                _finish(db, job, "error", "The bulk AI read failed on the server. Receipts read so far are kept.")
        finally:
            cache.close_all()


def _finish(db: Session, job: ReceiptAIJob, status: str, message: str) -> None:
    job.status, job.message, job.updated_at = status, message, datetime.utcnow()
    db.commit()


class _Run:
    def __init__(self, db: Session, job: ReceiptAIJob, transport: Optional[Transport], cache: ConnectionCache):
        self.db, self.job, self.transport, self.cache = db, job, transport, cache
        self.errors: list = json.loads(job.errors_json or "[]")
        self.stopped = False

    def execute(self) -> None:
        s = app_settings.current(self.db)
        try:
            ai = AIClient(self.db, s, self.transport)
        except AIDisabled as exc:
            _finish(self.db, self.job, "error", str(exc))
            return
        workers = max(1, s.ai_max_concurrency)
        queue = iter(json.loads(self.job.receipt_ids_json))
        pending = {}
        submitting = True
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while True:
                while submitting and len(pending) < workers:
                    if self._stop_requested():
                        self.stopped, submitting = True, False
                        break
                    receipt_id = next(queue, None)
                    if receipt_id is None:
                        submitting = False
                        break
                    parsed = self._load(s, receipt_id)
                    if parsed is not None:
                        pending[pool.submit(extract_receipt, ai, parsed, analyze(parsed))] = receipt_id
                if not pending:
                    break
                finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in finished:
                    receipt_id = pending.pop(future)
                    if self._store(receipt_id, future):
                        submitting = False               # budget reached: nothing new is sent
                ai.flush_usage(self.db)
                self._progress()
        self._complete()

    def _stop_requested(self) -> bool:
        status = self.db.query(ReceiptAIJob.status).filter(ReceiptAIJob.id == self.job.id).scalar()
        return status == "stopping"

    def _load(self, s, receipt_id: str):
        receipt = self.db.get(Receipt, receipt_id)
        if receipt is None or receipt.status == "not_receipt":      # removed or reclassified since the start
            self.job.total -= 1
            self.job.left_out += 1
            self._progress()
            return None
        try:
            return load_message(s, receipt, self.cache)
        except MailError as exc:
            self._fail(receipt, str(exc))
            self._progress()
            return None

    def _store(self, receipt_id: str, future) -> bool:
        """Store one answer; True when the budget was reached."""
        receipt = self.db.get(Receipt, receipt_id)
        try:
            result = future.result()
        except BudgetExceeded as exc:
            self.job.budget_reached = True
            self.job.message = str(exc)
            return True
        except AIError as exc:
            self._fail(receipt, str(exc))
            return False
        if receipt is None:
            return False
        apply_reread(receipt, result)
        self.db.flush()
        rematch_receipt(self.db, receipt)
        self.job.done += 1
        return False

    def _fail(self, receipt: Optional[Receipt], reason: str) -> None:
        self.job.failed += 1
        if receipt is not None and len(self.errors) < MAX_ERRORS:
            self.errors.append({"receipt_id": receipt.id, "label": receipt.merchant or receipt.subject or receipt.sender,
                                "reason": reason[:300]})

    def _progress(self) -> None:
        job = self.job
        job.errors_json = json.dumps(self.errors, ensure_ascii=False)
        job.updated_at = datetime.utcnow()
        if not job.budget_reached:
            job.message = f"Reading receipts with AI: {job.done + job.failed} of {job.total} done."
        self.db.commit()

    def _complete(self) -> None:
        job = self.job
        not_read = max(0, job.total - job.done - job.failed)
        parts = [f"{job.done} read", f"{job.failed} failed"]
        if not_read:
            parts.append(f"{not_read} not read")
        summary = ", ".join(parts) + "."
        if job.budget_reached:
            summary = f"Monthly AI budget reached: {summary} Raise AI_MONTHLY_BUDGET_USD or wait until next month."
        elif self.stopped:
            summary = f"Stopped: {summary}"
        _finish(self.db, job, "stopped" if self.stopped else "success", summary)
