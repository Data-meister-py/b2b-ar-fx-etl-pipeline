from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import logging
from typing import Iterable, List
import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FxRateRecord:
    source_name: str
    rate_date: date
    base_currency: str
    quote_currency: str
    rate: Decimal
    fetched_at: datetime


def fetch_fx_rates(
    base_currency: str = "USD",
    target_currencies: Iterable[str] = ("EUR", "DOP", "MXN"),
    api_url: str = "https://api.frankfurter.app/latest",
    timeout: int = 15,
) -> List[FxRateRecord]:
    """
    Fetch exchange rates relative to `base_currency` from a REST API.

    If the API does not return one or more requested target currencies,
    available rates are still returned and missing ones are logged as warnings
    so secondary sources (such as the web scraper) can supply them.
    """
    base = base_currency.strip().upper()
    targets = sorted(
        {c.strip().upper() for c in target_currencies if c and c.strip()}
    )
    query_targets = [c for c in targets if c != base]

    params = {"from": base}
    if query_targets:
        params["to"] = ",".join(query_targets)

    logger.info("Fetching FX rates from %s for base=%s", api_url, base)

    try:
        response = requests.get(api_url, params=params, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise RuntimeError(f"FX API request failed for {api_url}: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError(f"FX API returned invalid JSON: {exc}") from exc

    if not isinstance(payload, dict) or "rates" not in payload or "date" not in payload:
        raise RuntimeError(f"Unexpected FX API payload structure: {payload}")

    try:
        rate_date = date.fromisoformat(str(payload["date"]))
    except ValueError as exc:
        raise RuntimeError(
            f"Invalid rate date in FX API response: {payload.get('date')}"
        ) from exc

    rates_data = payload["rates"]
    if not isinstance(rates_data, dict):
        raise RuntimeError("FX API 'rates' field must be a JSON object/dict.")

    fetched_at = datetime.now(timezone.utc)
    records: List[FxRateRecord] = [
        FxRateRecord(
            source_name="frankfurter_api",
            rate_date=rate_date,
            base_currency=base,
            quote_currency=base,
            rate=Decimal("1.00000000"),
            fetched_at=fetched_at,
        )
    ]

    returned_quotes = set()
    for quote_curr, raw_rate in rates_data.items():
        quote = str(quote_curr).strip().upper()
        try:
            rate_decimal = Decimal(str(raw_rate))
        except InvalidOperation as exc:
            raise RuntimeError(
                f"Invalid numeric rate '{raw_rate}' for {base}->{quote}"
            ) from exc

        if rate_decimal <= 0:
            raise RuntimeError(
                f"Non-positive rate '{rate_decimal}' received for {base}->{quote}"
            )

        returned_quotes.add(quote)
        records.append(
            FxRateRecord(
                source_name="frankfurter_api",
                rate_date=rate_date,
                base_currency=base,
                quote_currency=quote,
                rate=rate_decimal,
                fetched_at=fetched_at,
            )
        )

    missing_targets = [c for c in query_targets if c not in returned_quotes]
    if missing_targets:
        logger.warning(
            "FX API did not return target currencies %s; fallback/scraper may supply them.",
            missing_targets,
        )

    logger.info("Fetched %d FX rate records for date %s", len(records), rate_date)
    return records