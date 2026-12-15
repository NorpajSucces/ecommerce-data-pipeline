BEGIN;

CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS analytics.dim_date (
    date_key INTEGER PRIMARY KEY,
    full_date DATE NOT NULL UNIQUE,
    year INTEGER NOT NULL,
    quarter INTEGER NOT NULL,
    month INTEGER NOT NULL,
    month_name TEXT NOT NULL,
    day_of_month INTEGER NOT NULL,
    day_of_week INTEGER NOT NULL,
    day_name TEXT NOT NULL,
    is_weekend BOOLEAN NOT NULL
);

WITH date_bounds AS (
    SELECT
        MIN(order_purchase_timestamp)::DATE AS start_date,
        MAX(order_purchase_timestamp)::DATE AS end_date
    FROM staging.orders
),
calendar AS (
    SELECT generate_series(
        date_bounds.start_date,
        date_bounds.end_date,
        INTERVAL '1 day'
    )::DATE AS full_date
    FROM date_bounds
    WHERE date_bounds.start_date IS NOT NULL
)
INSERT INTO analytics.dim_date (
    date_key,
    full_date,
    year,
    quarter,
    month,
    month_name,
    day_of_month,
    day_of_week,
    day_name,
    is_weekend
)
SELECT
    TO_CHAR(full_date, 'YYYYMMDD')::INTEGER AS date_key,
    full_date,
    EXTRACT(YEAR FROM full_date)::INTEGER AS year,
    EXTRACT(QUARTER FROM full_date)::INTEGER AS quarter,
    EXTRACT(MONTH FROM full_date)::INTEGER AS month,
    TO_CHAR(full_date, 'FMMonth') AS month_name,
    EXTRACT(DAY FROM full_date)::INTEGER AS day_of_month,
    EXTRACT(ISODOW FROM full_date)::INTEGER AS day_of_week,
    TO_CHAR(full_date, 'FMDay') AS day_name,
    EXTRACT(ISODOW FROM full_date) IN (6, 7) AS is_weekend
FROM calendar
ON CONFLICT (date_key) DO NOTHING;

CREATE TABLE IF NOT EXISTS analytics.dim_customers (
    customer_id TEXT PRIMARY KEY,
    customer_unique_id TEXT,
    customer_zip_code_prefix TEXT,
    customer_city TEXT,
    customer_state TEXT
);

INSERT INTO analytics.dim_customers (
    customer_id,
    customer_unique_id,
    customer_zip_code_prefix,
    customer_city,
    customer_state
)
SELECT
    customer_id,
    customer_unique_id,
    customer_zip_code_prefix,
    customer_city,
    customer_state
FROM staging.customers
ON CONFLICT (customer_id) DO UPDATE
SET
    customer_unique_id = EXCLUDED.customer_unique_id,
    customer_zip_code_prefix = EXCLUDED.customer_zip_code_prefix,
    customer_city = EXCLUDED.customer_city,
    customer_state = EXCLUDED.customer_state
WHERE
    analytics.dim_customers.customer_unique_id IS DISTINCT FROM EXCLUDED.customer_unique_id
    OR analytics.dim_customers.customer_zip_code_prefix IS DISTINCT FROM EXCLUDED.customer_zip_code_prefix
    OR analytics.dim_customers.customer_city IS DISTINCT FROM EXCLUDED.customer_city
    OR analytics.dim_customers.customer_state IS DISTINCT FROM EXCLUDED.customer_state;

COMMIT;