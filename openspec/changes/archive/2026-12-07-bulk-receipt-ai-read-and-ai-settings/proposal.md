# Proposal

## Why

Receipts that wait for AI (status `candidate`: read with local rules only because AI was off, failed or hit the budget during a fetch) can only be re-read one at a time from the detail panel, which is tedious after a backlog builds up. The Claude API key and models can only be changed in `backend/.env`, which needs a restart locally and is not editable at all on the hosted Render backend.

## What Changes

- Receipts page: checkboxes on receipt rows, a header checkbox for the visible page, and a "Select all N matching" option that selects every receipt matching the current filters, across pages.
- A "Read N with AI" action that shows the estimated cost and remaining budget, then starts one background job reading the selected receipts with AI. Progress (read, failed, remaining) is shown while it runs and survives a page reload; the job can be stopped; each receipt is saved as soon as it is read, so a stop, a reached budget or a server restart keeps the work already done.
- The job reads each mailbox over one Bridge connection instead of one login per receipt and runs AI requests in parallel up to the configured concurrency. Only one job runs at a time, and it does not run alongside a mailbox fetch.
- Settings page: the Claude API key can be entered, replaced or removed. It is checked with Anthropic before it is stored, stored encrypted, and never sent back (only its last four characters and where it comes from).
- Settings page: the model used for suggestions and the model used for reading receipts can be chosen from the known Claude models or entered as a model ID; reading receipts defaults to "same as suggestions".
- Cost estimates use the price of the model that will run the request: the average token usage of recent requests of that kind is priced at the chosen model's rates, so switching models changes the estimate straight away. The model pickers show each model's price and the estimated cost per receipt reading and per suggestion.
- Values saved in the app take precedence over `backend/.env`, which stays the fallback and default. Changes apply on the next request without a restart.
- Messages that tell the user to fix the key in `backend/.env` also point to the Settings page.

Out of scope: editing the monthly budget, concurrency or mailbox settings from the UI; the Anthropic Message Batches API.

## Capabilities

### New Capabilities
- `ai-settings`: Managing the Claude API key and model choices from the app: validation, encrypted storage, precedence over environment configuration, never exposing the key, and cost estimates priced for the chosen model.

### Modified Capabilities
- `receipt-review`: Adds selecting many receipts (including all matching a filter) and reading them with AI in one background run with progress, cost estimate, budget handling and stop.

## Impact

- Backend: `src/settings.py` (stored values overlay the environment), `src/ai/client.py` (key-check helper, messages), `src/mail/fetch.py` (reuse a connection per mailbox), new job module for bulk re-reads, new endpoints in `src/main.py` (`/receipts/reread-jobs…`, `/settings/ai…`), new tables `app_settings` and `receipt_ai_jobs` with an Alembic migration.
- Dependencies: `cryptography` (already installed through `python-jose[cryptography]`) becomes an explicit requirement; new optional env var `SETTINGS_ENCRYPTION_KEY` (documented in `backend/.env.example`, `render.yaml`, `README.md`).
- Frontend: `ReceiptsPage.tsx` (selection, action bar, progress), `AISettings.tsx` (key and model forms), `api/client.ts`.
- Tests: fake Claude transport and fake Bridge only; key checks use an injectable checker, never the real API.
