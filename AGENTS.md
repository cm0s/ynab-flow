# AGENTS.md

## Rules
- After completing a feature, bug fix, or similar task, propose making a commit and wait for the user to say whether they want to commit the changes. Never commit automatically.
- Never commit `backend/.env` (contains `YNAB_API_KEY`).
- Always run the full test suite (`pytest tests/ -v` and `pnpm run build`) after finishing a task.

## Commands

Backend: `cd backend && source venv/bin/activate`
- `fastapi dev src/main.py` — dev server :8000, docs at /docs (404 when sign-in is on)
- `alembic upgrade head` — apply database migrations before starting a new installation
- `pytest tests/ -v` — all tests; `pytest tests/test_<module>.py -v` for one file

Frontend: `cd frontend`
- `pnpm run dev` — Vite :5173, proxies `/api/*` → :8000 (strips prefix)
- `pnpm run build` — TS check + production build
- `pnpm run lint`

Both servers must run simultaneously during local development. DB migrations: Alembic in `backend/alembic/`. SQLite defaults to `backend/ynab_flow.db` when commands run from `backend/`; set `DATABASE_URL` to use PostgreSQL.

## Deployment

- Hosted as one container (`Dockerfile`, OpenSpec change `deploy-to-coolify`): `uvicorn src.server:app` serves the built frontend at `/` and the API under `/api` (path kept, `root_path="/api"`), with lifespan events passed to the API. Local development keeps `src.main:app` behind the Vite proxy. One worker only: sign-in limits and job locks are in memory. `/health` reports `APP_REVISION`; behind the proxy, `FORWARDED_ALLOW_IPS` names the proxy subnet.
- Sign-in is built in (`src/auth.py`, capability `admin-authentication`): one admin, password + TOTP, server-side sessions in the `__Host-ynab_session` cookie. Credentials come only from `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` and `ADMIN_TOTP_SECRET`, generated with `python -m src.auth_setup`. Any of them, or `AUTH_REQUIRED=true`, turns sign-in on, and the backend then refuses to start until all three are valid. Hosted backends set `AUTH_REQUIRED=true`.
- Every API route except `/health`, `/auth/*` and the API docs takes `_user: str = Depends(require_admin)`, placed before any other dependency that does work (such as `get_ynab_client`). The docs (`/docs`, `/redoc`, `/openapi.json`) use `hide_when_auth_enabled` instead and answer 404 when sign-in is on. `tests/test_auth.py` walks all routes and fails if one answers without a session.
- With sign-in on, POST/PUT/PATCH/DELETE must come from an origin in `ALLOWED_ORIGINS` (origin only, no path or trailing slash); scripts must send `Origin`.
- Tests start with sign-in off (`tests/conftest.py`); `tests/test_auth.py` shows how to turn it on with a low-cost hash and a frozen clock. Never use real credentials in tests.
- The frontend calls `/api` on its own origin; `VITE_API_URL` and `VITE_BASE_PATH` are optional overrides. Never expose backend secrets through `VITE_` variables.
- `frontend/pnpm-workspace.yaml` approves esbuild's install script (pnpm 12 refuses unapproved build scripts in a fresh install, as in Docker and CI).
- Local development runs without sign-in. Environment examples are in `backend/.env.example` and `frontend/.env.example`.
- Image check: `docker build --build-arg APP_REVISION=test -t ynab-flow:local .` from the repository root (`.dockerignore` keeps local data, secrets and models out).

## Architecture

Local-first app: ingest bank CSVs, sync YNAB history, predict Payee/Category via multi-layer pipeline.

**Classification pipeline** (precedence order in `orchestrator.py`):
1. Rules (`rule_engine.py`) — deterministic patterns, confidence 1.0
2. Exact history (`historical_matcher.py`) — normalized memo lookup, ~0.9–1.0
3. Fuzzy history (`historical_matcher.py`) — SequenceMatcher + clustering, ~0.6–0.9
4. ML (`ml_classifier.py`) — TF-IDF + LogReg, models in `backend/models/`
5. Unclassified fallback

**AI, receipts and splits** (optional; see `docs/receipts-ai-splits.md`): on request, Claude (`src/ai/`, off without `ANTHROPIC_API_KEY`) suggests payee/category/splits; `precedence.py` merges them per target as user edit > rule > history ≥0.95 > receipt-backed AI > other history > AI > ML, keeps losers in `alternatives_json`, and AI rows always stay pending. Receipts come read-only from Proton Mail Bridge (`src/mail/`) and are matched to rows by `src/receipts/matching.py`; they never change bank values. Split lines (`splits.py`) must sum exactly to the bank amount and are pushed as YNAB subtransactions. Tests use the fake Bridge (`tests/fake_imap.py`) and fake Claude transport (`tests/ai_fakes.py`); never call the paid API or a real mailbox in tests.

**Receipt review and spending** (`src/receipts/review.py`, `browse.py`, `items.py`, `spending.py`): receipt columns hold the effective values; every extraction goes through `review.apply_extraction`, which refreshes `extracted_json` but never writes a field listed in `user_fields_json`. Item categories resolve as user > split line > linked row > AI (stored only for user and AI). Spending counts purchases minus refunds, scaled exactly to linked bank amounts, and is computed locally on request.

**Thresholds:** History/ML predictions ≥0.95 are eligible for auto-approval; predictions below 0.95 require review. The UI shows medium confidence for 0.75–<0.95 and low confidence below 0.75. Fuzzy history must reach 0.75 to be used before ML and is capped at 0.94, so it never auto-approves; exact history also stays at 0.94 or below until at least three examples agree (calibrated with `python -m src.evaluation`). Rules have confidence 1.0 but can explicitly require review or mark a row ignored.

**Frontend:** React 19 + TanStack Query. View flow: import → review → push → settings → dashboard (`App.tsx`).

**Testing:** pytest + respx. Test files mirror source: `test_<module>.py`.
