CREATE SCHEMA IF NOT EXISTS analytics;

DROP VIEW IF EXISTS analytics.v_customer_ar_summary;
DROP VIEW IF EXISTS analytics.v_invoice_reconciliation;

CREATE VIEW analytics.v_invoice_reconciliation AS
WITH payment_agg AS (
    SELECT
        invoice_id,
        COUNT(*) AS payment_count,
        MAX(payment_date) AS last_payment_date,
        COALESCE(SUM(amount_original), 0)::NUMERIC(18, 2) AS paid_amount_original,
        COALESCE(SUM(amount_usd), 0)::NUMERIC(18, 2) AS paid_amount_usd
    FROM staging.payments
    GROUP BY invoice_id
)
SELECT
    i.invoice_id,
    i.customer_id,
    i.customer_name,
    i.issue_date,
    i.due_date,
    i.currency,
    i.amount_original,
    i.fx_rate_to_usd,
    i.amount_usd AS invoiced_amount_usd,
    COALESCE(p.paid_amount_original, 0)::NUMERIC(18, 2) AS paid_amount_original,
    COALESCE(p.paid_amount_usd, 0)::NUMERIC(18, 2) AS paid_amount_usd,
    GREATEST((i.amount_usd - COALESCE(p.paid_amount_usd, 0)), 0)::NUMERIC(18, 2) AS balance_due_usd,
    CASE
        WHEN COALESCE(p.payment_count, 0) = 0 THEN 0::NUMERIC(18, 2)
        ELSE (
            COALESCE(p.paid_amount_usd, 0)
            - (COALESCE(p.paid_amount_original, 0) * i.fx_rate_to_usd)
        )::NUMERIC(18, 2)
    END AS fx_reconciliation_diff_usd,
    COALESCE(p.payment_count, 0) AS payment_count,
    p.last_payment_date,
    CASE
        WHEN GREATEST((i.amount_usd - COALESCE(p.paid_amount_usd, 0)), 0) = 0 THEN 'PAID'
        WHEN CURRENT_DATE <= i.due_date THEN 'CURRENT'
        WHEN (CURRENT_DATE - i.due_date) <= 30 THEN '1_30_DAYS'
        WHEN (CURRENT_DATE - i.due_date) <= 60 THEN '31_60_DAYS'
        WHEN (CURRENT_DATE - i.due_date) <= 90 THEN '61_90_DAYS'
        ELSE '90_PLUS_DAYS'
    END AS aging_bucket
FROM staging.invoices i
LEFT JOIN payment_agg p
    ON p.invoice_id = i.invoice_id;

CREATE VIEW analytics.v_customer_ar_summary AS
SELECT
    customer_id,
    MAX(customer_name) AS customer_name,
    COUNT(*) AS invoice_count,
    SUM(invoiced_amount_usd)::NUMERIC(18, 2) AS total_invoiced_usd,
    SUM(paid_amount_usd)::NUMERIC(18, 2) AS total_paid_usd,
    SUM(balance_due_usd)::NUMERIC(18, 2) AS total_open_balance_usd,
    SUM(fx_reconciliation_diff_usd)::NUMERIC(18, 2) AS total_fx_diff_usd,
    SUM(CASE WHEN aging_bucket NOT IN ('PAID', 'CURRENT') THEN balance_due_usd ELSE 0 END)::NUMERIC(18, 2) AS overdue_balance_usd
FROM analytics.v_invoice_reconciliation
GROUP BY customer_id
ORDER BY total_open_balance_usd DESC, customer_id;
