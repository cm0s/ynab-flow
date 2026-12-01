# Design

## Context

See proposal.md - Why. Current state that shapes the approach:

- `settings.load_settings(env)` builds a `Settings` from the environment on every call; it is called at about nine places, all in `src/main.py`, and `AIClient` takes the resulting `Settings`. There is no database-backed configuration yet.
- A single receipt re-read is `POST /receipts/{id}/reread` → `mail.fetch.reread()`: `fetch_message()` opens a new Bridge connection for that receipt (falling back to the stored excerpt when Bridge is unreachable), `extract_receipt()` calls Claude, `apply_ai_result()` stores it while keeping user-corrected fields, then `rematch_receipt()` runs. Failures raise `AIError` and leave the receipt unchanged.
- `POST /receipts/categorize-items` already does many AI calls in a `ThreadPoolExecutor(ai_max_concurrency)`, with usage collected in memory and flushed on the request thread.
- The historical sync is the existing background-job pattern: a `sync_jobs` row (status, message, `updated_at`), `BackgroundTasks` with its own `SessionLocal`, polling from the frontend, and `expire_job()` that marks a silent job as failed.
- The hosted backend runs on Render (free plan, env set in the dashboard); `verify_token` limits every endpoint to the admin user there. `cryptography` is installed through `python-jose[cryptography]`.

## Goals / Non-Goals

**Goals:**
- One code path for "read this receipt with AI" shared by the single and bulk re-read.
- Settings precedence implemented in one place, so every caller sees the same effective key and models.
- Tests never call Anthropic or a real mailbox (fake transport, fake Bridge, injectable key checker).

**Non-Goals:**
- A general settings framework for every env var (budget, concurrency and Bridge stay env-only).
- Multi-worker coordination: the backend runs as one process; the "one job at a time" guard is a database row, not a distributed lock.
- Retrying failed receipts automatically.

## Decisions

### 1. Stored settings overlay the environment in `load_settings`
New table `app_settings(key TEXT PRIMARY KEY, value TEXT, updated_at)` with rows `anthropic_api_key` (encrypted), `ai_model`, `ai_extraction_model`. `load_settings(env=None, stored=None)` stays pure and takes an optional dict of stored values; a new `settings.current(db)` reads the rows, decrypts the key, and calls `load_settings(stored=...)`. The `main.py` call sites switch to `settings.current(db)`. `Settings` gains `key_source` / `model_source` fields (`app`, `env`, `default`) for the UI.
- *Why:* keeps the existing env tests valid, gives a single precedence rule, and needs no restart because settings are already read per request.
- *Alternative:* writing `backend/.env` from the UI — fails on Render and edits a file holding other secrets (rejected during exploration).

### 2. Fernet encryption with `SETTINGS_ENCRYPTION_KEY`
The key is encrypted with `cryptography.fernet.Fernet` using `SETTINGS_ENCRYPTION_KEY` (a Fernet key; `.env.example` shows how to generate one). Without the secret, saving a key returns 409 with the reason; a stored value that fails to decrypt (`InvalidToken`) is ignored, logged without the value, and reported as `key_state: "unreadable"` so the UI asks for it again.
- *Why:* the database is Supabase-hosted, so a plaintext key there would widen exposure; Fernet is already installed and authenticated.
- *Alternative:* plaintext when running locally — rejected for one code path and no silent downgrade.

### 3. Key and model checks via the Models API
A new `check_access(api_key, model) -> None` in `src/ai/client.py` calls `client.models.retrieve(model)` with the candidate key. It validates the key and the model ID at no token cost and maps errors with the same plain messages as `AnthropicTransport` (auth → "Anthropic rejected the API key", not found → "Unknown model", connection → "try again"). It is injected through `app.state.ai_key_checker` like `app.state.ai_transport`, so tests use a fake. Saving models checks only entered IDs that are not in `PRICES_PER_MTOK` and only when a key is available; known IDs are accepted directly.
- *Alternative:* a one-token Messages call — costs money and does not validate the model ID cleanly.

