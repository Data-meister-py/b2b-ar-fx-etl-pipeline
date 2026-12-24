CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS analytics;

COMMENT ON SCHEMA raw IS 'Immutable ingested payloads/records as received from sources';
COMMENT ON SCHEMA staging IS 'Cleaned, typed, deduplicated, and FX-enriched financial records';
COMMENT ON SCHEMA analytics IS 'Business-ready views and tables for B2B AR reconciliation';
