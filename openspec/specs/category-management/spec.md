# category-management Specification

## Purpose

Let the household create a missing YNAB category while choosing a category in the app, so it can be used straight away on any transaction without leaving the app.

## Requirements

### Requirement: Offer to create a category that does not exist
When the text typed in a category picker matches no existing category, the picker SHALL offer to create a category with that name in a chosen category group. The name SHALL be trimmed and SHALL NOT be empty.

#### Scenario: New name typed
- **WHEN** the user types "Pet food" and no category has that name
- **THEN** the picker offers to create "Pet food" and shows the group it will be created in

#### Scenario: Only spaces typed
- **WHEN** the user types only spaces
- **THEN** no creation is offered

### Requirement: Create the category in YNAB right away
Creating a category SHALL create it in YNAB immediately in the chosen group, store it locally under the category ID YNAB returns, and select it for the row or line being edited. A later YNAB sync SHALL recognise it by that ID and SHALL NOT create a duplicate.

#### Scenario: Create and use
- **WHEN** the user creates "Pet food" in the group "Everyday" while editing a row
- **THEN** the category exists in YNAB, the row's category is "Pet food" with its YNAB category ID, and pushing the row sends that ID

#### Scenario: Sync after creation
- **WHEN** a YNAB sync runs after "Pet food" was created from the app
- **THEN** there is still exactly one "Pet food" category

### Requirement: Make a created category available everywhere
A created category SHALL appear immediately, without a page reload, in every place a category is chosen: review rows, split lines, rules and receipt item categories.

#### Scenario: Another transaction
- **WHEN** the user has created "Pet food" on one row and opens the category picker of another row
- **THEN** "Pet food" is listed under its group

### Requirement: Prevent duplicate categories
A name that matches an existing non-deleted category of the budget, ignoring letter case and surrounding spaces, SHALL NOT be created again; the existing category SHALL be offered instead.

#### Scenario: Different letter case
- **WHEN** the user types "pet food" and the category "Pet food" exists
- **THEN** no creation is offered and "Pet food" can be selected

#### Scenario: Duplicate sent to the server
- **WHEN** a creation request names a category that already exists in the budget
- **THEN** nothing is created in YNAB and the existing category is returned

### Requirement: Choose the group for a new category
The group SHALL be chosen from the budget's non-deleted category groups, excluding YNAB's internal groups ("Internal Master Category", "Credit Card Payments", "Hidden Categories"). The group last used for a new category SHALL be preselected. Creating category groups is not supported.

#### Scenario: Default group
- **WHEN** the user created the last new category in "Everyday" and now types another new name
- **THEN** "Everyday" is preselected and another group can be chosen

#### Scenario: Internal group
- **WHEN** a creation request names the "Credit Card Payments" group
- **THEN** it is refused with the reason and nothing is created

### Requirement: Report a failed creation without changing anything
When YNAB refuses the request or cannot be reached, nothing SHALL be stored locally, the row SHALL keep its previous category, and the reason SHALL be shown in plain terms, including when the YNAB token cannot write or the YNAB rate limit is reached.

#### Scenario: YNAB unreachable
- **WHEN** the user creates a category while YNAB cannot be reached
- **THEN** no category is stored, the row is unchanged, and the picker says YNAB could not be reached

#### Scenario: Rate limit
- **WHEN** YNAB answers that too many requests were made
- **THEN** no category is stored and the user is told to try again later
