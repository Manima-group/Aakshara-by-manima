# Accountant and cashier guide

- **Fees & invoices:** each invoice shows total, paid, due and due date. Fee templates are versioned, and concessions need a checker who is not the maker.
- **Cashier counter:** open a shift and collect cash, cheque or split payments. The receipt is issued once, with a unique number. Close the shift and reconcile the expected amount against what was counted.
- **Payments:** online payments are posted only from verified provider events. Duplicates never create a second receipt. The current demo uses a **sandbox** provider, so no real money moves.
- **Receipts:** reprints are marked as copies. A receipt never changes after issue; corrections create a linked reversal or reissue. A delivery failure (WhatsApp/email) never affects the payment.
- **Refunds:** capped at the refundable amount. An accountant requests, and a different person approves.
- **Reconciliation:** settlement imports are de-duplicated, and variances go to bank suspense for explanation.
- **Period close:** closing blocks posting. Reopening needs a second person and a reason.
