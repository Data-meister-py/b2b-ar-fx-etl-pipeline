from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Dict, Iterable, List, Tuple

from src.extract.files_extractor import RawFileRecord
from src.load.postgres_loader import StagedInvoiceRow, StagedPaymentRow
from src.transform.fx_normalizer import NormalizedFxRate

MONEY_QUANT = Decimal("0.01")
FX_QUANT = Decimal("0.000001")


def slugify_customer_id(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", name.strip().upper()).strip("_")
    return cleaned or "UNKNOWN_CUSTOMER"


def _parse_iso_date(value: object) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def _fx_rate_to_usd_from_record(cur: str, fx: NormalizedFxRate) -> Decimal:
    rate_dec = Decimal(str(fx.rate))
    if rate_dec == 0:
        raise ValueError(f"Zero FX rate for {fx.base_currency}/{fx.quote_currency}")

    base = fx.base_currency.strip().upper()
    quote = fx.quote_currency.strip().upper()

    if base == cur and quote == "USD":
        return rate_dec.quantize(FX_QUANT, rounding=ROUND_HALF_UP)
    if base == "USD" and quote == cur:
        return (Decimal("1") / rate_dec).quantize(FX_QUANT, rounding=ROUND_HALF_UP)

    raise KeyError(f"Incompatible FX pair {base}/{quote} for currency {cur}")


def _resolve_fx_to_usd(
    currency: str,
    tx_date: date,
    rate_index: Dict[Tuple[str, date], NormalizedFxRate],
) -> Decimal:
    cur = currency.strip().upper()
    if cur == "USD":
        return Decimal("1.000000")

    # 1) Coincidencia exacta en (currency, tx_date)
    exact = rate_index.get((cur, tx_date))
    if exact is not None:
        return _fx_rate_to_usd_from_record(cur, exact)

    # 2) Fallback: tasa más reciente anterior o igual a tx_date
    candidates = [
        (d, fx)
        for (k_cur, d), fx in rate_index.items()
        if str(k_cur).strip().upper() == cur and d <= tx_date
    ]
    if candidates:
        _, latest_fx = max(candidates, key=lambda item: item[0])
        return _fx_rate_to_usd_from_record(cur, latest_fx)

    # 3) Fallback para /latest o fixtures: tasa más cercana en fecha disponible
    nearest = [
        (abs((d - tx_date).days), d, fx)
        for (k_cur, d), fx in rate_index.items()
        if str(k_cur).strip().upper() == cur
    ]
    if nearest:
        _, _, nearest_fx = min(nearest, key=lambda item: (item[0], item[1]))
        return _fx_rate_to_usd_from_record(cur, nearest_fx)

    raise KeyError(f"No FX rate found for {cur}/USD on or before {tx_date}")


@dataclass
class MappedDocuments:
    invoices: List[StagedInvoiceRow]
    payments: List[StagedPaymentRow]
    skipped: int


def map_raw_records_to_staging(
    records: Iterable[RawFileRecord],
    rate_index: Dict[Tuple[str, date], NormalizedFxRate],
) -> MappedDocuments:
    invoices: List[StagedInvoiceRow] = []
    payments: List[StagedPaymentRow] = []
    skipped = 0

    for rec in records:
        data = rec.record_data
        rec_type = str(data.get("record_type") or "").strip().lower()
        currency = str(data.get("currency") or "").strip().upper()
        amount_orig = Decimal(str(data["amount"])).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)

        if rec_type == "invoice":
            invoice_id = str(data["document_id"]).strip()
            customer_name = str(data.get("counterparty_name") or "Unknown").strip()
            customer_id = str(data.get("customer_id") or "").strip() or slugify_customer_id(customer_name)
            issue_date = _parse_iso_date(data["issue_date"])
            due_date = _parse_iso_date(data.get("due_date") or issue_date)

            fx_to_usd = _resolve_fx_to_usd(currency, issue_date, rate_index)
            amount_usd = (amount_orig * fx_to_usd).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)

            invoices.append(
                StagedInvoiceRow(
                    invoice_id=invoice_id,
                    customer_id=customer_id,
                    customer_name=customer_name,
                    issue_date=issue_date,
                    due_date=due_date,
                    currency=currency,
                    amount_original=amount_orig,
                    fx_rate_to_usd=fx_to_usd,
                    amount_usd=amount_usd,
                    status=str(data.get("status") or "OPEN").strip().upper(),
                )
            )
        elif rec_type == "payment":
            payment_id = str(data["document_id"]).strip()
            invoice_id = str(data.get("invoice_id") or "").strip()
            payment_date = _parse_iso_date(data.get("payment_date") or data["issue_date"])

            fx_to_usd = _resolve_fx_to_usd(currency, payment_date, rate_index)
            amount_usd = (amount_orig * fx_to_usd).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)

            payments.append(
                StagedPaymentRow(
                    payment_id=payment_id,
                    invoice_id=invoice_id,
                    payment_date=payment_date,
                    currency=currency,
                    amount_original=amount_orig,
                    fx_rate_to_usd=fx_to_usd,
                    amount_usd=amount_usd,
                )
            )
        else:
            skipped += 1

    return MappedDocuments(invoices=invoices, payments=payments, skipped=skipped)
