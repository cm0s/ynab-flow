# Spec Delta

## ADDED Requirements

### Requirement: Select many receipts
The user SHALL be able to select receipts in the list one by one, all receipts on the current page, or all receipts matching the current filters across pages. The number of selected receipts SHALL be shown, and changing the filters SHALL clear a "all matching" selection.

#### Scenario: Select everything waiting for AI
- **WHEN** the user filters by status *waiting for AI*, 83 receipts match and the user chooses "select all matching"
- **THEN** all 83 receipts are selected, including those on other pages

#### Scenario: Filter changes
- **WHEN** all matching receipts are selected and the user changes a filter
- **THEN** the selection is cleared

### Requirement: Read selected receipts with AI in one run
The user SHALL be able to read the selected receipts with AI in one run that continues in the background. The number of receipts, the receipt-reading model, the estimated cost priced for that model and the remaining monthly budget SHALL be shown before it starts. Skipped messages SHALL be left out and counted. Each receipt SHALL be saved and matched again as soon as it is read, and user corrections SHALL be kept as for a single re-read.

#### Scenario: Read a backlog
- **WHEN** the user starts a run for 40 receipts waiting for AI
- **THEN** each receipt is read with AI, stored, matched again, and no longer waits for AI

#### Scenario: Estimate first
- **WHEN** the user chooses to read 40 receipts with AI
- **THEN** the receipt-reading model, the estimated cost at that model's price and the remaining budget are shown, and nothing is sent until the user confirms

#### Scenario: Skipped messages in the selection
- **WHEN** the selection contains 2 messages marked as not a receipt
- **THEN** they are not read and the summary counts them as left out

### Requirement: Show the progress of a bulk AI read
While a run is active, the Receipts page SHALL show how many receipts were read, failed and remain, also after the page is reloaded. At the end it SHALL show a summary with the reason for each failed receipt and refresh the list.

#### Scenario: Reload during a run
- **WHEN** the user reloads the page while a run is reading receipt 12 of 40
- **THEN** the progress of the same run is shown again

#### Scenario: One receipt fails
- **WHEN** the AI refuses one receipt of the run
- **THEN** that receipt is unchanged, the run continues with the others, and the summary names the receipt and the reason

### Requirement: Keep bulk AI reads bounded and safe
Only one bulk AI read SHALL run at a time, and it SHALL NOT run while a mailbox fetch is running. The user SHALL be able to stop a run. When the monthly budget is reached, the run SHALL stop sending requests. A stopped, over-budget or interrupted run SHALL keep the receipts already read and leave the others unchanged.

#### Scenario: Budget reached halfway
- **WHEN** the monthly budget is reached after 25 of 40 receipts
- **THEN** no further request is sent, the 25 read receipts are kept, and the summary says the budget was reached and how many were not read

#### Scenario: Stop a run
- **WHEN** the user stops a run
- **THEN** no new request is started, requests already sent are stored when they finish, and the remaining receipts are unchanged

#### Scenario: Second run requested
- **WHEN** the user starts a run while another run or a mailbox fetch is active
- **THEN** the new run is refused with the reason

#### Scenario: Server restarts during a run
- **WHEN** the server restarts while a run is active
- **THEN** the run is reported as interrupted after it stops reporting progress, and the receipts read before the restart are kept

#### Scenario: AI is off
- **WHEN** no API key is configured
- **THEN** the bulk read action is unavailable and shows why
