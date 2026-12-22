import uuid
from datetime import datetime
from sqlalchemy import Column, String, Boolean, Float, Integer, BigInteger, DateTime, ForeignKey, Text, UniqueConstraint, false as sa_false
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

def generate_uuid():
    return str(uuid.uuid4())

class Plan(Base):
    __tablename__ = 'plans'

    id = Column(String, primary_key=True, default=generate_uuid)
    ynab_plan_id = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    is_default = Column(Boolean, default=False)
    last_server_knowledge = Column(String, nullable=True)  # legacy / categories
    last_knowledge_payees = Column(String, nullable=True)
    last_knowledge_transactions = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    accounts = relationship("Account", back_populates="plan")

class Account(Base):
    __tablename__ = 'accounts'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    ynab_account_id = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    type = Column(String, nullable=False)
    closed = Column(Boolean, default=False)
    currency = Column(String, nullable=True)

    plan = relationship("Plan", back_populates="accounts")
    transactions = relationship("Transaction", back_populates="account")

class CategoryGroup(Base):
    __tablename__ = 'category_groups'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    ynab_category_group_id = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    deleted = Column(Boolean, default=False)

    plan = relationship("Plan")
    categories = relationship("Category", back_populates="category_group")

class Category(Base):
    __tablename__ = 'categories'

    id = Column(String, primary_key=True, default=generate_uuid)
    category_group_id = Column(String, ForeignKey('category_groups.id'), nullable=False)
    ynab_category_id = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    deleted = Column(Boolean, default=False)

    category_group = relationship("CategoryGroup", back_populates="categories")
    transactions = relationship("Transaction", back_populates="category")

class Payee(Base):
    __tablename__ = 'payees'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    ynab_payee_id = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    transfer_account_id = Column(String, nullable=True)  # YNAB account ID if this is a transfer payee
    deleted = Column(Boolean, default=False)

    plan = relationship("Plan")
    transactions = relationship("Transaction", back_populates="payee")

# Provenance values whose labels may be learned (unreviewed machine guesses and split parents may not)
TRUSTED_PROVENANCE = ("external", "app_confirmed", "app_corrected")


class Transaction(Base):
    __tablename__ = 'transactions'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    account_id = Column(String, ForeignKey('accounts.id'), nullable=False)
    payee_id = Column(String, ForeignKey('payees.id'), nullable=True)
    category_id = Column(String, ForeignKey('categories.id'), nullable=True)
    ynab_transaction_id = Column(String, unique=True, index=True, nullable=False)
    
    date = Column(String, nullable=False)  # Stored as YYYY-MM-DD
    amount = Column(Float, nullable=False) # Milliunits in YNAB, or standard float depending on your adapter
    memo = Column(String, nullable=True)
    cleared = Column(String, nullable=False, default="uncleared")
    approved = Column(Boolean, default=False)
    deleted = Column(Boolean, default=False)

    # Authoritative integer milliunits (``amount`` is the legacy view)
    amount_milliunits = Column(BigInteger, nullable=True)
    import_id = Column(String, nullable=True, index=True)
    transfer_account_ynab_id = Column(String, nullable=True)
    transfer_transaction_ynab_id = Column(String, nullable=True)
    # Learning provenance: external | app_unreviewed | app_confirmed | app_corrected | split_parent
    provenance = Column(String, nullable=False, default="external", server_default="external")
    is_split = Column(Boolean, nullable=False, default=False, server_default=sa_false())

    plan = relationship("Plan")
    account = relationship("Account", back_populates="transactions")
    payee = relationship("Payee", back_populates="transactions")
    category = relationship("Category", back_populates="transactions")


