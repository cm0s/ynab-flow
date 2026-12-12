# Spec Delta

## ADDED Requirements

### Requirement: Suggest the receipt items as the transaction memo
When a linked primary receipt does not lead to a receipt split (one item, or all items sharing one category), its popover on the transaction SHALL offer "Add item to memo". Applying it SHALL append the item descriptions, joined by ", ", to the row's current memo as the user's memo edit, cut to the YNAB memo limit. It SHALL NOT change the category, splits or status, and SHALL be hidden when the memo already contains that text.

#### Scenario: One-item receipt
- **WHEN** the pending "WWW.OCHSNER-SPORT.CH, DIETIKON" row is linked to a receipt whose only item is "Running shoes", and the user clicks "Add item to memo"
- **THEN** the row's memo becomes "WWW.OCHSNER-SPORT.CH, DIETIKON · Running shoes", its category is unchanged and it stays pending

#### Scenario: Several items sharing one category
- **WHEN** a linked receipt has items "Bread" and "Milk", both with the AI category Groceries
- **THEN** the popover offers "Use receipt category (Groceries)" and "Add items to memo", which appends "Bread, Milk"

#### Scenario: Several items with different categories
- **WHEN** a linked receipt's items fit the bank amount and have different categories
- **THEN** "Use receipt split" is offered and "Add item to memo" is not

#### Scenario: Memo edited by the user
- **WHEN** the user already edited the memo to "Gift for Léa"
- **THEN** applying the proposal makes it "Gift for Léa · Running shoes"

#### Scenario: Already applied
- **WHEN** the row's memo already contains the item text
- **THEN** "Add item to memo" is not offered

#### Scenario: Long item text
- **WHEN** the memo and item descriptions together exceed the YNAB memo limit
- **THEN** the memo is cut to the limit

#### Scenario: Proposed receipt
- **WHEN** a receipt is only proposed for the row, not linked
- **THEN** "Add item to memo" is not offered for it

### Requirement: Keep the receipt popover fully visible
A row's receipt popover SHALL be shown entirely inside the window. It SHALL open below its badge when there is room and above it otherwise, limit its height to the visible space and scroll its own content beyond that, and stay attached to its badge when the table or window scrolls or the window is resized.

#### Scenario: Last visible row
- **WHEN** the user opens the receipt popover of a row at the bottom of the visible table
- **THEN** the popover opens above the badge and none of it is cut off by the window

#### Scenario: Small window
- **WHEN** the popover's content is taller than the space above and below the badge
- **THEN** it takes the larger side, fits that space and its content scrolls

#### Scenario: Table scrolled while open
- **WHEN** the user scrolls the review table with the popover open
- **THEN** the popover moves with its badge, or closes when the badge leaves the view
