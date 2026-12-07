# Proposal

## Why

The category picker on the Review Transactions page only lists categories synced from YNAB, so a category that does not exist yet cannot be used: the user has to leave the app, create it in YNAB, sync, and come back. Payees already accept a new name; categories cannot, because a transaction needs a real YNAB category ID. The YNAB API can now create categories (`POST /plans/{plan_id}/categories`, added in API v1.78.0), so the app can create a real category on the spot.

## What Changes

- Typing a category name that matches no existing category offers **Create "<name>" in [group]** in the category picker. Choosing it creates the category in YNAB right away, stores it locally under its YNAB ID, and sets it on the row.
- The group defaults to the group last used for a new category (remembered per budget in the browser) and can be changed in the same line. YNAB's internal groups ("Internal Master Category", "Credit Card Payments", "Hidden Categories") are not offered. Creating new groups is not part of this change.
- A name that matches an existing category (ignoring case and surrounding spaces) offers that category instead of creating a duplicate; the backend enforces the same rule.
- The new category appears immediately in every category picker, because they all read the same category list: review table, split editor, rules and receipt item categories. The next YNAB sync recognises it by its YNAB ID, so no duplicate is created.
- If YNAB refuses the request or cannot be reached, nothing is stored and the picker shows the reason (for example a read-only token or the hourly rate limit).

Out of scope: creating, renaming or deleting category groups; renaming or deleting categories (done in YNAB, picked up by sync); category goals and notes.

## Capabilities

### New Capabilities
- `category-management`: Creating YNAB categories from the app (validation, duplicate prevention, allowed groups, error handling) and making them available everywhere categories are chosen.

### Modified Capabilities
<!-- None: categories are still identified by their YNAB category ID (transaction-classification); write-back, splits, rules and training need no requirement change. -->

## Impact

- Backend: `src/ynab_client.py` (`create_category`), a new endpoint `POST /plans/{plan_id}/categories` in `src/main.py`, category creation logic in `src/categories.py`. No schema change: the created category is stored in the existing `categories` table.
- Frontend: `SearchablePicker.tsx` (`CategoryPicker` create line with group select), a category-creation context provided in `App.tsx` so every picker can create, `api/client.ts`.
- External: one YNAB write request per created category (counts toward the 200 requests/hour limit); the YNAB token must allow writes, as it already must for pushing transactions.
- Tests: respx-mocked YNAB only; no real YNAB call.
