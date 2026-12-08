# split-transactions Specification

## Purpose

Record mixed purchases correctly by representing an import row as several category lines and writing it to YNAB as a split transaction.

## Requirements

### Requirement: Represent split lines on import rows
An import row SHALL optionally carry two or more split lines, each with an amount in integer milliunits, a category ID, and an optional payee and memo. The row's bank amount, date and account SHALL stay unchanged.

#### Scenario: Supermarket receipt with household items
- **WHEN** a CHF -84.90 row is split into Groceries CHF -62.40 and Household CHF -22.50
- **THEN** the row keeps CHF -84.90 as its amount and stores both lines with their category IDs

### Requirement: Validate splits before they can be pushed
A split SHALL be valid only when it has at least two lines, its line amounts sum exactly to the bank amount, and every category exists and is not deleted. Every line SHALL have the same sign as the bank amount. An invalid split SHALL block the push with a specific message. Transfers and repayments SHALL NOT be split.

#### Scenario: Rounding mismatch
- **WHEN** split lines total CHF -84.85 for a CHF -84.90 row
- **THEN** the row cannot be pushed and shows that 0.05 is unassigned

#### Scenario: Repayment
- **WHEN** a user tries to split a resolved card repayment
- **THEN** the split is rejected

### Requirement: Suggest, edit and clear splits in review
The system SHALL let the user accept a split suggested from a receipt or the AI, edit lines, add or remove lines, and clear the split to return to a single category. Edits SHALL persist across reloads, like other row edits.

#### Scenario: Accept receipt-based split
- **WHEN** the user accepts a split suggested from a linked receipt
- **THEN** the lines are stored on the row and survive a reload

### Requirement: Push splits as YNAB subtransactions
A valid split row SHALL be written as one YNAB transaction with subtransactions whose amounts and categories are the split lines, keeping the row's import ID and `approved=false`. Outcome correlation, duplicate handling and retries SHALL be unchanged.

#### Scenario: Split push
- **WHEN** an accepted valid split row is pushed
- **THEN** YNAB receives one transaction with the bank amount, its import ID, `approved=false` and subtransactions matching the split lines

#### Scenario: Dry run
- **WHEN** a split row is included in a dry run
- **THEN** it is validated, and nothing is sent or persisted

### Requirement: Absorb small rounding gaps in receipt split suggestions
When the items of a linked receipt (or a subset of them, for partial shipments) and the receipt total all differ from the bank amount, but the items sum or the receipt total is within 0.05 of it, the system SHALL still suggest a receipt split. The difference SHALL go into the largest line so that the lines sum exactly to the bank amount. Gaps above 0.05 SHALL NOT produce a suggestion unless an exact case applies.

#### Scenario: Swiss 5-centime rounding
- **WHEN** a CHF -63.50 row is linked to a receipt with items 15.40, 47.90 and 0.22 (total 63.52)
- **THEN** "Use receipt split" is offered with lines -15.40, -47.88 and -0.22, and the largest line's memo notes the difference to the bank amount

#### Scenario: Gap too large
- **WHEN** a CHF -63.50 row is linked to a receipt whose items and total are both 63.60
- **THEN** no receipt split is suggested

#### Scenario: Exact fit still preferred
- **WHEN** the items sum exactly to the bank amount
- **THEN** the suggestion uses the item amounts unchanged and no line mentions a difference

### Requirement: Carry receipt item categories into the suggested split
Each suggested receipt split line SHALL take the category of its receipt item when that category was chosen by the user or by the AI and still exists in the plan. Lines whose items have no such category SHALL have an empty category. Categories that come from the row itself or from a saved split SHALL NOT be used.

#### Scenario: User-chosen item categories
- **WHEN** a linked receipt has "Bread" set to Groceries and "Soap" set to Household by the user, and the items fit the bank amount
- **THEN** the suggested lines carry Groceries and Household

#### Scenario: Uncategorized item
- **WHEN** one item has no user or AI category
- **THEN** its suggested line has an empty category for the user to pick

#### Scenario: Deleted category
- **WHEN** an item's chosen category was deleted in YNAB
- **THEN** its suggested line has an empty category

### Requirement: Merge suggested lines that share a category
Suggested receipt split lines with the same category SHALL be merged into one line whose amount is their sum and whose memo joins the item descriptions. Lines with an empty category SHALL NOT be merged. The merged lines SHALL still sum exactly to the bank amount.

#### Scenario: Two grocery items and one household item
- **WHEN** items Bread (Groceries, 4.00), Milk (Groceries, 2.00) and Soap (Household, 3.00) fit a CHF -9.00 row
- **THEN** the suggestion has two lines: Groceries -6.00 with memo "Bread, Milk" and Household -3.00 with memo "Soap"

### Requirement: Suggest one row category when all receipt items share it
When every item used for a linked receipt's suggestion has the same user- or AI-chosen category, the system SHALL NOT suggest a receipt split. It SHALL offer "Use receipt category" in the split editor and in the receipt details popover. Applying it SHALL set that category as the row's edited category and clear any saved split lines. The row SHALL stay pending until the user approves it.

#### Scenario: All items in one category
- **WHEN** a CHF -63.50 row predicted as "Clothes > Kids" is linked to a receipt whose three items are all set to "Gifts > Forney family" by the user
- **THEN** no receipt split is offered, "Use receipt category" is offered, and applying it changes the row's category to "Gifts > Forney family" with the row still pending

#### Scenario: Items do not fit the bank amount
- **WHEN** all items of a linked receipt share one chosen category, but neither the items nor the total are within 0.05 of the bank amount
- **THEN** "Use receipt category" is still offered, since a single category does not depend on the amounts

#### Scenario: Row already split
- **WHEN** the user applies "Use receipt category" on a row with saved split lines
- **THEN** the split lines are cleared and the row has the single receipt category

#### Scenario: Not all items categorized
- **WHEN** some items share one category and the others have no user or AI category
- **THEN** "Use receipt category" is not offered, and the receipt split (when amounts fit) shows the categorized lines merged and the others empty
