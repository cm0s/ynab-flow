# spending-analysis Specification

## Purpose

Show where household money goes at item level by assigning a budget category to each receipt item and reporting spending by item, merchant and category over time.

## Requirements

### Requirement: Assign a category to each receipt item
Each item of a counted receipt SHALL have a category taken from the first available source: the user's choice, the linked row's split line for that item, the linked row's single category when it is trusted, an AI suggestion, otherwise *Uncategorized*. A row's category is trusted when the user set or edited it, the row is accepted, or the row is already in YNAB; an unreviewed prediction SHALL NOT be used. Each item SHALL show its category source, and categories SHALL be identified by stable ID.

#### Scenario: Item covered by a split line
- **WHEN** a receipt is linked to a row split into Groceries for "Bio Milch" and Household for "Javel"
- **THEN** "Bio Milch" is counted under Groceries and "Javel" under Household, with source *split*

#### Scenario: Row with one category
- **WHEN** a receipt with three items is linked to an unsplit row categorized as Sport that the user accepted
- **THEN** all three items are counted under Sport with source *row*

#### Scenario: Unreviewed prediction on the row
- **WHEN** a receipt is linked to a pending row whose category "Grocery + household goods" is an ML prediction the user has not edited or accepted
- **THEN** the receipt's items are *Uncategorized* in the receipt details and in spending reports

#### Scenario: Row accepted later
- **WHEN** the user accepts that pending row without changing its category
- **THEN** the items take the row's category with source *row*, unless they already have a user category

#### Scenario: Row already in YNAB
- **WHEN** a receipt is linked to a row that was pushed to YNAB with category Sport
- **THEN** its items are counted under Sport with source *row*

#### Scenario: Deleted category
- **WHEN** an item's category has been deleted in YNAB
- **THEN** the item is shown as *Uncategorized* with a note naming the deleted category

### Requirement: Categorize items with AI only on request
AI item categorization SHALL run only when the user asks for it on a set of receipts, after the estimated cost is shown. It SHALL only fill items that have no user, split or trusted row category, except when the user asks for it from a transaction, where only user item categories are protected. Suggested category IDs SHALL be validated against the plan's live categories, and the request SHALL count against the monthly AI budget.

#### Scenario: Categorize unlinked receipts
- **WHEN** the user asks to categorize items of 10 unlinked receipts and confirms the estimate
- **THEN** their items receive AI categories with source *ai*, and items already categorized by the user, a split or a trusted row are unchanged

#### Scenario: Receipt linked to an unreviewed row
- **WHEN** the user asks to categorize the items of a receipt linked to a pending row with an unreviewed predicted category
- **THEN** the items are sent to the AI and receive AI categories

#### Scenario: Unknown category from the AI
- **WHEN** the AI names a category that is not in the plan for an item
- **THEN** that item stays *Uncategorized* and the reason is recorded

### Requirement: Categorize one receipt's items from its details
The receipt details SHALL offer "Categorize with AI" when AI is on and the receipt has items that are uncategorized or have an AI category. It SHALL first show the estimated cost and the remaining monthly budget, and run only after the user confirms. It SHALL send those items, assign the returned categories with source *ai*, and replace earlier AI categories. User choices, split lines and trusted row categories SHALL stay unchanged. The details SHALL refresh with the new categories.

#### Scenario: Categorize a one-item receipt
- **WHEN** the user opens a Metro Boutique receipt whose only item "Abelli 2.0 veste bomber ouatée" is uncategorized, clicks "Categorize with AI" and confirms the estimate
- **THEN** the item gets the AI's category with source *ai*, and the linked transaction offers "Use receipt category" with that category

#### Scenario: Re-categorize AI items
- **WHEN** a receipt has one item with an AI category and one with a user category, and the user runs "Categorize with AI" again
- **THEN** only the AI-categorized item is sent and may change, and the user's item stays as it is

#### Scenario: Nothing to categorize
- **WHEN** every item of the receipt has a user, split or trusted row category
- **THEN** "Categorize with AI" is not offered and no request is made

#### Scenario: Budget reached or AI off
- **WHEN** the monthly AI budget is reached or AI is off
- **THEN** no request is made, the items are unchanged and the reason is shown

