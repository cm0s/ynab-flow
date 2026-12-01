# Tasks

## 1. Schema and dependencies

- [x] 1.1 Add `AppSetting` (`app_settings`) and `ReceiptAIJob` (`receipt_ai_jobs`) models to `src/models.py` and an Alembic migration with down-revision `d4e5f6a7b8c9`; verify `alembic upgrade head` then `alembic downgrade -1` and `upgrade head` again succeed on a fresh SQLite file
- [x] 1.2 Add `cryptography` to `backend/requirements.txt`; verify `pip install -r requirements.txt` succeeds in the venv

## 2. Stored AI settings (backend)

- [x] 2.1 Extend `load_settings` with an optional `stored` dict and source fields (`key_source`, `model_source`, `extraction_model_source`), and add `settings.current(db)` that reads and decrypts `app_settings` with `SETTINGS_ENCRYPTION_KEY`; verify new tests in `tests/test_settings.py` for precedence (app > env > default), "same as suggestions", missing secret and an undecryptable value, and that existing settings tests still pass
- [x] 2.2 Add `check_access(api_key, model)` to `src/ai/client.py` using the Models API with plain error mapping, plus an `app.state.ai_key_checker` hook defaulting to it; verify `tests/test_ai_client.py` covers auth error, unknown model and connection error with a stubbed SDK, and that no test calls the network
- [x] 2.3 Replace `average_request_cost` with `estimate_request_cost(db, purpose, model)` (average token usage of recent successful requests priced with `cost_usd(model, …)`, default token usage per purpose when there is no history, `price_known` flag) and make `AIClient`'s budget reservation per model; verify tests in `tests/test_ai_client.py`: Sonnet history priced for Haiku gives the Haiku cost, empty history uses the default, unknown model uses the cautious price, and existing budget tests still pass
- [x] 2.4 Switch the `settings.load_settings()` call sites in `src/main.py` (features, receipts status/fetch, AI rows, usage, reread, categorize-items) to `settings.current(db)`, and make `_ai_estimate` and `usage_summary` price estimates for the model that will run (extraction model for receipt reading, suggestions model otherwise); verify the full backend suite passes and a re-read estimate changes when the extraction model changes
- [x] 2.5 Add `GET /settings/ai` (including `known_models` with price and per-purpose estimate), `PUT/DELETE /settings/ai/key`, `PUT /settings/ai/models` per design §4; verify new `tests/test_ai_settings_api.py`: valid key stored encrypted (raw column differs from the key) and used by the next AI request, rejected key not stored, no secret → 409 with reason, responses never contain the key, unknown custom model rejected, known model accepted without a check, delete falls back to env, `known_models` estimates follow recorded token usage
- [x] 2.6 Update messages that point only to `backend/.env` (`settings.ai_feature`, `AIDisabled`/`AIMisconfigured` in `src/ai/client.py`) to mention the Settings page; verify the affected assertions in existing tests are updated and pass
- [x] 2.7 Document `SETTINGS_ENCRYPTION_KEY` (with the Fernet key generation command) in `backend/.env.example`, `README.md` and `render.yaml` (`sync: false`), and the UI-managed key and models in `docs/receipts-ai-splits.md`; verify the documented generation command runs and produces a key accepted by `settings.current`

## 3. AI settings (frontend)

- [x] 3.1 Add `fetchAISettings`, `saveAIKey`, `removeAIKey`, `saveAIModels` and their types to `frontend/src/api/client.ts`; verify `pnpm run build` passes
- [x] 3.2 Rework `AISettings.tsx`: key status line (set · ends in … · from app/backend/.env, unreadable warning), password input with Save/Replace/Remove, suggestions and receipt-reading model pickers (known models with price and estimated cost per request, "Other…" ID input marked "price unknown", "Same as suggestions"), errors shown inline, `aiUsage`/`features` queries invalidated on save; keep the usage section; verify in the running app that saving a key with the fake stack, switching models and removing the key update the status without a reload, and `pnpm run lint` passes

## 4. Shared re-read path and mailbox connection reuse

- [x] 4.1 Split `mail.fetch.reread()` into `load_message(settings, receipt, connect)` and `apply_reread(db, receipt, result)` and use them in `POST /receipts/{id}/reread`; verify existing re-read tests in `tests/test_receipts_page.py` / `tests/test_receipt_fetch.py` pass unchanged
- [x] 4.2 Add a per-job caching connector (one connection per mailbox, no-op `logout`, `close_all()`, drops a connection after an error); verify a test with `tests/fake_imap.py` that reading 5 receipts from one mailbox logs in once, and that an error causes a reconnect for the next receipt

## 5. Bulk AI read job (backend)

- [x] 5.1 Add `src/receipts/reread_jobs.py`: resolve ids from `receipt_ids` or a filter (reusing the `browse.list_receipts` query without pagination), count `not_receipt` as left out, start/claim one job, expire silent jobs after 10 minutes; verify unit tests for filter resolution, left-out counting, second-job refusal and expiry
- [x] 5.2 Implement `run_reread_job`: own session and `settings.current`, AI calls in `ThreadPoolExecutor(ai_max_concurrency)`, results applied with `apply_reread` + `rematch_receipt` and committed per receipt on the job thread, usage flushed, stop honored before each submit, `BudgetExceeded` stops submissions, other `AIError`s recorded per receipt; verify tests with the fake transport and fake Bridge: all receipts read and no longer `candidate`, a refusal leaves that receipt unchanged and listed in errors, budget reached after N keeps N, stop keeps finished ones, user-corrected fields kept
- [x] 5.3 Add endpoints `POST /receipts/reread-jobs` (estimate_only, 202 start), `GET /receipts/reread-jobs/current`, `GET /receipts/reread-jobs/{id}`, `POST /receipts/reread-jobs/{id}/stop`; refuse start when AI is off, a job is active or `receipt_fetch_lock` is held, and make `/receipts/fetch` refuse while a job is active; verify API tests in `tests/test_receipts_api.py` for each refusal, the estimate payload and a full run through `TestClient`
- [x] 5.4 Document the bulk read (selection, estimate, progress, stop, budget behavior) in `docs/receipts-ai-splits.md`; verify the described endpoints and statuses match the implementation

## 6. Bulk AI read (frontend)

- [x] 6.1 Add `estimateRereadJob`, `startRereadJob`, `fetchCurrentRereadJob`, `fetchRereadJob`, `stopRereadJob` and types to `frontend/src/api/client.ts`; verify `pnpm run build` passes
- [x] 6.2 Add selection to `ReceiptsPage.tsx`: checkbox column (click does not open the detail), header checkbox for the page, "Select all N matching" banner, selection cleared when filters change, selected count; verify in the running app across two pages and after a filter change, and `pnpm run lint` passes
- [x] 6.3 Add the action bar and estimate dialog ("Read N with AI", disabled with the AI feature reason when off; shows count, left out, receipt-reading model, estimated cost at that model's price, remaining budget; Confirm starts the job) and the progress card (polls every 2 s while running, read/failed/remaining, Stop, final summary with failed receipts that open the detail, list refresh); verify in the running app with the fake stack: start, reload mid-run shows the same job, stop, and completion summary

## 7. Integration checks

- [x] 7.1 Run `pytest tests/ -v` in `backend/` and the placeholder production build command from AGENTS.md in `frontend/`; verify both pass
- [x] 7.2 End-to-end in the local app with the fake Bridge and fake Claude transport: save a key in Settings, pick a receipt-reading model, filter receipts waiting for AI, select all matching, run the bulk read, and confirm the receipts leave the waiting status and `ai_usage` rows use the chosen model
