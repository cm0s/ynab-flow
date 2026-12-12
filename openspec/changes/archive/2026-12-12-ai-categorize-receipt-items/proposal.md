# Proposal

## Why

A receipt's item descriptions ("Abelli 2.0 veste bomber ouatée", "bâton d'unihockey enfants") say much more about the right category than the bank text does. Yet item categories are hard to get today:
- AI item categorization can only be started in bulk from the Spending tab.
- It skips every item of a receipt linked to a row with any category. That includes an unreviewed ML guess at 2% confidence, which then shows as "bank row" and blocks both the AI and the "Use receipt category" / "Use receipt split" actions on the transaction.

## What Changes

- **Only a reviewed row category flows into its receipt items.** A linked row's category counts as an item category only when it is trusted:
  - the user set or edited it;
  - the row is accepted (approved by the user, or auto-approved at confidence ≥ 0.95);
  - the row is already in YNAB.
  Otherwise its items are *uncategorized*, in the receipt details and in spending reports alike. Split lines keep counting as before, since the user writes them.
- **"Categorize with AI" on the receipt details page**, for one receipt. As for "Read again with AI", it shows the cost estimate first. It categorizes the items that are uncategorized or have an AI category, and never changes an item the user categorized or one covered by a split line or a trusted row category.
- **"Categorize with AI" in the transaction's receipt popover too**, for its linked receipt, with the same estimate and rules. Afterwards the popover refreshes, so "Use receipt category" / "Use receipt split" can be applied right away.
- **Its own model setting.** Item categorization gets an "Item categorization" model in Settings, next to the suggestions and receipt-reading models. The built-in default is Claude Sonnet 5.5, and "same as suggestions" is available. Estimates are priced for that model.
- **Unchanged:** the bulk "Categorize items" action in the Spending tab, and the transaction actions from `receipt-categories-to-split`, which pick up the new AI item categories without changes.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `spending-analysis`: the row category counts for items only when trusted, and AI item categorization can be requested for one receipt from its details, re-categorizing items whose category came from the AI.
- `ai-settings`: a third model choice, for item categorization, priced like the other two.

## Impact

- Backend:
  - `src/receipts/items.py`: trusted row category in `row_category`/`resolve`.
  - `src/ai/categorize_items.py`: which items are sent; a categorizer boundary.
  - `src/ai/client.py` and `src/settings.py`: the new model purpose and setting.
  - `src/main.py`: the per-receipt categorize endpoint (optionally returning the refreshed row) and settings payload.
  - `src/receipts/matching.py`: a `can_categorize_items` flag on receipt views.
- Frontend:
  - `ReceiptDetailPanel.tsx`: button, estimate and result.
  - `ReceiptBadge.tsx`: the same action in the transaction popover.
  - The Settings model picker.
  - `api/client.ts`.
- Spending totals: the uncategorized share rises for receipts linked to unreviewed rows, and drops back as rows are approved.
- Docs: `docs/receipts-ai-splits.md`.
- No database migration. A non-Claude backend (such as TypeSafe's Jev) is out of scope; the categorizer boundary only keeps that possible.
