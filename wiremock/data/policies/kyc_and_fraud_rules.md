# NovaBank KYC and Fraud Rules (fictional)

## KYC-1 Required documents
Every application needs an identity document and a payslip. Both must be valid and not expired. The name on the documents must match the application.

## KYC-2 Document problems
An expired document, a name mismatch or a missing required document means the application cannot proceed until the customer fixes it.

## FR-1 Income inconsistency
If the stated monthly income is more than 25 percent higher than the income on the payslip, flag the application for fraud review.

## FR-2 Rapid applications
More than 3 applications by the same customer in 30 days must be flagged for fraud review.

## FR-3 Flagged applications
A flagged application cannot be recommended for approval. It goes to a human reviewer with the reasons attached.
