from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Iterable, List, Literal, Optional, Tuple

from src.extract.fx_api_extractor import FxRateRecord
from src.extract.web_scraper import BcrdRateRow

DopRateSide = Literal["buy", "sell"]

TWO_PLACES = Decimal("0.01")
EIGHT_PLACES = Decimal("0.00000001")


@dataclass(frozen=True)
class NormalizedFxRate:
    rate_date: date
    base_currency: str
    quote_currency: str
    rate: Decimal
    source_name: str
    rate_side: Optional[str] = None


@dataclass(frozen=True)
class FxConversionResult:
    document_id: str
    currency: str
    original_amount: Decimal
    fx_rate_used: Decimal
    fx_rate_date: date
    fx_source: str
    amount_usd: Decimal


@dataclass(frozen=True)
class RejectedFxRecord:
    document_id: str
    currency: str
    rate_date: date
    reason: str


def build_fx_rate_index(
    api_rates: Iterable[FxRateRecord],
    bcrd_rows: Iterable[BcrdRateRow],
    dop_side: DopRateSide = "sell",
) -> Dict[Tuple[str, date], NormalizedFxRate]:
    """
    Build a lookup index keyed by (currency_code, rate_date) normalized to
    'how many units of `currency` equal 1 USD' (e.g. USD=1, EUR=0.93362, DOP=61.4456).
    API rates take precedence for non-DOP currencies; BCRD governs USD/DOP.
    """
    index: Dict[Tuple[str, date], NormalizedFxRate] = {}

    for rec in api_rates:
        quote = rec.quote_currency.strip().upper()
        if quote == "DOP":
            continue
        index[(quote, rec.rate_date)] = NormalizedFxRate(
            rate_date=rec.rate_date,
            base_currency=rec.base_currency.strip().upper(),
            quote_currency=quote,
            rate=rec.rate,
            source_name=rec.source_name,
            rate_side="mid",
        )

    for row in bcrd_rows:
        chosen_rate = row.sell_rate if dop_side == "sell" else row.buy_rate
        index[("DOP", row.rate_date)] = NormalizedFxRate(
            rate_date=row.rate_date,
            base_currency="USD",
            quote_currency="DOP",
            rate=chosen_rate,
            source_name=row.source_name,
            rate_side=dop_side,
        )

    return index


def resolve_rate_for_date(
    rate_index: Dict[Tuple[str, date], NormalizedFxRate],
    currency: str,
    target_date: date,
    max_lookback_days: int = 7,
) -> Optional[NormalizedFxRate]:
    """Find exact FX rate for target_date, or latest prior rate within lookback window."""
    curr = currency.strip().upper()
    if curr == "USD":
        return NormalizedFxRate(
            rate_date=target_date,
            base_currency="USD",
            quote_currency="USD",
            rate=Decimal("1.00000000"),
            source_name="identity_usd",
            rate_side="mid",
        )

    exact = rate_index.get((curr, target_date))
    if exact is not None:
        return exact

    for offset in range(1, max_lookback_days + 1):
        candidate_date = target_date - timedelta(days=offset)
        fallback = rate_index.get((curr, candidate_date))
        if fallback is not None:
            return fallback

    return None


def convert_amount_to_usd(
    document_id: str,
    currency: str,
    amount: Decimal,
    rate_date: date,
    rate_index: Dict[Tuple[str, date], NormalizedFxRate],
    max_lookback_days: int = 7,
) -> Tuple[Optional[FxConversionResult], Optional[RejectedFxRecord]]:
    """
    Convert an amount in `currency` (where index stores `currency` per 1 USD)
    to USD using Decimal and ROUND_HALF_UP.
    """
    curr = currency.strip().upper()
    fx = resolve_rate_for_date(
        rate_index=rate_index,
        currency=curr,
        target_date=rate_date,
        max_lookback_days=max_lookback_days,
    )
    if fx is None:
        return None, RejectedFxRecord(
            document_id=document_id,
            currency=curr,
            rate_date=rate_date,
            reason=f"No FX rate found for {curr} on or within {max_lookback_days}d before {rate_date}",
        )

    if curr == "USD":
        amount_usd = amount.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        rate_used = Decimal("1.00000000")
    else:
        rate_used = fx.rate.quantize(EIGHT_PLACES, rounding=ROUND_HALF_UP)
        amount_usd = (amount / fx.rate).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    return (
        FxConversionResult(
            document_id=document_id,
            currency=curr,
            original_amount=amount,
            fx_rate_used=rate_used,
            fx_rate_date=fx.rate_date,
            fx_source=fx.source_name,
            amount_usd=amount_usd,
        ),
        None,
    )