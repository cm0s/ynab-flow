# Design

## Context

See proposal.md for the motivation and specs/ for the required behavior.

- Item categories resolve as user > split line > trusted row > AI > uncategorized (`src/receipts/items.py::resolve`). Only *user* and *ai* categories are stored on the item.
- `categorize_items.prepare` sends items whose resolved source is *uncategorized* (plus *ai* with `include_ai`); `store` skips *user* items and the `protected_indexes` (resolved *split* or *row*). `can_categorize_items` uses the same sources. That is why a user-set row category hides the button.
- Receipt suggestions (`matching.suggestions`) are built from the **stored** user/AI item categories, not the resolved ones. An AI category stored under a row category is therefore already used by "Use receipt split" / "Use receipt category", while spending keeps the row's category.
- The pushed memo is `edited_memo or original_memo`, cut to `YNAB_MEMO_LIMIT` (200).
- `ReceiptBadge` portals its popover to `<body>` with `position: fixed`, `top = badge.bottom + 4`, `maxHeight: 60vh`, and never recomputes it. The review table card scrolls on its own (`maxHeight: 65vh`).

## Goals / Non-Goals

**Goals:**
- Widen what an explicit "Categorize with AI" from a transaction sends and may write, without changing the item precedence.
- Add the memo proposal next to the single-category proposal, applied through the existing row edit path.
- Make the popover placement robust without a new dependency.

**Non-Goals:**
- No change to the receipt details page or to bulk "Categorize items" (they keep protecting split and row categories).
- No automatic application of AI results to the row.
- No change to how spending resolves item categories, and no migration.

## Decisions

### D1. A "scope" for which item sources are sent and protected
`prepare` and `store` take the set of resolved sources to send, replacing the `include_ai` flag and the separate `protected_indexes` call:
- receipts page / bulk: send `{uncategorized}` or `{uncategorized, ai}`, protect `{user, split, row}` (unchanged);
- transaction (`row_id` given): send `{uncategorized, ai, row, split}`, protect `{user}`.

`store` still re-resolves after the call and skips anything outside the sent sources, so a user item choice made while the request ran is never overwritten. `can_categorize_items(receipt, directory, from_row=True)` answers with the transaction scope; `receipt_views` passes it because it is only used on transactions.

*Alternative:* a separate endpoint for the transaction. Rejected: the existing `row_id` parameter already identifies that case and returns the refreshed row.

### D2. Keep the precedence; rely on stored AI categories for suggestions
The AI category written under a row or split category stays hidden in spending until the user applies a suggestion, since the row is still the household's choice. No change to `resolve`. *Alternative:* let an explicitly requested AI category win over the row. Rejected: it would make spending disagree with the transaction the user approved.

### D3. Memo text comes from the backend, the memo edit from the frontend
`receipt_views` adds `memo_suggestion` (string or null) to primary linked receipts: the descriptions of the items considered for the suggestion (fitting items, else all items) joined with ", ". It is set only when there is no split suggestion. The frontend builds the new memo as `current ? current + " · " + text : text`, cut to 200 characters, and applies it with the existing `onUpdateRow(index, { editedMemo })`, the same path as typing in the memo cell. It hides the button when the current memo contains the text, case-insensitively. The label is "Add item to memo" for one item and "Add items to memo" otherwise.

*Alternative:* a backend endpoint that writes `edited_memo`. Rejected: memo edits already go through the row update path, with its pending/undo behavior.

### D4. Popover placement
On open, and on `scroll` (captured, so the table card's own scroll counts) and `resize`, the popover reads the badge rect and computes:
- `below = innerHeight - rect.bottom - 8`, `above = rect.top - 8`;
- opens below when its measured height fits below or `below >= above`, else above (`bottom = innerHeight - rect.top + 4`);
- `maxHeight = max(side) - 4`, content scrolls;
- closes when the badge is entirely outside the viewport.

The logic goes into a small `useAnchoredPopover` hook in `frontend/src/lib/` (the pure placement in `popover.ts`, so it can be tested with `node --test`).

*Alternative:* a positioning library (Floating UI). Rejected for one popover: it adds a dependency.

## Risks / Trade-offs

- [The AI may pick a category different from the user's row category, and the popover then suggests changing it.] → It is only a suggestion; the row keeps the user's category until they click.
- [Re-running from a split row sends items already covered by the user's split lines, which costs a request.] → The estimate is shown first, as for every AI request.
- [Memo cut to 200 characters can drop the end of the item text.] → Same limit as everything pushed to YNAB; the full text stays on the receipt.
- [Scroll listeners on every open popover.] → Only while it is open; removed on close.
