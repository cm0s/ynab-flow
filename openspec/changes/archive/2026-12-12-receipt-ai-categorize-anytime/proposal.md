# Proposal

## Why

"Categorize with AI" disappears from a transaction's receipt popover as soon as the user sets or accepts the row's category, because every receipt item then resolves to the row's category and the AI is locked out. The user still wants the AI's per-item view at that point, for example to see whether a one-category purchase should really be split. A one-item receipt also gives nothing beyond a category, although its item text ("Running shoes") is what the user would want in the YNAB memo. Finally, the receipt popover opens below its badge without checking the space left, so on the last visible rows it is cut off at the bottom of the window.

## What Changes

- From a transaction's receipt popover, "Categorize with AI" is offered whenever AI is on and the linked primary receipt has items without a user-chosen item category, also when the row's category was set, accepted or split by the user. Items that take their category from the row or from its split lines are then sent to the AI as well, and their AI category is stored.
- The AI result stays a suggestion: the row's category, split lines, memo and status are never changed by the run. "Use receipt category" and "Use receipt split" reflect the new item categories, as today.
- Item categories chosen by the user on the Receipts page stay protected from every AI request. The receipt details page keeps its current rule (only uncategorized and AI items).
- New "Add item to memo" proposal on the transaction when the receipt suggests one category rather than a split (one item, or all items sharing one category): it appends the item descriptions to the row's memo, as a user edit, without changing the category. The proposal is hidden when the memo already contains that text.
- Several items with different categories keep leading to "Use receipt split" (unchanged); several items sharing one category keep leading to "Use receipt category", now together with "Add items to memo".
- The receipt popover always stays fully visible: it opens above its badge when there is more room there, its height is capped to the visible space, and it follows its badge on scroll and window resize.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `spending-analysis`: categorizing a linked receipt's items from the transaction is offered and may write items whose category comes from the row or its split lines; only user item choices are protected there.
- `receipt-matching`: the receipt popover suggests the receipt items as memo text when it suggests a single category, and stays fully visible in the window.

## Impact

- Backend: `src/ai/categorize_items.py` (`prepare`, `store`, `protected_indexes` take the sources to send and protect), `src/receipts/matching.py` (`can_categorize_items` for the transaction, memo text in `receipt_views`), `src/main.py` (`POST /receipts/{id}/categorize-items` with `row_id` uses the wider sources and returns the refreshed row).
- Frontend: `ReceiptBadge.tsx` (button condition, "Add item to memo", popover placement), `ReviewTable.tsx` (applies the memo as an edited memo), `api/client.ts` (new receipt view field).
- Tests: `test_receipts_page.py`, `test_receipt_matching.py`; no new dependency, no migration, no change to what is pushed to YNAB beyond the memo the user chooses to apply.
- Docs: `docs/receipts-ai-splits.md`.
