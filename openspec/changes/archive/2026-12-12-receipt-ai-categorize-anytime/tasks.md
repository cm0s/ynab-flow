# Tasks

## 1. Categorize from a transaction at any time (backend)

- [x] 1.1 In `backend/src/ai/categorize_items.py`, replace `include_ai` and `protected_indexes` with sent sources (design D1): `prepare(receipt, resolved, sources)` and `store(receipt, answers, writable_indexes)`, where `store` re-resolves and writes only items whose current source is still in the sent set and never a *user* item. Keep the receipts-page and bulk callers on `{uncategorized}` / `{uncategorized, ai}`. Verify that the existing tests in `tests/test_spending.py`, `tests/test_receipts_page.py` and `tests/test_ai_categorize.py` pass unchanged.
- [x] 1.2 In `backend/src/main.py`, make `POST /receipts/{id}/categorize-items` send `{uncategorized, ai, row, split}` when `row_id` is given, for both the estimate and the run. Verify with new tests in `tests/test_receipts_page.py` using the fake transport (`tests/ai_fakes.py`):
  - a receipt linked to a row whose category the user edited is sent and stores *ai* categories; the row's category, memo, status and splits are unchanged;
  - a split row's items are sent, and the saved split lines are unchanged;
  - a *user* item is never sent or written, also when set while the request runs;
  - without `row_id`, row- and split-sourced items are still protected (`422` when nothing else is left).
- [x] 1.3 In `backend/src/receipts/matching.py`, make `can_categorize_items` used by `receipt_views` answer with the transaction scope: true when any item has no *user* category and no deleted-category note. Verify in `tests/test_receipt_matching.py` that a receipt linked to a user-categorized row has `can_categorize_items` true with AI on, false when every item has a user category, and false with AI off.
- [x] 1.4 Verify in `tests/test_receipt_matching.py` that after an AI run on a row the user set to another category, the view offers `category_suggestion` with the AI category (one item) or `split_suggestion` (different categories), while the item still resolves to source *row* in `tests/test_spending.py`.

## 2. Memo proposal

- [x] 2.1 In `backend/src/receipts/matching.py`, add `memo_suggestion` to primary receipt views: the descriptions of the items considered (fitting items, else all), joined with ", ", only when there is no split suggestion; null otherwise and for proposed or supporting receipts. Verify with tests in `tests/test_receipt_matching.py`: one item, several items sharing one category, different categories (null), proposed receipt (null), items without descriptions (null).
- [x] 2.2 Add `memo_suggestion` to `ReceiptView` in `frontend/src/api/client.ts`, and a pure helper `appendMemo(current, text)` in `frontend/src/lib/receipts.ts` (joined with " · ", cut to 200 characters, null when the text is already in the memo, case-insensitively). Verify with unit tests in `src/lib/receipts.test.ts`, added to the `test:flow` script (`node --test`, like `splits.test.ts`).
- [x] 2.3 In `ReceiptBadge.tsx`, show "Add item to memo" / "Add items to memo" for the linked primary receipt when `appendMemo` returns a value. In `ReviewTable.tsx`, apply it via `onUpdateRow(index, { editedMemo })`, from the current `editedMemo || original_memo`. Verify in the running app that the memo cell updates, the category and status are unchanged, and the button disappears afterwards.

## 3. Popover always visible

- [x] 3.1 Add `useAnchoredPopover` in `frontend/src/lib/` (design D4): placement below or above, `maxHeight` from the visible space, recomputed on captured `scroll` and on `resize`, closing when the anchor leaves the viewport, and listeners removed on close. Verify with `node --test` unit tests of the pure placement function (below, above, small window), added to `test:flow`.
- [x] 3.2 Use the hook in `ReceiptBadge.tsx` (the review table; the split editor has no receipt popover). Verify in the running app that the popover of the last visible row opens above and is fully visible, that it follows the badge when the table scrolls, and that it fits a short window.

## 4. Docs and checks

- [x] 4.1 Update `docs/receipts-ai-splits.md`: categorizing from a transaction also covers row- and split-categorized items and only protects user item choices; the memo proposal; the popover placement. Verify by reading the section against the specs.
- [x] 4.2 Run `cd backend && pytest tests/ -v`, then `cd frontend && pnpm run lint` and the placeholder `pnpm run build` from `AGENTS.md`. Verify that all pass.

## Workflow follow-up

- Archive the change and sync the `spending-analysis` and `receipt-matching` specs after review.
