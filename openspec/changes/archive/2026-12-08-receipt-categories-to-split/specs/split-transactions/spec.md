# Spec Delta

## ADDED Requirements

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