### Requirement: Categorize a linked receipt's items from the transaction
A transaction's receipt popover SHALL offer "Categorize with AI" for its linked primary receipt when AI is on and an item has no user item category, even if the row is categorized or split. After the estimate, it SHALL send every such item, including row- or split-sourced ones, and store the answers with source *ai*. The transaction SHALL then refresh its receipt suggestions; its category, memo, status and split lines SHALL NOT change.

#### Scenario: Categorize from the transaction
- **WHEN** the user opens the receipt popover of the pending "SP METRO BOUTIQUE" transaction, clicks "Categorize with AI" and confirms the estimate
- **THEN** the jacket gets the AI's category, the popover offers "Use receipt category" with it, and the transaction keeps its category and stays pending until the user applies it

#### Scenario: Row category already set by the user
- **WHEN** the user has set the "WWW.OCHSNER-SPORT.CH, DIETIKON" transaction to "Sport > Sport equipment" and opens its receipt popover
- **THEN** "Categorize with AI" is offered, and after the run the item has an AI category with source *ai* while the transaction keeps "Sport > Sport equipment"

#### Scenario: Different category from the AI
- **WHEN** the AI assigns "Clothes" to the only item of a receipt linked to a row the user set to "Sport > Sport equipment"
- **THEN** the popover offers "Use receipt category (Clothes)", and until the user applies it the item is still counted under "Sport > Sport equipment" with source *row* in spending reports

#### Scenario: Split row
- **WHEN** the row is split into lines for each receipt item and the user runs "Categorize with AI" from its popover
- **THEN** the items are sent and receive AI categories, the saved split lines are unchanged, and "Use receipt split" reflects the AI categories

#### Scenario: User item categories
- **WHEN** one item of the linked receipt has a category the user set on the Receipts page and the other has a row category
- **THEN** only the other item is sent, and the user's item keeps its category

#### Scenario: Nothing left to categorize
- **WHEN** every item of the linked receipt has a user item category, or AI is off
- **THEN** the popover does not offer "Categorize with AI"

#### Scenario: Proposed receipt
- **WHEN** a receipt is only proposed for the transaction, not linked
- **THEN** the popover does not offer "Categorize with AI" for it

### Requirement: Let the user set item categories
The user SHALL be able to set or change any item's category. A user choice SHALL take precedence over all other sources and SHALL NOT be changed by later AI requests, matching or row edits.

#### Scenario: Override an AI category
- **WHEN** the user changes an item from the AI's Groceries to Household
- **THEN** the item is counted under Household with source *user*, also after a later *Categorize items*

### Requirement: Count each purchase once in the plan currency
Spending SHALL count purchase receipts and subtract refunds. Shipping and payment notices, receipts marked *not a receipt* and receipts excluded by the user SHALL NOT be counted. Linked receipts SHALL be counted in the plan currency, with item amounts scaled so they sum to the linked bank amount. Unlinked receipts in another currency SHALL be reported separately in their own currency and not converted.

#### Scenario: Foreign receipt linked to a card row
- **WHEN** an Amazon.de receipt of EUR 26.97 is linked to a card row of CHF -25.24
- **THEN** its items are counted in CHF and sum to CHF 25.24

#### Scenario: Notices are not purchases
- **WHEN** an order has a purchase receipt, a payment notice and a shipping notice
- **THEN** only the purchase receipt is counted

#### Scenario: Unlinked foreign receipt
- **WHEN** an unlinked receipt is in USD and the plan currency is CHF
- **THEN** it appears in a separate list of amounts not included in the CHF totals

### Requirement: Report spending by item, merchant and category over time
The system SHALL report counted spending for a chosen date range grouped by category, by merchant or by item description, with totals per month. Each figure SHALL lead to the receipts and items behind it. The report SHALL state how much of the period's spending is uncategorized and how many receipts are uncounted.

#### Scenario: Category over months
- **WHEN** the user views spending by category from August to October
- **THEN** each category shows a total per month, and selecting one lists its items and receipts

#### Scenario: Search an item
- **WHEN** the user groups by item and searches "Javel"
- **THEN** matching items from all merchants are listed with their dates, amounts and categories

### Requirement: Keep spending analysis local
Spending analysis SHALL be computed from the local database and SHALL NOT send receipt data to any external service except the on-request AI item categorization.

#### Scenario: Viewing reports
- **WHEN** the user opens or changes a spending report
- **THEN** no AI request or other external call is made
