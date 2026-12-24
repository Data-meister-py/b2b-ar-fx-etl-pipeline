from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional


def clean_currency_code(raw_currency: Any) -> Optional[str]:
    """Normalize currency codes like ' dop ' -> 'DOP'."""
    if raw_currency is None:
        return None
    cleaned = str(raw_currency).strip().upper()
    return cleaned if cleaned else None


def clean_text(raw_value: Any) -> Optional[str]:
    """Collapse internal whitespace and strip outer spaces."""
    if raw_value is None:
        return None
    cleaned = " ".join(str(raw_value).strip().split())
    return cleaned if cleaned else None


def parse_iso_date(raw_date: Any) -> date:
    """Parse an ISO date string (YYYY-MM-DD) into a datetime.date."""
    if isinstance(raw_date, date):
        return raw_date
    if raw_date is None or not str(raw_date).strip():
        raise ValueError("Date value is missing or empty.")
    return date.fromisoformat(str(raw_date).strip())


def parse_decimal_amount(raw_amount: Any, field_name: str = "amount") -> Decimal:
    """Parse numeric values into Decimal safely (avoiding binary float issues)."""
    if isinstance(raw_amount, Decimal):
        val = raw_amount
    elif isinstance(raw_amount, int):
        val = Decimal(raw_amount)
    elif isinstance(raw_amount, str):
        cleaned = raw_amount.strip().replace(",", "")
        if not cleaned:
            raise ValueError(f"Empty value for '{field_name}'.")
        try:
            val = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal '{raw_amount}' for '{field_name}'.") from exc
    else:
        raise ValueError(
            f"Unsupported type '{type(raw_amount).__name__}' for '{field_name}'."
        )

    if val.is_nan() or val.is_infinite():
        raise ValueError(f"Non-finite Decimal for '{field_name}'.")
    return val