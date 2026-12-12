# Spec Delta

## MODIFIED Requirements

### Requirement: Choose the AI models from the app
The user SHALL be able to choose the model used for suggestions, the model used for reading receipts and the model used for categorizing receipt items, from the known Claude models or by entering a model ID. The receipt-reading model SHALL default to the suggestions model. The item-categorization model SHALL default to Claude Sonnet 5.5 and MAY be set to "same as suggestions". When a key is available, an entered model ID SHALL be checked with the provider before it is stored.

#### Scenario: Pick a known model
- **WHEN** the user selects Claude Haiku 5.5 for reading receipts
- **THEN** the next receipt reading uses Claude Haiku 5.5 and suggestions keep their own model

#### Scenario: Unknown model ID
- **WHEN** the user enters a model ID that the provider does not know
- **THEN** the choice is not stored and the reason is shown

#### Scenario: Same as suggestions
- **WHEN** the receipt-reading model is set to "same as suggestions" and the suggestions model changes
- **THEN** receipt reading uses the new suggestions model

#### Scenario: Item categorization model not set
- **WHEN** neither the app nor the environment sets an item-categorization model and the suggestions model is Claude Haiku 5.5
- **THEN** item categorization uses Claude Sonnet 5.5 and suggestions keep Claude Haiku 5.5

#### Scenario: Pick a model for item categorization
- **WHEN** the user selects Claude Opus 5.5 for item categorization
- **THEN** the next "Categorize with AI" or "Categorize items" request uses Claude Opus 5.5, and suggestions and receipt reading keep their own models

### Requirement: Price cost estimates for the chosen model
Every AI cost estimate SHALL be priced at the rates of the model that will run the request, using the average token usage of recent requests of the same kind, whichever model made them. The model pickers SHALL show each known model's price and the estimated cost per receipt reading, per suggestion and per receipt item categorization. A model without a known price SHALL be estimated at a cautious price and marked as such.

#### Scenario: Switch to a cheaper model
- **WHEN** recent receipt readings were made with Claude Sonnet 5.5 and the user selects Claude Haiku 5.5 for reading receipts
- **THEN** the next estimate for reading receipts is priced at Claude Haiku 5.5 rates, without waiting for new requests

#### Scenario: Compare models before choosing
- **WHEN** the user opens the receipt-reading model picker
- **THEN** each known model shows its price and the estimated cost of one receipt reading

#### Scenario: Compare models for item categorization
- **WHEN** the user opens the item-categorization model picker
- **THEN** each known model shows its price and the estimated cost of categorizing one receipt's items

#### Scenario: No usage history yet
- **WHEN** no request of that kind has been recorded
- **THEN** the estimate uses a default token usage priced at the chosen model's rates

#### Scenario: Custom model ID
- **WHEN** the chosen model is an entered ID without a known price
- **THEN** the estimate uses the cautious price and says the price is not known
