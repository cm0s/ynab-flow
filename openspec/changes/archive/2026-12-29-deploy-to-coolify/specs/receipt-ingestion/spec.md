# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Read mailboxes read-only through the local Bridge`
- TO: `### Requirement: Read mailboxes read-only through Proton Mail Bridge`

## MODIFIED Requirements

### Requirement: Read mailboxes read-only through Proton Mail Bridge
The system SHALL connect to one or more configured mailboxes through a Proton Mail Bridge IMAP endpoint and SHALL never delete, move, flag or mark messages as read. The Bridge may run on the same machine, or elsewhere on a private network if its certificate matches a configured copy. Credentials SHALL come only from the server's configuration and SHALL never be logged, returned by the API or sent to an AI provider.

#### Scenario: Fetch without side effects
- **WHEN** receipts are fetched from a mailbox
- **THEN** every message keeps its read state and location, and no IMAP write command is issued

#### Scenario: Bridge not configured or not running
- **WHEN** no mailbox is configured, or the Bridge endpoint cannot be reached
- **THEN** the mailbox status reports the problem in plain terms and the rest of the app keeps working

#### Scenario: Bridge on another machine
- **WHEN** the Bridge endpoint is not on the same machine and its certificate matches the configured copy
- **THEN** receipts are fetched over the encrypted connection as from a local Bridge

#### Scenario: Remote Bridge without a matching certificate
- **WHEN** the Bridge endpoint is not on the same machine and no certificate copy is configured, or the certificate it presents differs from the copy
- **THEN** no credentials are sent, and the mailbox status says the Bridge certificate could not be verified
