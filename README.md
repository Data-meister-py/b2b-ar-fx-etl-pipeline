# B2B AR & FX Reconciliation ETL Pipeline

End-to-end ETL pipeline in Python and PostgreSQL for ingesting multi-currency B2B invoices and payments, normalizing foreign exchange rates (Frankfurter API + BCRD Playwright scraper), and exposing accounts receivable (AR) reconciliation views.

## Architecture

- **Extract (`src/extract/`):**
  - `files_extractor.py`: Reads raw B2B invoice and payment records from CSV files.
  - `fx_api_extractor.py`: Fetches `EUR` and `MXN` rates relative to `USD` from the Frankfurter API (`/latest`).
  - `web_scraper.py`: Scrapes historical `USD/DOP` buy/sell rates from the Banco Central de la República Dominicana (BCRD) using Playwright.
- **Transform (`src/transform/`):**
  - `fx_normalizer.py`: Builds a `(quote_currency, rate_date)` FX rate index.
  - `document_mapper.py`: Maps raw records to typed staging rows using `Decimal` precision, exact/prior-date FX lookup, and a nearest-date fallback for `/latest` fixtures.
- **Load (`src/load/`):**
  - `postgres_loader.py`: Writes append-only audit logs to `raw` (`fx_rates_raw`, `b2b_transactions_raw`) and idempotent upserts to `staging` (`fx_rates`, `invoices`, `payments`).
- **Analytics (`sql/analytics_views.sql`):**
  - `analytics.v_invoice_reconciliation`: Open balance, partial-payment-safe FX reconciliation difference, and aging buckets (`PAID`, `CURRENT`, `1_30_DAYS`, `31_60_DAYS`, `61_90_DAYS`, `90_PLUS_DAYS`).
  - `analytics.v_customer_ar_summary`: Customer-level AR exposure, paid totals, open balances, FX differences, and overdue amounts.

## Project Structure

```text
b2b-ar-fx-etl-pipeline/
├── data/raw/sample_b2b_invoices.csv
├── sql/
│   ├── 01_init_schemas.sql
│   ├── 02_create_tables.sql
│   └── analytics_views.sql
├── src/
│   ├── config.py
│   ├── main.py
│   ├── extract/
│   ├── transform/
│   └── load/
├── tests/test_transformations.py
├── .env.example
└── requirements.txt
```

## Setup

1. Create and activate the virtual environment, then install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   playwright install chromium
   ```

2. Copy `.env.example` to `.env` and fill in your PostgreSQL connection variables:
   ```bash
   cp .env.example .env
   ```

3. Initialize the database schemas and tables (first time only):
   ```bash
   psql -h "$PG_HOST" -p "$PG_PORT" -U "$PG_USER" -d "$PG_DATABASE" -f sql/01_init_schemas.sql
   psql -h "$PG_HOST" -p "$PG_PORT" -U "$PG_USER" -d "$PG_DATABASE" -f sql/02_create_tables.sql
   ```

## Usage

Run a dry run (extract and map without writing to PostgreSQL):

```bash
python3 -m src.main --dry-run
```

Run the full pipeline and apply analytics views:

```bash
python3 -m src.main --input data/raw/sample_b2b_invoices.csv --bcrd-limit 10 --dop-side sell
```

## Tests

```bash
pytest
```
