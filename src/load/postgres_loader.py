from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
import logging
from typing import Iterable, Iterator, Optional, Sequence
import psycopg2
from psycopg2.extras import execute_values

from src.config import PostgresConfig
from src.extract.files_extractor import RawFileRecord
from src.transform.fx_normalizer import NormalizedFxRate

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StagedInvoiceRow:
    invoice_id: str
    customer_id: str
    customer_name: str
    issue_date: date
    due_date: date
    currency: str
    amount_original: Decimal
    fx_rate_to_usd: Decimal
    amount_usd: Decimal
    status: str = "OPEN"


@dataclass(frozen=True)
class StagedPaymentRow:
    payment_id: str
    invoice_id: str
    payment_date: date
    currency: str
    amount_original: Decimal
    fx_rate_to_usd: Decimal
    amount_usd: Decimal


def _compute_row_hash(parts: Sequence[object]) -> str:
    canonical = "|".join("" if p is None else str(p) for p in parts)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@contextmanager
def get_pg_connection(pg_config: PostgresConfig) -> Iterator[psycopg2.extensions.connection]:
    conn = psycopg2.connect(
        host=pg_config.host,
        port=pg_config.port,
        dbname=pg_config.dbname,
        user=pg_config.user,
        password=pg_config.password,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def load_raw_fx_rates(
    conn: psycopg2.extensions.connection,
    rates: Iterable[NormalizedFxRate],
) -> int:
    """Insert extracted FX rates into raw.fx_rates_raw."""
    rows = [
        (
            r.source_name,
            r.rate_date.isoformat(),
            r.base_currency,
            r.quote_currency,
            str(r.rate),
            datetime.now(timezone.utc),
        )
        for r in rates
    ]
    if not rows:
        return 0

    sql = """
        INSERT INTO raw.fx_rates_raw (
            source_name,
            rate_date,
            base_currency,
            quote_currency,
            rate_value,
            ingested_at
        )
        VALUES %s
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, rows)
        count = cur.rowcount

    logger.info("Inserted %d rows into raw.fx_rates_raw", count)
    return count


def load_raw_b2b_transactions(
    conn: psycopg2.extensions.connection,
    records: Sequence[RawFileRecord],
) -> int:
    """Insert raw CSV/JSON records into raw.b2b_transactions_raw."""
    if not records:
        return 0

    rows = [
        (
            str(rec.record_data.get("record_type") or "unknown").strip().lower(),
            rec.source_file,
            json.dumps(rec.record_data, default=str),
            rec.extracted_at,
        )
        for rec in records
    ]

    sql = """
        INSERT INTO raw.b2b_transactions_raw (
            record_type,
            source_file,
            payload,
            ingested_at
        )
        VALUES %s
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, rows)
        count = cur.rowcount

    logger.info("Inserted %d rows into raw.b2b_transactions_raw", count)
    return count


