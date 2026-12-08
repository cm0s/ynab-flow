# Tasks

## 1. Rounding gap tolerance (backend)

- [x] 1.1 In `backend/src/receipts/matching.py` add `SPLIT_GAP_TOLERANCE = 50`. Extend `split_suggestion` with the fallbacks "items within 0.05" and "total within 0.05" after the exact cases, applied only when the receipt and row currencies match or either is unknown, with the gap put into the largest line using the existing memo suffix and ≤ 0 guard. Verify with new tests in `tests/test_receipt_matching.py`: the 63.52 vs -63.50 case gives -15.40/-47.88/-0.22, a 0.10 gap gives `[]`, and an exact fit has no difference memo.
- [x] 1.2 Update the "Receipts never change bank values" section of `docs/receipts-ai-splits.md` to describe the 0.05 rounding tolerance. Verify by reading the section.

## 2. Item categories, merging and single-category suggestion (backend)

- [x] 2.1 Make `split_suggestion` keep each chosen item's receipt index (from the unfiltered item list) and accept an optional `CategoryDirectory`. When one is given, fill `category_id` from the stored user or AI item category (live in the plan). Verify with a test where user-chosen categories appear on the lines and an item with a row-derived or deleted category gets `""`.
- [x] 2.2 Merge lines with the same non-empty category: sum the amounts, join memos with ", " (≤ 200 characters), keep first-appearance order, and leave uncategorized lines separate. Verify with the Bread/Milk/Soap test (two lines, memo "Bread, Milk") and an assertion that the lines still sum to the bank amount.
- [x] 2.3 Add `category_suggestion` (`{category_id, category_name}` or `null`) to `receipt_views`. It is set when all considered items (the chosen items, or all items when no amount fits) share one user or AI category; `split_suggestion` is then `[]`. Verify with tests: all items in one category gives a suggestion and no split, the same holds when amounts do not fit, and a mix of one category with uncategorized items gives no suggestion.
- [x] 2.4 Give `receipt_views` an optional `directory` parameter. In `_batch_rows_to_dicts` (`backend/src/main.py`), build one `CategoryDirectory` per plan per call and pass it in. Verify through `GET /import-batches/{plan}/active` in the tests above, and check that existing receipt tests pass unchanged.
- [x] 2.5 Document category-carrying receipt splits, merging and "Use receipt category" in `docs/receipts-ai-splits.md` (review table section, plus the `category_suggestion` field in the API notes). Verify by reading the section.

## 3. "Use receipt category" (frontend)

- [x] 3.1 Add `category_suggestion: {category_id: string; category_name: string} | null` to `ReceiptView` in `frontend/src/api/client.ts`. Verify that `pnpm run build` type-checks.
- [x] 3.2 In `ReviewTable.tsx`, add a handler that clears saved split lines (`clearSplits` → `onRowReplaced`) when present, then calls `onUpdateRow(index, {editedCategory, editedCategoryId})`, closes the split editor, and leaves the status unchanged. Pass it to `SplitEditor` as `onUseCategory` together with the linked receipt's `category_suggestion`. Verify that `pnpm run build` and `pnpm run lint` pass.
- [ ] 3.3 In `SplitEditor.tsx`, render a "Use receipt category" button next to the suggestion buttons when a category suggestion is given. Verify manually on the Galaxus row: the button appears, applying it sets "Gifts > Forney family", and the row stays pending.
- [ ] 3.4 In `ReceiptBadge.tsx`, show the same "Use receipt category (<name>)" action for the linked primary receipt, wired to the same handler. Verify manually that the popover action updates the row category.

## 4. Integration checks

- [x] 4.1 Run `cd backend && pytest tests/ -v` and confirm that all tests pass.
- [x] 4.2 Run `cd frontend && VITE_API_URL=https://api.example.com VITE_SUPABASE_URL=https://test.supabase.co VITE_SUPABASE_ANON_KEY=test-public-key VITE_BASE_PATH=/ynab-flow/ pnpm run build` and confirm that it succeeds.
- [x] 4.3 Run `openspec validate receipt-categories-to-split --strict` and confirm that it passes.

## Workflow follow-up

- Propose a commit and wait for the user's confirmation (never commit automatically).
- Archive the change after review and sync the specs.
