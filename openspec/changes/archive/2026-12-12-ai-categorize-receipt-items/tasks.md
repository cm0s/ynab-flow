# Tasks

## 1. Trusted row category (backend)

- [x] 1.1 In `backend/src/receipts/items.py`, make `row_category` return the row's category only when the row is in YNAB (sent category), user-edited (`precedence.user_edited`) or `status == "accepted"`, and `None` otherwise. Verify with new tests in `tests/test_receipts_page.py`:
  - a pending row with a predicted category gives *uncategorized* items;
  - accepting it gives source *row*;
  - a pushed row gives source *row*;
  - existing tests that set `edited_category_id` still pass.
- [x] 1.2 Check the spending effect in `tests/test_spending.py`: a receipt linked to a pending predicted row counts as uncategorized and appears in `uncategorized_receipt_ids`; after acceptance it counts under the row category. Verify that the test passes.
- [x] 1.3 Check the transaction suggestions in `tests/test_receipt_matching.py`: a receipt with uncategorized items linked to a pending predicted row offers no `category_suggestion`. Verify that the test passes.
- [x] 1.4 Update the spending section of `docs/receipts-ai-splits.md`: what makes a row category trusted, and that items of unreviewed rows show as uncategorized. Verify by reading the section.

## 2. Item categorization model (backend + settings UI)

- [x] 2.1 Add the `ai_items_model` setting:
  - `STORED_ITEMS_MODEL` and env `AI_ITEMS_MODEL` in `backend/src/settings.py`;
  - resolution stored > env > `claude-sonnet-5-5`, with the stored sentinel `"same"` meaning the suggestions model;
  - `Settings.ai_items_model` and `items_model_source`.
  Verify with `tests/test_settings.py` cases: not set gives Sonnet 5.5; env and stored values; `"same"` follows the suggestions model.
- [x] 2.2 Route `model_for(settings, "categorize_items")` to `ai_items_model` in `backend/src/ai/client.py`, and use `model_for` in `categorize_items.request`. Verify with a test in `tests/test_ai_client.py` (or `test_spending.py`) that the recorded `ai_usage.model` for `categorize_items` is the items model while suggestions keep theirs, and that the estimate for `categorize_items` is priced at the items model.
- [x] 2.3 Expose and save the setting in the settings API in `backend/src/main.py`: value, source, `price_known`, environment value, and save/clear including `"same"`. Validate unknown IDs like the other models. Verify with `tests/test_ai_settings_api.py`.
- [x] 2.4 Add the "Item categorization" picker to `frontend/src/components/AISettings.tsx`, with known models, prices, estimate per receipt, "same as suggestions" and a custom ID, plus the matching `api/client.ts` types. Verify that `pnpm run lint` and `pnpm run build` pass.
- [x] 2.5 Document the new model setting and `AI_ITEMS_MODEL` in `docs/receipts-ai-splits.md` and `backend/.env.example`. Verify by reading both.

## 3. Categorize one receipt from its details

- [x] 3.1 In `backend/src/ai/categorize_items.py`, refactor the request into the categorizer function `categorize(...)` (Claude implementation). Add `include_ai` to `prepare`, and make `store` refuse items whose resolved source is `split` or `row`. Verify that existing tests in `tests/test_spending.py` and `tests/test_ai_categorize.py` pass unchanged.
- [x] 3.2 Add `POST /receipts/{receipt_id}/categorize-items` (`estimate_only`, `plan_id`). It runs one request with `include_ai=True` and returns the detail plus `items_filled`; it answers `409` (AI off or budget), `502` (AI failed) and `422` (nothing to categorize). Verify with tests in `tests/test_receipts_page.py` using the fake transport (`tests/ai_fakes.py`):
  - the Metro Boutique one-item case, followed by `category_suggestion` on the linked row;
  - re-categorizing an AI item while a user item stays unchanged;
  - nothing to categorize gives `422` and no `ai_usage` row;
  - the estimate shape;
  - with `row_id`, the response's `row` carries the new `category_suggestion`, and the row's category and status are unchanged.
- [ ] 3.3 In `frontend/src/components/ReceiptDetailPanel.tsx` (and `api/client.ts`), add "Categorize with AI" in the Items section. It is shown when AI is on and an item is `uncategorized` or `ai`, asks for the estimate first, then runs and refreshes the detail. Verify that `pnpm run lint` and `pnpm run build` pass, then check manually on the Metro Boutique receipt: after running, the transaction popover offers "Use receipt category".
- [x] 3.4 Add `can_categorize_items` to `receipt_views` in `backend/src/receipts/matching.py`: AI on and at least one item resolves to `uncategorized` or `ai`. Verify with tests in `tests/test_receipt_matching.py`: true for the one-item uncategorized receipt; false when AI is off; false when every item has a user category.
- [ ] 3.5 In `frontend/src/components/ReceiptBadge.tsx`, add "Categorize with AI" for the linked primary receipt when `can_categorize_items` is true. It shows the estimate inline, runs with `row_id` and passes the returned row to `onRowReplaced`. Verify that `pnpm run lint` and `pnpm run build` pass, then check manually: on the Metro Boutique transaction the popover offers it, and after running it offers "Use receipt category".
- [x] 3.6 Document "Categorize with AI" on the details page and in the transaction popover, the new endpoint (with `row_id`) and `can_categorize_items` in `docs/receipts-ai-splits.md` (spending section and API table). Verify by reading the section.

## 4. Integration checks

- [x] 4.1 Run `cd backend && pytest tests/ -v` and confirm that all tests pass.
- [x] 4.2 Run `cd frontend && VITE_API_URL=https://api.example.com VITE_SUPABASE_URL=https://test.supabase.co VITE_SUPABASE_ANON_KEY=test-public-key VITE_BASE_PATH=/ynab-flow/ pnpm run build` and confirm that it succeeds.
- [x] 4.3 Run `openspec validate ai-categorize-receipt-items --strict` and confirm that it passes.

## Workflow follow-up

- Propose a commit and wait for the user's confirmation.
- Archive the change and sync the specs after review.
