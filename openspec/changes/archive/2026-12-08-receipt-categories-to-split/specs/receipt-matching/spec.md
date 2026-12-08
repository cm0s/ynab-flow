# Spec Delta

## MODIFIED Requirements

### Requirement: Receipts never change bank values
Receipt data SHALL only add evidence and suggestions. It SHALL NOT change a row's amount, date, account, transfer routing, import identity or reconciliation state.

#### Scenario: Receipt total differs from bank amount
- **WHEN** a linked receipt's total differs from the bank amount because of a discount or fee
- **THEN** the bank amount is kept, and the difference is shown and taken into account by any split suggestion

#### Scenario: Rounding gap between receipt and bank amount
- **WHEN** a linked receipt totals CHF 63.52 and the bank row is CHF -63.50
- **THEN** the bank amount is kept, and the 0.02 difference is absorbed by the split suggestion so its lines sum to CHF -63.50
