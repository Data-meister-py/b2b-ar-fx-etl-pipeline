import argparse
import logging
from pathlib import Path

from src.config import get_config
from src.extract.files_extractor import extract_records_from_file
from src.extract.fx_api_extractor import fetch_fx_rates
from src.extract.web_scraper import scrape_bcrd_usd_dop_rates
from src.load.postgres_loader import (
    get_pg_connection,
    load_raw_b2b_transactions,
    load_raw_fx_rates,
    upsert_staging_fx_rates,
    upsert_staging_invoices,
    upsert_staging_payments,
)
from src.transform.document_mapper import map_raw_records_to_staging
from src.transform.fx_normalizer import build_fx_rate_index

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("b2b_ar_fx_etl")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run B2B AR & FX ETL pipeline.")
    parser.add_argument(
        "--input",
        default="data/raw/sample_b2b_invoices.csv",
        help="Path to raw B2B invoices/payments CSV file.",
    )
    parser.add_argument(
        "--bcrd-limit",
        type=int,
        default=10,
        help="Number of historical BCRD DOP rows to scrape.",
    )
    parser.add_argument(
        "--dop-side",
        default="sell",
        choices=("buy", "sell"),
        help="BCRD rate side to normalize.",
    )
    parser.add_argument(
        "--analytics-sql",
        default="sql/analytics_views.sql",
        help="Path to SQL file that creates analytics views.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Extract and map records without writing to PostgreSQL.",
    )
    return parser.parse_args()


def apply_sql_file(conn, sql_path: Path) -> None:
    if not sql_path.exists():
        logger.warning("Analytics SQL file not found at %s; skipping.", sql_path)
        return
    sql_text = sql_path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql_text)
    conn.commit()


def main() -> None:
    args = parse_args()
    cfg = get_config()
    pg_cfg = cfg.postgres if hasattr(cfg, "postgres") else cfg

    logger.info("Fetching FX rates from Frankfurter and BCRD...")
    api_rates = fetch_fx_rates(base_currency="USD", target_currencies=("EUR", "MXN"))
    bcrd_rows = scrape_bcrd_usd_dop_rates(limit=args.bcrd_limit)
    rate_index = build_fx_rate_index(
        api_rates=api_rates,
        bcrd_rows=bcrd_rows,
        dop_side=args.dop_side,
    )

    logger.info("Extracting raw records from %s...", args.input)
    raw_recs = extract_records_from_file(args.input)
    mapped = map_raw_records_to_staging(raw_recs, rate_index)

    logger.info(
        "Mapped %d invoices, %d payments, %d skipped (fx_keys=%d).",
        len(mapped.invoices),
        len(mapped.payments),
        mapped.skipped,
        len(rate_index),
    )

    if args.dry_run:
        logger.info("Dry-run enabled; skipping PostgreSQL writes.")
        return

    with get_pg_connection(pg_cfg) as conn:
        raw_fx = load_raw_fx_rates(conn, rate_index.values())
        raw_tx = load_raw_b2b_transactions(conn, raw_recs)
        fx_aff = upsert_staging_fx_rates(conn, rate_index.values())
        inv_aff = upsert_staging_invoices(conn, mapped.invoices)
        pay_aff = upsert_staging_payments(conn, mapped.payments)
        apply_sql_file(conn, Path(args.analytics_sql))

    logger.info(
        "Pipeline finished | raw_fx=%s raw_tx=%s fx_aff=%s inv_aff=%s pay_aff=%s",
        raw_fx,
        raw_tx,
        fx_aff,
        inv_aff,
        pay_aff,
    )


if __name__ == "__main__":
    main()
