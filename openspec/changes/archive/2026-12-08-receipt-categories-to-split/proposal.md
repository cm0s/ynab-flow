# Proposal

## Why

The categories chosen for the items of a linked receipt (by the user or by the AI) never reach the transaction. "Use receipt split" leaves every line's category empty. It is not offered at all when the receipt and the bank amount differ by a few cents, as with Swiss 5-centime rounding (receipt CHF 63.52, bank CHF -63.50). The user has to re-enter by hand what they already said on the receipt.

## What Changes

- "Use receipt split" is offered when the linked receipt's items (or its total) differ from the bank amount by at most CHF 0.05. The difference goes into the largest line, as already happens when the receipt total matches the bank amount exactly.
- Each suggested split line takes the category of its receipt item when the user or the AI chose that category. Items without such a category leave the line's category empty, as today.
- Suggested lines that share a category are merged into one line with the summed amount and the item descriptions joined in the memo.
- When every item of the suggestion ends up in one category, no split is suggested. The receipt offers **"Use receipt category"** instead, which sets that category on the row (clearing any saved split lines).
- As today, suggestions only fill the editor or the row edit. Nothing is saved until the user clicks Save, and the row stays pending until approved.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `split-transactions`: the receipt-based split suggestion tolerates a gap of up to 0.05, carries item categories, merges lines by category, and gives way to a single row category when all items share one.
- `receipt-matching`: the "receipt total differs from bank amount" scenario now also covers items that differ from the bank amount by a small rounding gap.

## Impact

- Backend: `src/receipts/matching.py` (`split_suggestion`, `receipt_views`), with item categories from `src/receipts/items.resolve`; `src/main.py` passes the plan's `CategoryDirectory` when serializing rows. The receipt view gains a `category_suggestion` field. Existing fields keep their shape.
- Frontend: `ReviewTable.tsx` and `SplitEditor.tsx` (new "Use receipt category" action), `ReceiptBadge.tsx` (the same action in the receipt popover), `api/client.ts` types.
- Docs: `docs/receipts-ai-splits.md`.
- Tests: `tests/test_receipt_matching.py`, plus frontend build.
- No database migration and no YNAB API change.
