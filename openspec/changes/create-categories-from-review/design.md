# Design

## Context

See proposal.md - Why. Current state that shapes the approach:

- `CategoryPicker` (`frontend/src/components/SearchablePicker.tsx`) filters `CategoryGroup[]` passed down from `App.tsx` (`useQuery(['categories', planId])` → `GET /plans/{plan_id}/categories`). It is used by `ReviewTable`, `SplitEditor`, `RulesManager` and `ReceiptDetailPanel`; none of them receives the plan ID through the picker. `PayeePicker` already shows a "Use \"X\"" line for free text.
- Categories are identified by the local `categories.id`, mapped to `ynab_category_id` on push (`write_back_service._category_id`, `CategoryDirectory.ynab_id`). `SyncService.sync_categories` upserts by `ynab_category_id`, so a category stored locally with the ID YNAB returned is matched, not duplicated, by the next sync.
- `YnabClient` has `_get` / `_post` with `YNABAPIError(status_code)`; existing paths use `/budgets/{id}/…`. The current YNAB spec (v1.92) documents creation as `POST /plans/{plan_id}/categories` with body `{"category": {"name", "category_group_id"}}` → `201 {"data": {"category", "server_knowledge"}}`.
- `CategoryGroup` stores no `hidden`/internal flag; YNAB's internal groups are synced like any other group.

## Goals / Non-Goals

**Goals:**
- One shared creation path used by every category picker, with the picker unchanged for callers that do not opt in.
- No change to write-back, splits, rules, receipts or training: a created category is an ordinary synced category.

**Non-Goals:**
- Creating or editing category groups; renaming, hiding or deleting categories.
- Offline or deferred creation (decided during exploration: categories are created in YNAB right away).

## Decisions

### 1. Backend endpoint and YNAB call
`POST /plans/{plan_id}/categories` with `{"name": "…", "category_group_id": "<local group id>"}`:
1. Trim the name; empty → 422.
2. If a non-deleted category of the plan has the same name ignoring case → return it with `200` and `"existing": true`, without calling YNAB.
3. Resolve the group: it must belong to the plan, be non-deleted and not internal (decision 3) → otherwise 422 with the reason.
4. `YnabClient.create_category(plan.ynab_plan_id, group.ynab_category_group_id, name)` → `POST /plans/{id}/categories`. Store `Category(category_group_id=group.id, ynab_category_id=returned id, name=returned name)`; if that YNAB ID already exists locally (a sync raced the request), reuse that row. Commit and return `201 {"id", "name", "group_id", "existing": false}`.
- YNAB errors map to plain messages: 400 → 422 with YNAB's detail; 401/403 → 502 "The YNAB token cannot create categories…"; 429 → 503 "YNAB's hourly request limit was reached. Try again later."; other status → 502; `httpx` connection errors → 503 "Could not reach YNAB." Nothing is stored on any error.
- The logic lives in `src/categories.py` (`create_category(db, client, plan, name, group_id)`) so it can be tested without HTTP; the endpoint only maps exceptions. The YNAB client comes from the existing `get_ynab_client` dependency so tests override it as they do for sync.
- *Alternative:* creating with the `/budgets/` path used elsewhere — the documented path for creation is `/plans/`, so the new method uses it; existing GET paths are left alone.

### 2. Duplicate check, both sides
The picker hides the create line when the trimmed query equals an existing category name ignoring case (it already lists that category). The server repeats the check (decision 1.2) so a second tab or a race cannot create a duplicate; returning the existing category lets the picker select it as if it had been created.

### 3. Internal groups by name
Exclude groups named "Internal Master Category", "Credit Card Payments" and "Hidden Categories" (YNAB's fixed names) in both the picker's group list and the server check, via one constant per side.
- *Alternative:* store YNAB's `hidden`/internal flags on `CategoryGroup` — needs a migration and a sync change for three well-known names; not worth it now.

### 4. Frontend: a creation context instead of threading props
`App.tsx` provides a `CategoryCreationContext` value `{create(name, groupId) → Promise<{id, name}>}` built from the selected plan: it calls the API, then refreshes `['categories', planId]` (setQueryData with the new category inserted, then invalidate). `CategoryPicker` reads the context; when present and the trimmed query matches nothing, it shows a create line: `+ Create "<name>" in [group select]`. Enter or click creates; while pending the line shows a spinner; on success it calls `onChange(name, id)` like a normal pick; on failure it shows the error under the line and keeps the query.
- The default group is stored per plan in `localStorage` (`ynab-flow:new-category-group:<planId>`, wrapped in try/catch) and falls back to the first allowed group.
- `ReceiptDetailPanel` and `SplitEditor` get creation for free through the context; `RulesManager` too. Callers outside the provider (none today) keep the old behaviour.
- *Alternative:* add `planId`/`onCreate` props to every picker caller — four call sites and two intermediate components to thread through; the context keeps callers unchanged.

### 5. Keyboard and portal behaviour
The picker's dropdown is a portal; the group `<select>` lives inside it, so the existing outside-click handler (which checks the dropdown ref) keeps the dropdown open while the select is used. Enter in the input with a create line visible and no highlighted existing category triggers creation; Escape closes as today.

## Risks / Trade-offs

- [A typo creates a real YNAB category] → accepted during exploration; it is renamed or deleted in YNAB and the next sync applies that. The create line shows the exact name and group before anything is sent.
- [YNAB may reject the `/plans/` path for older tokens or change the schema] → mocked tests pin the request shape; a 404/400 surfaces YNAB's message instead of failing silently.
- [Rate limit of 200 requests/hour per token, shared with sync and push] → one request per created category; a 429 is reported in plain terms.
- [Internal group names are matched by name] → if YNAB renames them, the server would let YNAB refuse the request and show its reason.

## Migration Plan

No database migration. Deploy backend and frontend together; rollback is a revert. Categories created meanwhile stay in YNAB and keep syncing normally.
