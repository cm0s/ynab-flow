# Design

## Context

- `split_suggestion(receipt, row)` in `backend/src/receipts/matching.py` builds the "Use receipt split" lines. It is called from `receipt_views(row)` for every primary match when rows are serialized (`_batch_rows_to_dicts` in `main.py`). It picks items in this order: all items sum exactly to the bank amount, then an exact subset (partial shipment), then receipt total equals bank amount (gap into largest item). Otherwise it returns `[]`. It always sets `category_id: ""`.
- Item categories are resolved by `src/receipts/items.resolve(receipt, directory)`: user > split > row > AI, with deleted or unknown categories reported as a `note` and no category. Only `user` and `ai` are stored on the item; `split` and `row` are derived from the linked rows themselves.
- The frontend only shows the suggestion for a `linked` primary receipt (`receiptSplitSuggestions` in `ReviewTable.tsx`). Row category edits go through `onUpdateRow(index, {editedCategory, editedCategoryId})` (persisted by `App.handleUpdateRow`). Split clearing goes through `clearSplits(rowId)`, which returns the updated row for `onRowReplaced`.

## Goals / Non-Goals

**Goals:**
- Compute everything server-side in `receipt_views`, so the split editor and the receipt popover read the same ready-made suggestion.
- Keep the existing exact-fit precedence. The tolerance is only a fallback.

**Non-Goals:**
- No automatic application. Nothing is saved without a click, and rows stay pending.
- No change to the item-category precedence in `items.resolve` or to spending analysis.
- No tolerance in receipt *matching* scores. Only the split suggestion changes.
- No currency conversion. The new tolerance applies only when the receipt and the row share a currency (or either is unknown), so a foreign-currency receipt is never forced onto the bank amount. The existing exact cases are unchanged.

## Decisions

1. **Tolerance constant `SPLIT_GAP_TOLERANCE = 50` milliunits (0.05).** The fallback order becomes:
   1. items sum exactly to the bank amount
   2. exact subset
   3. receipt total equals the bank amount
   4. all items sum within 0.05
   5. receipt total within 0.05 (then the items are used and the gap is taken against the bank amount)

   In cases 3–5 the gap between the items' sum and the bank amount goes into the largest item, with the existing "(incl. difference to bank amount)" memo. The existing guard is kept: if any line ends ≤ 0, no suggestion. *Alternative:* a percentage. Rejected because the user's real gaps are fixed rounding steps, and a percentage grows with large purchases.

2. **Item categories are the stored user or AI choice, validated against the plan.** A small helper in `items.py` (`chosen_category`) returns an item's stored category when its source is `user` or `ai` and the category is live in the plan. Deleted or unknown categories give no category, as `resolve` does. *Alternative:* taking `items.resolve` and keeping sources `user`/`ai`. Rejected during implementation: `resolve` ranks the row's own category above AI, and almost every row has one, so AI item categories would never reach a line. `split` is excluded because it would echo the row's own saved split back as a "suggestion". `row` is excluded because it would stamp the row's predicted category on every line. Suggested items keep their receipt index so a category can be looked up after subset selection.

3. **`receipt_views(row, directory=None)` takes the plan's `CategoryDirectory`.** `_batch_rows_to_dicts` builds one directory per plan, from `row.batch.plan_id` and cached per call, and passes it in. Without a directory (other callers, tests), the behavior is today's: no categories and no `category_suggestion`. *Alternative:* resolving categories in the frontend from `items`. Rejected because the precedence and the deleted-category handling live in the backend.

4. **Merging by category.** After categories are assigned, lines with the same non-empty `category_id` merge in order of first appearance. The amount is summed and memos are joined with ", ", truncated to 200 characters. Lines without a category are kept as they are. The total is unchanged by construction.

5. **`category_suggestion` on the receipt view.** It is `{category_id, category_name}` or `null`. It is set when every item considered has the same user or AI category: the chosen items when an amount fit exists, otherwise all receipt items. When it is set, `split_suggestion` is `[]`, because a one-line split is invalid and pointless. *Alternative:* still offering the split with one line. Rejected because validation requires ≥ 2 lines.

6. **Frontend "Use receipt category".**
   - **Split editor:** a new optional `onUseCategory(categoryId, name)` prop renders the button next to the suggestion buttons.
   - **ReceiptBadge popover:** the same action, shown for the linked primary receipt.
   - **Handler in `ReviewTable`:** if the row has saved split lines, it calls `clearSplits` first and passes the result to `onRowReplaced`. It then calls `onUpdateRow(index, {editedCategory: name, editedCategoryId: id})` and closes the split editor. The row's status is not touched.

## Risks / Trade-offs

- [The 0.05 tolerance can hide a real price difference of a few cents] → The adjusted line's memo always states "incl. difference to bank amount", and the user reviews the lines before Save.
- [Serializing rows now resolves item categories for each linked receipt] → One `CategoryDirectory` per plan per request, and `resolve` is in-memory on already-loaded receipts. The cost is negligible at the batch sizes in use.
- [`category_suggestion` from all items when no amount fits could be wrong for partial shipments split across rows] → It is offered only when *every* item shares the same category, so any subset would have that category too.

## Migration Plan

There is no data migration. The API is additive: a new `category_suggestion` field, and `split_suggestion` lines may now carry categories. Roll back by reverting the commit.
