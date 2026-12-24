from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable, List, Optional, Set


@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    errors: List[str]


def validate_b2b_record(
    record_type: Optional[str],
    document_id: Optional[str],
    counterparty_name: Optional[str],
    currency: Optional[str],
    amount: Optional[Decimal],
    issue_date: Optional[date],
    due_date: Optional[date],
    invoice_id: Optional[str],
    allowed_currencies: Iterable[str] = ("USD", "EUR", "MXN", "DOP"),
) -> ValidationResult:
    """Validate cleaned B2B invoice or payment fields before staging."""
    errors: List[str] = []
    allowed: Set[str] = {c.strip().upper() for c in allowed_currencies}

    rec_type = (record_type or "").strip().lower()
    if rec_type not in {"invoice", "payment"}:
        errors.append(f"Invalid record_type '{record_type}' (expected 'invoice' or 'payment').")

    if not document_id:
        errors.append("Missing document_id.")

    if not counterparty_name:
        errors.append("Missing counterparty_name.")

    curr = (currency or "").strip().upper()
    if not curr or curr not in allowed:
        errors.append(f"Unsupported or missing currency '{currency}'.")

    if amount is None or amount <= Decimal("0"):
        errors.append(f"Amount must be positive, got '{amount}'.")

    if issue_date is None:
        errors.append("Missing issue_date.")

    if rec_type == "invoice":
        if due_date is None:
            errors.append("Invoice requires due_date.")
        elif issue_date is not None and due_date < issue_date:
            errors.append(
                f"Invoice due_date ({due_date}) cannot be earlier than issue_date ({issue_date})."
            )
    elif rec_type == "payment":
        if not invoice_id:
            errors.append("Payment requires invoice_id reference.")

    return ValidationResult(is_valid=len(errors) == 0, errors=errors)