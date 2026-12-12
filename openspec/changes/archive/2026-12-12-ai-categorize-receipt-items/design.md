# Design

## Context

- **Category resolution.** Item categories are resolved on read by `src/receipts/items.resolve` (user > split > row > AI). `row_category(row)` returns the row's sent, edited or predicted category, with no notion of review. Spending (`src/receipts/spending.py`), the receipt details and the "Use receipt category" / "Use receipt split" suggestions all go through `resolve` or the stored item values.
- **AI item categorization.** It lives in `src/ai/categorize_items.py`:
  - `prepare` selects items whose resolved source is `uncategorized`;
  - `request` calls `ai.call("categorize_items", ai.settings.ai_model, …, effort="low")`;
  - `store` writes `category_source: "ai"`.
  The only caller is `POST /receipts/categorize-items` (bulk, Spending tab), which offers an estimate first.
- **Model routing and settings.** `client.model_for(settings, purpose)` routes `extract` to the extraction model and everything else to `ai_model`; `PURPOSES` drives the per-purpose estimates in the AI status. Settings resolve stored value > env > default (`src/settings.py`), with "same as suggestions" for extraction stored as an empty value.
- **Review state.** A row is user-edited when `precedence.user_edited(row, "category")` is true. Its review status is `status` (`pending` / `accepted` / `ignored`; auto-approved rows are stored `accepted`). Rows in YNAB have `write_state` in `COMPLETED`.

## Goals / Non-Goals

**Goals:**
- An unreviewed prediction never blocks item categorization or poses as an item category.
- One-click, per-receipt AI categorization where the item details are visible.
- The model for this task is chosen separately and priced correctly.
- A narrow seam, so another categorizer (a local classifier, TypeSafe Jev) could be added later.

**Non-Goals:**
- Changing the precedence between a *trusted* row category and AI item categories. A trusted single row category still wins over AI, as today.
- Showing the unreviewed row guess as a hint on items.
- An item-history layer or local ML for items.
- Non-Claude providers.

## Decisions

1. **The trust rule lives in `items.row_category`.**
   - **Rule:** a row's category is used for its items only if any of these holds:
     - `write_state in COMPLETED`, using the sent category as today;
     - `user_edited(row, "category")`;
     - `row.status == "accepted"`.
     Otherwise it returns `None`.
   - **Why here:** `resolve`, spending, `prepare` and the transaction suggestions all inherit the rule with no other change.
   - **Status values:** `ignored` rows are not trusted. An ignored row is not a purchase the user stands behind.
   - **Alternative:** a separate "AI may fill" check that keeps the guess in reports. Rejected in exploration because a 2% guess shouldn't drive spending figures.

2. **Two selection modes in `categorize_items.prepare`.**
   - `prepare(receipt, resolved, include_ai=False)` sends items whose source is `uncategorized` (bulk, unchanged).
   - With `include_ai=True` it also sends items whose source is `ai` (details page).
   - `store` already skips `user` items. It is extended to never write over an item whose resolved source is `split` or `row`. That can't happen through `prepare`, but it guards against a row being trusted between `prepare` and `store`.

3. **Per-receipt endpoint `POST /receipts/{receipt_id}/categorize-items`.**
   - Body: `{"plan_id", "estimate_only"}`.
   - With `estimate_only` it returns `{requests, estimate_usd, spent_usd, budget_usd, remaining_usd, model}`, in the same shape as the reread estimate.
   - Otherwise it runs one request and returns the receipt detail plus `{items_filled}`.
   - Errors: `409` when AI is off or the budget is reached, `502` when the AI fails, `422` when there is nothing to categorize.
   - An optional `row_id` in the body makes the response also carry `row`, the transaction's `_row_view` after the run. The popover uses it with `onRowReplaced`, so its `category_suggestion` / `split_suggestion` refresh without reloading the batch. There is no single-row GET endpoint today.
   - **Why a new endpoint:** the bulk endpoint's response is a count report. The details page needs the refreshed detail, as `reread` returns. The work itself is shared with the bulk path (prepare, request, store).

4. **The model setting follows the extraction model's pattern, with a different default.**
   - New `STORED_ITEMS_MODEL = "ai_items_model"` and env `AI_ITEMS_MODEL`.
   - Resolution: stored > env > built-in `claude-sonnet-5-5`. The stored sentinel `"same"` means the suggestions model. It is an explicit value, because the empty value already means "not set".
   - `Settings.ai_items_model` and `items_model_source` are added. `model_for(settings, "categorize_items")` returns it.
   - `categorize_items.request` uses `model_for` instead of `ai.settings.ai_model`.
   - The settings API and `AISettings.tsx` get a third picker, with prices and the per-purpose estimate already computed from `PURPOSES`.

5. **Categorizer seam.**
   - `categorize_items.request` becomes the implementation of a small protocol: `categorize(receipt_context, items, allowed_categories) -> {index: category_id | None}`, with optional confidence ignored for now.
   - Only the Claude implementation exists. It is selected where the endpoints call it today.
   - This is a refactor of one function's signature, not a plugin system.

6. **Frontend.**
   - `ReceiptDetailPanel` shows "Categorize with AI" in the Items header when AI is on and an item is `uncategorized` or `ai`.
   - The button asks for the estimate ("One AI request, about $0.005 with Claude Sonnet 5.5 …"), then runs on confirmation and replaces the detail.
   - **Transaction popover (`ReceiptBadge`):** for the linked primary receipt it shows "Categorize with AI" when the receipt view's new `can_categorize_items` flag is true. It runs the same estimate-then-run flow, inline in the popover, with `row_id`, and passes the returned `row` to `onRowReplaced`.
   - **`can_categorize_items`:** computed in `receipt_views` with the plan's directory, already passed in since `receipt-categories-to-split`. It is true when AI is on (`settings.ai_feature`) and at least one item resolves to `uncategorized` or `ai`. Computing it server-side spares the review table a features fetch and a per-receipt item resolution.
   - `SpendingReport` and the bulk flow are unchanged.

## Risks / Trade-offs

- [Spending totals change: receipts linked to pending rows become uncategorized] → This is intended and shows in the uncategorized share. It reverses as rows are approved. It is noted in the docs.
- [An auto-approved row (confidence ≥ 0.95) counts as trusted although nobody looked at it] → The same threshold already lets it go to YNAB. Treating it as less trustworthy for items than for YNAB would be inconsistent.
- [Re-running on AI items costs money each time] → An estimate is always shown first, and the run counts against the monthly budget.
- [A trusted row category still hides more precise AI item categories on multi-item receipts] → Existing precedence, left out of scope. The user can split the row or set item categories.

## Migration Plan

No data migration: categories are resolved on read, so existing data takes the new rule at once. Existing AI item categories keep their values. Roll back by reverting the commit. The new setting is ignored by older code.
