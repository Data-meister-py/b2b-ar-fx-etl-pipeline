CREATE TABLE IF NOT EXISTS raw.fx_rates_raw (
    id BIGSERIAL PRIMARY KEY,
    source_name VARCHAR(100) NOT NULL,
    rate_date VARCHAR(30) NOT NULL,
    base_currency VARCHAR(10) NOT NULL,
    quote_currency VARCHAR(10) NOT NULL,
    rate_value VARCHAR(50) NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw.b2b_transactions_raw (
    id BIGSERIAL PRIMARY KEY,
    record_type VARCHAR(20) NOT NULL,
    source_file VARCHAR(255) NOT NULL,
    payload JSONB NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS staging.fx_rates (
    fx_rate_id BIGSERIAL PRIMARY KEY,
    rate_date DATE NOT NULL,
    base_currency CHAR(3) NOT NULL,
    quote_currency CHAR(3) NOT NULL,
    rate NUMERIC(18, 8) NOT NULL CHECK (rate > 0),
    source_name VARCHAR(100) NOT NULL,
    row_hash CHAR(64) NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_fx_pair_date UNIQUE (rate_date, base_currency, quote_currency)
);

CREATE TABLE IF NOT EXISTS staging.invoices (
    invoice_id VARCHAR(50) PRIMARY KEY,
    customer_id VARCHAR(50) NOT NULL,
    customer_name VARCHAR(150) NOT NULL,
    issue_date DATE NOT NULL,
    due_date DATE NOT NULL,
    currency CHAR(3) NOT NULL,
    amount_original NUMERIC(18, 2) NOT NULL CHECK (amount_original > 0),
    fx_rate_to_usd NUMERIC(18, 8) NOT NULL CHECK (fx_rate_to_usd > 0),
    amount_usd NUMERIC(18, 2) NOT NULL CHECK (amount_usd > 0),
    status VARCHAR(20) NOT NULL DEFAULT 'OPEN',
    row_hash CHAR(64) NOT NULL UNIQUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_due_after_issue CHECK (due_date >= issue_date)
);

CREATE TABLE IF NOT EXISTS staging.payments (
    payment_id VARCHAR(50) PRIMARY KEY,
    invoice_id VARCHAR(50) NOT NULL REFERENCES staging.invoices(invoice_id),
    payment_date DATE NOT NULL,
    currency CHAR(3) NOT NULL,
    amount_original NUMERIC(18, 2) NOT NULL CHECK (amount_original > 0),
    fx_rate_to_usd NUMERIC(18, 8) NOT NULL CHECK (fx_rate_to_usd > 0),
    amount_usd NUMERIC(18, 2) NOT NULL CHECK (amount_usd > 0),
    row_hash CHAR(64) NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_invoices_customer_status
    ON staging.invoices (customer_id, status);

CREATE INDEX IF NOT EXISTS idx_payments_invoice_id
    ON staging.payments (invoice_id);
