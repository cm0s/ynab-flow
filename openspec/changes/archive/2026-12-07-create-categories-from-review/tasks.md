# Tasks

## 1. Backend: creating a category

- [x] 1.1 Add `YnabClient.create_category(plan_ynab_id, group_ynab_id, name)` posting `{"category": {"name", "category_group_id"}}` to `/plans/{plan_id}/categories` and returning the created category; verify a respx test in `tests/test_sync.py` (or a new `tests/test_categories.py`) checks the path and body and that a 4xx raises `YNABAPIError` with its status code
- [x] 1.2 Add `create_category(db, client, plan, name, group_id)` to `src/categories.py` with the internal-group constant, trimmed-name validation, case-insensitive duplicate check (returns the existing category without calling YNAB), group checks (same plan, not deleted, not internal) and reuse of a row whose YNAB ID already exists; verify unit tests in `tests/test_categories.py` for each case, including that nothing is stored when the client raises
- [x] 1.3 Add `POST /plans/{plan_id}/categories` in `src/main.py` using `get_ynab_client`, returning `201 {id, name, group_id, existing: false}` or `200 … existing: true`, and mapping errors (422 validation or YNAB 400, 502 token/other, 503 rate limit or unreachable); verify API tests with respx: the created category is returned by `GET /plans/{plan_id}/categories`, a following category sync with the same YNAB ID leaves exactly one row, and 401, 429 and a connection error store nothing and return the plain message
- [x] 1.4 Document category creation (what it does, allowed groups, duplicates, errors) in `docs/reliable-import-foundations.md` section 6 and add the endpoint to its API notes; verify the documented request and responses match the tests

## 2. Frontend: create from any category picker

- [x] 2.1 Add `createCategory(planId, name, groupId)` and its response type to `frontend/src/api/client.ts`; verify `pnpm run build` passes
- [x] 2.2 Add `CategoryCreationContext` (provider in `App.tsx` for the selected plan: calls the API, inserts the category into the `['categories', planId]` cache, then invalidates it; remembers the last group per plan in `localStorage` with try/catch); verify `pnpm run build` and `pnpm run lint` pass
- [x] 2.3 Extend `CategoryPicker` with the create line (`+ Create "<name>" in [group]`, internal groups excluded, last-used group preselected, hidden when the trimmed query matches a category ignoring case or is empty, Enter or click creates, spinner while pending, error shown and query kept on failure, `onChange(name, id)` on success); verify `pnpm run lint` and, in the running app, that a category created on one review row is listed in another row's picker, in the split editor and in rules without a reload

## 3. Integration checks

- [x] 3.1 Run `pytest tests/ -v` in `backend/` and the placeholder production build command from AGENTS.md in `frontend/`; verify both pass
- [x] 3.2 In a local throwaway app with a respx- or stub-backed YNAB client (no real YNAB call): create a category from the review table, pick it on another row, try a duplicate with different letter case, and simulate a YNAB failure; verify the behaviour matches `specs/category-management/spec.md`