def upsert_staging_fx_rates(
    conn: psycopg2.extensions.connection,
    rates: Iterable[NormalizedFxRate],
) -> int:
    """Idempotently upsert FX rates into staging.fx_rates on (rate_date, base_currency, quote_currency)."""
    rate_list = list(rates)
    if not rate_list:
        return 0

    now = datetime.now(timezone.utc)
    rows = [
        (
            r.rate_date,
            r.base_currency,
            r.quote_currency,
            r.rate,
            r.source_name,
            _compute_row_hash([
                r.rate_date.isoformat(),
                r.base_currency,
                r.quote_currency,
                r.rate,
                r.source_name,
            ]),
            now,
        )
        for r in rate_list
    ]

    sql = """
        INSERT INTO staging.fx_rates (
            rate_date,
            base_currency,
            quote_currency,
            rate,
            source_name,
            row_hash,
            created_at
        )
        VALUES %s
        ON CONFLICT (rate_date, base_currency, quote_currency)
        DO UPDATE SET
            rate = EXCLUDED.rate,
            source_name = EXCLUDED.source_name,
            row_hash = EXCLUDED.row_hash
        WHERE staging.fx_rates.row_hash IS DISTINCT FROM EXCLUDED.row_hash
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, rows)
        count = cur.rowcount

    logger.info("Upserted %d rows into staging.fx_rates", count)
    return count


def upsert_staging_invoices(
    conn: psycopg2.extensions.connection,
    invoices: Sequence[StagedInvoiceRow],
) -> int:
    """Idempotently upsert invoices into staging.invoices."""
    if not invoices:
        return 0

    now = datetime.now(timezone.utc)
    rows = [
        (
            inv.invoice_id,
            inv.customer_id,
            inv.customer_name,
            inv.issue_date,
            inv.due_date,
            inv.currency,
            inv.amount_original,
            inv.fx_rate_to_usd,
            inv.amount_usd,
            inv.status,
            _compute_row_hash([
                inv.invoice_id,
                inv.customer_id,
                inv.customer_name,
                inv.issue_date.isoformat(),
                inv.due_date.isoformat(),
                inv.currency,
                inv.amount_original,
                inv.fx_rate_to_usd,
                inv.amount_usd,
                inv.status,
            ]),
            now,
        )
        for inv in invoices
    ]

    sql = """
        INSERT INTO staging.invoices (
            invoice_id,
            customer_id,
            customer_name,
            issue_date,
            due_date,
            currency,
            amount_original,
            fx_rate_to_usd,
            amount_usd,
            status,
            row_hash,
            updated_at
        )
        VALUES %s
        ON CONFLICT (invoice_id)
        DO UPDATE SET
            customer_id = EXCLUDED.customer_id,
            customer_name = EXCLUDED.customer_name,
            issue_date = EXCLUDED.issue_date,
            due_date = EXCLUDED.due_date,
            currency = EXCLUDED.currency,
            amount_original = EXCLUDED.amount_original,
            fx_rate_to_usd = EXCLUDED.fx_rate_to_usd,
            amount_usd = EXCLUDED.amount_usd,
            status = EXCLUDED.status,
            row_hash = EXCLUDED.row_hash,
            updated_at = EXCLUDED.updated_at
        WHERE staging.invoices.row_hash IS DISTINCT FROM EXCLUDED.row_hash
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, rows)
        count = cur.rowcount

    logger.info("Upserted %d rows into staging.invoices", count)
    return count


def upsert_staging_payments(
    conn: psycopg2.extensions.connection,
    payments: Sequence[StagedPaymentRow],
) -> int:
    """Idempotently upsert payments into staging.payments."""
    if not payments:
        return 0

    now = datetime.now(timezone.utc)
    rows = [
        (
            pay.payment_id,
            pay.invoice_id,
            pay.payment_date,
            pay.currency,
            pay.amount_original,
            pay.fx_rate_to_usd,
            pay.amount_usd,
            _compute_row_hash([
                pay.payment_id,
                pay.invoice_id,
                pay.payment_date.isoformat(),
                pay.currency,
                pay.amount_original,
                pay.fx_rate_to_usd,
                pay.amount_usd,
            ]),
            now,
        )
        for pay in payments
    ]

    sql = """
        INSERT INTO staging.payments (
            payment_id,
            invoice_id,
            payment_date,
            currency,
            amount_original,
            fx_rate_to_usd,
            amount_usd,
            row_hash,
            created_at
        )
        VALUES %s
        ON CONFLICT (payment_id)
        DO UPDATE SET
            invoice_id = EXCLUDED.invoice_id,
            payment_date = EXCLUDED.payment_date,
            currency = EXCLUDED.currency,
            amount_original = EXCLUDED.amount_original,
            fx_rate_to_usd = EXCLUDED.fx_rate_to_usd,
            amount_usd = EXCLUDED.amount_usd,
            row_hash = EXCLUDED.row_hash
        WHERE staging.payments.row_hash IS DISTINCT FROM EXCLUDED.row_hash
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, rows)
        count = cur.rowcount

    logger.info("Upserted %d rows into staging.payments", count)
    return count
