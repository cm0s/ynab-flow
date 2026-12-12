# ai-settings Specification

## Purpose

Let the household manage the Claude API key and the AI models from the app, locally and on the hosted backend, without editing environment files and without ever exposing the key.

## Requirements

### Requirement: Enter, replace and remove the API key from the app
The user SHALL be able to enter, replace and remove the Claude API key from the Settings page. A new key SHALL be checked with the AI provider before it is stored, and a rejected key SHALL NOT be stored. Removing the stored key SHALL fall back to the key from the environment configuration, if any.

#### Scenario: Save a valid key
- **WHEN** the user enters a key that the provider accepts
- **THEN** the key is stored, AI is reported as on, and the next AI request uses it without a restart

#### Scenario: Reject an invalid key
- **WHEN** the user enters a key that the provider rejects
- **THEN** nothing is stored and the provider's reason is shown

#### Scenario: Provider unreachable during the check
- **WHEN** the provider cannot be reached while a new key is checked
- **THEN** nothing is stored and the user is told to try again

#### Scenario: Remove the stored key
- **WHEN** the user removes the stored key and the environment configuration also has a key
- **THEN** AI keeps working with the environment key and the Settings page says where the key comes from

### Requirement: Never expose the API key
The stored key SHALL be encrypted at rest with a server-side secret from the environment configuration. The key SHALL never be returned by the API, written to logs, included in error messages or sent anywhere other than the AI provider. The API SHALL report only whether a key is set, its last four characters and its source (app or environment).

#### Scenario: Read the AI settings
- **WHEN** the Settings page loads the AI settings
- **THEN** the response contains whether a key is set, its last four characters and its source, and not the key

#### Scenario: No encryption secret configured
- **WHEN** the user tries to save a key and no encryption secret is configured on the server
- **THEN** the key is not stored, the reason and the setting to add are shown, and model choices can still be saved

#### Scenario: Stored key cannot be decrypted
- **WHEN** the encryption secret has changed since the key was stored
- **THEN** the stored key is ignored, the environment key is used if any, and the Settings page asks for the key to be entered again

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

### Requirement: App settings take precedence over the environment
A key or model saved in the app SHALL take precedence over the environment configuration, which SHALL remain the fallback, and the built-in default model SHALL apply when neither sets one. Saved changes SHALL apply to the next request without a restart, and the Settings page SHALL show where each value comes from.

#### Scenario: Model set in both places
- **WHEN** the environment sets one suggestions model and the app has saved another
- **THEN** the app's model is used and shown as set in the app

#### Scenario: Nothing set
- **WHEN** neither the app nor the environment sets a model
- **THEN** Claude Sonnet 5.5 is used