### 4. API for settings
- `GET /settings/ai` → `{key: {set, last4, source, state}, ai_model, ai_extraction_model (null = same as suggestions), sources, known_models, encryption_available, feature}`.
- `PUT /settings/ai/key {api_key}` → check, encrypt, store; `DELETE /settings/ai/key`.
- `PUT /settings/ai/models {ai_model, ai_extraction_model | null}`; a null or empty value deletes the row so the env/default applies again.
The key value is accepted only in the PUT body and never echoed; responses reuse `GET` output.

### 5. Bulk read as a `receipt_ai_jobs` background job
Table `receipt_ai_jobs(id, status [running|stopping|success|stopped|error], total, done, failed, left_out, budget_reached, receipt_ids_json, errors_json, message, created_at, updated_at)`.
- `POST /receipts/reread-jobs {receipt_ids?: [], filter?: {...GET /receipts params}, estimate_only}` resolves the ids on the server (filter → same query as `browse.list_receipts` without pagination), drops `not_receipt` rows into `left_out`, and returns the estimate (`_ai_estimate(db, "extract", n)`) or creates the job (202) and schedules it with `BackgroundTasks`. Refused with 409 when AI is off, when a job is `running`/`stopping` (after `expire`), or when `receipt_fetch_lock` is held; `/receipts/fetch` likewise refuses while a job is active.
- `GET /receipts/reread-jobs/current` (latest job, for reload) and `GET /receipts/reread-jobs/{id}`; `POST /receipts/reread-jobs/{id}/stop` sets `stopping`.
- Expiry: a `running` job with no `updated_at` change for 10 minutes becomes `error` ("interrupted"), mirroring `sync_jobs.expire_job`.
- *Alternative:* one long synchronous request like `categorize-items` — no progress, request timeouts on Render (rejected during exploration). Message Batches API — cheaper but asynchronous for minutes to hours (rejected during exploration).

### 6. Job worker: mail fetch on the job thread, AI in a pool, writes on the job thread
`run_reread_job(job_id)` opens its own session and settings (`settings.current`) and an `AIClient`. For each receipt it gets the raw message through a per-job connection cache (decision 7), parses it, and submits `extract_receipt` to a `ThreadPoolExecutor(ai_max_concurrency)`. As futures complete (`as_completed`), the job thread applies the result with the same function as the single re-read, runs `rematch_receipt`, flushes usage, updates counters and `updated_at`, and commits — so each receipt is saved as soon as it is read. Worker threads never touch the session, matching the existing `AIClient` contract.
- `BudgetExceeded` sets `budget_reached`, stops submitting, and lets in-flight requests finish. Other `AIError`s count as failed with `{receipt_id, merchant/subject, reason}` in `errors_json`; the receipt is not changed.
- Before each submit, the job re-reads its status; `stopping` stops new submissions, and the job ends as `stopped` after in-flight results are stored.
- `mail.fetch.reread()` is split into `load_message(settings, receipt, connect)` and `apply_reread(db, receipt, result)` so the single endpoint and the job share them.

### 7. One Bridge connection per mailbox per job
`fetch_message()` already accepts a `connect` callable and calls `conn.logout()` in `finally`. The job passes a caching connector that returns one connection per mailbox label, wrapped so `logout()` is a no-op, and closes all real connections when the job ends. A connection that raises is dropped from the cache so the next receipt reconnects. When Bridge is unreachable the existing fallback to the stored excerpt applies.
- *Alternative:* restructure `fetch_message` around an explicit session object — larger change for the same effect.