class ImportBatch(Base):
    __tablename__ = 'import_batches'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    filename = Column(String, nullable=True)
    status = Column(String, nullable=False, default="active")  # active | completed | abandoned
    account_id = Column(String, ForeignKey('accounts.id'), nullable=True)  # NULL for legacy batches
    account_confirmed = Column(Boolean, nullable=False, default=True)
    source_format = Column(String, nullable=False, default="")
    report_json = Column(Text, nullable=False, default="{}")  # counts + pending/invalid evidence
    export_signature = Column(String, nullable=False, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    plan = relationship("Plan")
    rows = relationship("ImportRow", back_populates="batch", cascade="all, delete-orphan")


class ImportRow(Base):
    __tablename__ = 'import_rows'

    id = Column(String, primary_key=True, default=generate_uuid)
    batch_id = Column(String, ForeignKey('import_batches.id'), nullable=False)
    row_index = Column(Integer, nullable=False)

    # CSV / prediction fields
    date = Column(String, nullable=False)
    original_memo = Column(String, nullable=False)
    cleaned_memo = Column(String, nullable=False, default="")
    merchant_stem = Column(String, nullable=False, default="")
    amount = Column(Float, nullable=False)
    label = Column(String, nullable=False, default="")
    source_category = Column(String, nullable=False, default="")
    payee = Column(String, nullable=True)
    category = Column(String, nullable=True)
    confidence = Column(Float, nullable=False, default=0.0)
    source = Column(String, nullable=False, default="unclassified")
    explanation = Column(String, nullable=False, default="")
    review_required = Column(Boolean, nullable=False, default=True)
    flag_ignore = Column(Boolean, nullable=False, default=False)

    # Review state
    status = Column(String, nullable=False, default="pending")  # pending | accepted | ignored
    edited_payee = Column(String, nullable=False, default="")
    edited_category = Column(String, nullable=False, default="")
    edited_memo = Column(String, nullable=False, default="")
    flag_color = Column(String, nullable=False, default="")

    # Canonical money, account context and immutable source evidence
    account_id = Column(String, ForeignKey('accounts.id'), nullable=True)
    amount_milliunits = Column(BigInteger, nullable=True)  # authoritative; ``amount`` is the legacy currency-unit view
    currency = Column(String, nullable=False, default="")
    source_format = Column(String, nullable=False, default="")
    source_status = Column(String, nullable=False, default="")
    evidence_json = Column(Text, nullable=False, default="{}")
    source_record_id = Column(String, ForeignKey('source_records.id'), nullable=True)

    # Per-target confidence and provenance
    payee_confidence = Column(Float, nullable=False, default=0.0)
    category_confidence = Column(Float, nullable=False, default=0.0)
    payee_source = Column(String, nullable=False, default="unclassified")
    category_source = Column(String, nullable=False, default="unclassified")
    payee_explanation = Column(String, nullable=False, default="")
    category_explanation = Column(String, nullable=False, default="")
    review_flag = Column(Boolean, nullable=False, default=False)  # explicit rule/transfer review request

    # Transfer routing: none | candidate | resolved | unresolved
    transfer_state = Column(String, nullable=False, default="none")
    transfer_account_id = Column(String, nullable=True)  # local counterpart account id

    # Reconciliation and write outcome, separate from review ``status``
    reconciliation_state = Column(String, nullable=False, default="pending")
    reconciliation_note = Column(String, nullable=False, default="")
    write_state = Column(String, nullable=False, default="unsent")  # unsent | created | existing | error | unresolved
    write_error = Column(String, nullable=False, default="")
    ynab_transaction_id = Column(String, nullable=True)
    # Payee/category actually sent to YNAB, kept for audit even if they differ from the stored suggestion or edits
    sent_payee = Column(String, nullable=True)
    sent_category = Column(String, nullable=True)
    sent_category_id = Column(String, nullable=True)
    # Stable category identity (local categories.id); names above are display values
    category_id = Column(String, nullable=True)
    edited_category_id = Column(String, nullable=True)

    # AI suggestion (review-only), kept separately from the merged prediction above
    ai_payee = Column(String, nullable=True)
    ai_category_id = Column(String, nullable=True)
    ai_splits_json = Column(Text, nullable=True)
    ai_explanation = Column(String, nullable=True)   # or the reason an AI result was not used
    ai_uncertainty = Column(String, nullable=True)   # low | medium | high
    ai_evidence_json = Column(Text, nullable=True)
    ai_status = Column(String, nullable=False, default="none", server_default="none")  # none | suggested | invalid | refused | error | skipped_budget
    ai_model = Column(String, nullable=True)
    ai_requested_at = Column(DateTime, nullable=True)
    alternatives_json = Column(Text, nullable=True)  # suggestions replaced by higher-ranked sources
    sent_splits_json = Column(Text, nullable=True)   # split lines actually sent to YNAB

    batch = relationship("ImportBatch", back_populates="rows")
    source_record = relationship("SourceRecord")
    splits = relationship("ImportRowSplit", order_by="ImportRowSplit.position",
                          cascade="all, delete-orphan", back_populates="row")
    receipt_matches = relationship("ReceiptMatch", cascade="all, delete-orphan", back_populates="row")


class ImportRowSplit(Base):
    """One category line of a split import row; lines sum exactly to the row's bank amount."""
    __tablename__ = 'import_row_splits'

    id = Column(String, primary_key=True, default=generate_uuid)
    row_id = Column(String, ForeignKey('import_rows.id'), nullable=False, index=True)
    position = Column(Integer, nullable=False, default=0)
    amount_milliunits = Column(BigInteger, nullable=False)
    category_id = Column(String, nullable=False)   # local categories.id
    payee = Column(String, nullable=False, default="")
    memo = Column(String, nullable=False, default="")
    origin = Column(String, nullable=False, default="user")  # receipt | ai | user

    row = relationship("ImportRow", back_populates="splits")


class SourceRecord(Base):
    """Persistent occurrence-aware ledger entry for one eligible bank transaction."""
    __tablename__ = 'source_records'
    __table_args__ = (
        UniqueConstraint('plan_id', 'account_id', 'fingerprint', 'occurrence', name='uq_source_occurrence'),
    )

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    account_id = Column(String, ForeignKey('accounts.id'), nullable=False)
    fingerprint_version = Column(Integer, nullable=False, default=1)
    fingerprint = Column(String, nullable=False)
    occurrence = Column(Integer, nullable=False, default=1)
    source_format = Column(String, nullable=False, default="")
    date = Column(String, nullable=False)
    amount_milliunits = Column(BigInteger, nullable=False)
    currency = Column(String, nullable=False, default="")
    evidence_json = Column(Text, nullable=False, default="{}")
    import_id = Column(String, nullable=False, unique=True)

    reconciliation_state = Column(String, nullable=False, default="pending")
    ynab_transaction_id = Column(String, nullable=True)
    write_state = Column(String, nullable=False, default="unsent")  # unsent | claimed | created | existing | error | reconcile_required
    claim_token = Column(String, nullable=True)
    claimed_at = Column(DateTime, nullable=True)
    last_error = Column(String, nullable=False, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SourceExport(Base):
    """Order-independent multiset signature of an uploaded export, per account scope."""
    __tablename__ = 'source_exports'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    account_id = Column(String, ForeignKey('accounts.id'), nullable=False)
    signature = Column(String, nullable=False, index=True)
    counts_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)


class Rule(Base):
    __tablename__ = 'rules'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), nullable=False)
    name = Column(String, nullable=False)
    priority = Column(Integer, nullable=False, default=0)  # Higher wins

    # Conditions (FR-4.1)
    match_type = Column(String, nullable=False, default="contains")  # exact | contains | regex
    pattern = Column(String, nullable=False)
    amount_sign = Column(String, nullable=True)   # "positive" | "negative" | None (any)
    amount_min = Column(Float, nullable=True)
    amount_max = Column(Float, nullable=True)
    account_filter = Column(String, nullable=True)    # Account name substring
    category_filter = Column(String, nullable=True)   # Source category name substring

    # Outputs (FR-4.2)
    assign_payee = Column(String, nullable=True)
    assign_category = Column(String, nullable=True)
    flag_review = Column(Boolean, default=False)
    flag_ignore = Column(Boolean, default=False)

    plan = relationship("Plan")


