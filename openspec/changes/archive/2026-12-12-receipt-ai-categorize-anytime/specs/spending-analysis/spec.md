# Spec Delta

## MODIFIED Requirements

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