### 8. Model-priced estimates from average token usage
Today `average_request_cost(db, purpose)` averages the stored `cost_usd` of recent requests, so after a model switch the estimate reflects the old model until new usage accumulates. Replace it with `estimate_request_cost(db, purpose, model)`: average the four token columns (`input`, `output`, `cache_read`, `cache_write`) of the last 50 successful `ai_usage` rows for that purpose (any model) and price that `TokenUsage` with `cost_usd(model, …)`. With no history, use a default `TokenUsage` per purpose, calibrated so Sonnet 5.5 gives about the current `DEFAULT_REQUEST_ESTIMATE_USD`. Unknown model IDs use `UNKNOWN_MODEL_PRICE` and the response sets `price_known: false`.
- Callers pass the model that will run: `_ai_estimate` (single re-read, bulk job, categorize-items, row suggestions) and `AIClient`'s budget reservation, which becomes per-model and is computed on first use for each model.
- `GET /settings/ai` returns `known_models: [{id, price_per_mtok: {input, output}, estimate_usd: {extract, categorize}}]` so the pickers can show prices and per-request cost; `usage_summary` reports the estimate per purpose for the effective models.
- *Why:* token usage depends mostly on the prompt and the receipt, not much on the model, so pricing average tokens is a much better predictor than averaging past dollars. The tokenizers of current models are close enough for an estimate.
- *Alternative:* `count_tokens` per receipt before the run — exact input count but one API call per receipt and no output estimate; rejected as too costly for an estimate.

### 9. Frontend
- `ReceiptsPage`: a checkbox column; selection state is either `{ids: Set}` or `{allMatching: true, filters}`; header checkbox selects the page, and a banner offers "Select all N matching". Changing filters clears an all-matching selection. An action bar shows "Read N with AI" (disabled with the AI feature reason when off) → estimate dialog (count, model, estimated cost, remaining budget) → start.
- A progress card polls `GET /receipts/reread-jobs/current` every 2 s while running (TanStack Query `refetchInterval`), shows read/failed/remaining and a Stop button, and on completion shows the summary with failed receipts (clickable to open the detail) and invalidates the `receipts` queries.
- `AISettings`: key form (password input, Save / Replace / Remove, "set · ends in …a3F9 · from app|backend/.env"), two model pickers (known models with their price and estimated cost per request, + "Other…" text input marked "price unknown"; the reading picker has "Same as suggestions"), and the existing usage section with per-purpose estimates for the effective models. Copy that said "set in backend/.env" is updated.

## Risks / Trade-offs

- [BackgroundTasks run in the web process; a Render restart or spin-down kills the job] → per-receipt commits keep the work done; expiry marks the job interrupted; the user can start a new run for what still waits for AI.
- [Encryption secret lost or rotated] → stored key becomes unreadable; the app falls back to the env key and asks for the key again (spec scenario). No silent failure.
- [Large "all matching" selections hit the budget quickly] → the estimate shows cost and remaining budget before start; the budget check stops the run.
- [Parallel AI calls plus one IMAP connection per mailbox: IMAP reads are sequential] → message fetch is fast relative to AI calls; fetching happens just ahead of submission, so the pool stays busy.
- [Estimates from average tokens can be off for unusually long receipts or PDF document input] → it is labelled an estimate; the budget check during the run still bounds the actual spend.
- [Single-process assumption for the "one job" guard] → acceptable for the current one-instance deployment; documented in Non-Goals.
- [Key check depends on the Models API being reachable] → the save is refused with "try again" rather than storing an unchecked key.

## Migration Plan

1. Alembic migration (down-revision `d4e5f6a7b8c9`) creating `app_settings` and `receipt_ai_jobs`; downgrade drops both.
2. Add `cryptography` to `requirements.txt`; document `SETTINGS_ENCRYPTION_KEY` in `backend/.env.example`, `README.md` and `render.yaml` (`sync: false`).
3. Deploy: Render runs migrations before start. With no stored values, behavior is unchanged (env values apply).
4. Rollback: revert the code; stored values are ignored by the old code, and the downgrade removes the tables.