class SyncJob(Base):
    __tablename__ = 'sync_jobs'

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey('plans.id'), unique=True, nullable=False)
    status = Column(String, nullable=False)
    message = Column(String, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AppSetting(Base):
    """A value set from the app (AI key and models); takes precedence over the environment. Secrets are encrypted."""
    __tablename__ = 'app_settings'

    key = Column(String, primary_key=True)
    value = Column(Text, nullable=False, default="")
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class AuthSession(Base):
    """A signed-in browser session (``src/auth.py``). ``id`` is the SHA-256 of the cookie value, which is never stored."""
    __tablename__ = 'auth_sessions'

    id = Column(String(64), primary_key=True)
    created_at = Column(DateTime, nullable=False)
    last_seen_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False)          # absolute limit: created_at + 30 days
    credential_fingerprint = Column(String(64), nullable=False)
    user_agent = Column(String(200), nullable=False, default="")


class ReceiptAIJob(Base):
    """One background run reading many receipts with AI; each receipt is saved as soon as it is read."""
    __tablename__ = 'receipt_ai_jobs'

    id = Column(String, primary_key=True, default=generate_uuid)
    status = Column(String, nullable=False, default="running")  # running | stopping | success | stopped | error
    total = Column(Integer, nullable=False, default=0)
    done = Column(Integer, nullable=False, default=0)
    failed = Column(Integer, nullable=False, default=0)
    left_out = Column(Integer, nullable=False, default=0)
    budget_reached = Column(Boolean, nullable=False, default=False)
    model = Column(String, nullable=False, default="")
    receipt_ids_json = Column(Text, nullable=False, default="[]")
    errors_json = Column(Text, nullable=False, default="[]")
    message = Column(String, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class MailboxCursor(Base):
    """How far each mailbox folder has been read (UIDs are only valid within one UIDVALIDITY)."""
    __tablename__ = 'mailbox_cursors'
    __table_args__ = (UniqueConstraint('mailbox', 'folder', name='uq_mailbox_folder'),)

    id = Column(String, primary_key=True, default=generate_uuid)
    mailbox = Column(String, nullable=False)
    folder = Column(String, nullable=False)
    uidvalidity = Column(BigInteger, nullable=True)
    last_uid = Column(BigInteger, nullable=False, default=0)
    last_fetch_at = Column(DateTime, nullable=True)
    last_error = Column(String, nullable=False, default="")


class Receipt(Base):
    """Purchase evidence extracted from one email, deduplicated across mailboxes by content hash."""
    __tablename__ = 'receipts'

    id = Column(String, primary_key=True, default=generate_uuid)
    content_hash = Column(String, nullable=False, unique=True)
    status = Column(String, nullable=False, default="candidate")  # candidate | extracted | needs_check | not_receipt | error
    kind = Column(String, nullable=False, default="purchase")     # purchase | refund | shipping | payment
    merchant = Column(String, nullable=False, default="")
    reference = Column(String, nullable=False, default="")
    purchase_date = Column(String, nullable=True)                 # YYYY-MM-DD
    total_milliunits = Column(BigInteger, nullable=True)          # positive amount in the receipt currency
    currency = Column(String, nullable=False, default="")
    items_json = Column(Text, nullable=False, default="[]")
    card_hint = Column(String, nullable=False, default="")        # last four card digits when mentioned
    extraction_method = Column(String, nullable=False, default="")  # text | pdf_text | ai_document
    local_total_milliunits = Column(BigInteger, nullable=True)
    subject = Column(String, nullable=False, default="")
    sender = Column(String, nullable=False, default="")
    message_date = Column(String, nullable=True)
    text_excerpt = Column(Text, nullable=False, default="")       # bounded, local only
    error = Column(String, nullable=False, default="")
    # Review: the last extracted values, the fields the user corrected (never overwritten), spending exclusion
    extracted_json = Column(Text, nullable=False, default="{}", server_default="{}")
    user_fields_json = Column(Text, nullable=False, default="[]", server_default="[]")
    excluded = Column(Boolean, nullable=False, default=False, server_default=sa_false())
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    sources = relationship("ReceiptSource", cascade="all, delete-orphan", back_populates="receipt")
    matches = relationship("ReceiptMatch", cascade="all, delete-orphan", back_populates="receipt")


class ReceiptSource(Base):
    """One sighting of a receipt in a mailbox folder (the same receipt may arrive in both mailboxes)."""
    __tablename__ = 'receipt_sources'
    __table_args__ = (UniqueConstraint('mailbox', 'folder', 'uidvalidity', 'uid', name='uq_receipt_source_uid'),)

    id = Column(String, primary_key=True, default=generate_uuid)
    receipt_id = Column(String, ForeignKey('receipts.id'), nullable=False, index=True)
    mailbox = Column(String, nullable=False)
    folder = Column(String, nullable=False)
    uidvalidity = Column(BigInteger, nullable=False, default=0)
    uid = Column(BigInteger, nullable=False)
    message_id = Column(String, nullable=False, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    receipt = relationship("Receipt", back_populates="sources")


class ReceiptMatch(Base):
    """A proposed, linked or rejected pairing of a receipt with an import row; never changes bank values."""
    __tablename__ = 'receipt_matches'
    __table_args__ = (UniqueConstraint('receipt_id', 'import_row_id', name='uq_receipt_match'),)

    id = Column(String, primary_key=True, default=generate_uuid)
    receipt_id = Column(String, ForeignKey('receipts.id'), nullable=False, index=True)
    import_row_id = Column(String, ForeignKey('import_rows.id'), nullable=False, index=True)
    score = Column(Float, nullable=False, default=0.0)
    signals_json = Column(Text, nullable=False, default="{}")
    state = Column(String, nullable=False, default="proposed")  # proposed | linked | rejected
    origin = Column(String, nullable=False, default="auto")     # auto | user
    role = Column(String, nullable=False, default="primary")    # primary | supporting (shipping/payment notices)
    created_at = Column(DateTime, default=datetime.utcnow)

    receipt = relationship("Receipt", back_populates="matches")
    row = relationship("ImportRow", back_populates="receipt_matches")


class AIUsage(Base):
    """Tokens and estimated cost of every AI request, for the monthly budget."""
    __tablename__ = 'ai_usage'

    id = Column(String, primary_key=True, default=generate_uuid)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    purpose = Column(String, nullable=False)       # categorize | extract
    model = Column(String, nullable=False)
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    cache_read_tokens = Column(Integer, nullable=False, default=0)
    cache_write_tokens = Column(Integer, nullable=False, default=0)
    cost_usd = Column(Float, nullable=False, default=0.0)
    status = Column(String, nullable=False)        # ok | refused | error
    detail = Column(String, nullable=False, default="")  # e.g. whether refusal fallbacks were active


class ModelVersion(Base):
    """A trained classifier version: what it learned from, how it compared, and whether it serves."""
    __tablename__ = 'model_versions'

    id = Column(String, primary_key=True, default=generate_uuid)
    status = Column(String, nullable=False, default="candidate")  # candidate | active | retired | rejected
    created_at = Column(DateTime, default=datetime.utcnow)
    activated_at = Column(DateTime, nullable=True)
    plan_id = Column(String, nullable=True)
    training_json = Column(Text, nullable=False, default="{}")    # example counts per target
    exclusions_json = Column(Text, nullable=False, default="{}")  # excluded examples per reason
    comparison_json = Column(Text, nullable=False, default="{}")  # held-out metrics: candidate vs active
    note = Column(String, nullable=False, default="")
