BEGIN;

CREATE TABLE IF NOT EXISTS analytics.fct_orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL
        REFERENCES analytics.dim_customers (customer_id),
    purchase_date_key INTEGER NOT NULL
        REFERENCES analytics.dim_date (date_key),
    order_status TEXT NOT NULL,
    order_purchase_timestamp TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    order_delivered_customer_date TIMESTAMP WITHOUT TIME ZONE,
    order_estimated_delivery_date TIMESTAMP WITHOUT TIME ZONE,
    item_count INTEGER NOT NULL,
    total_item_value NUMERIC NOT NULL,
    total_freight_value NUMERIC NOT NULL,
    gross_order_value NUMERIC NOT NULL,
    delivery_days NUMERIC(10, 2),
    estimated_delivery_days NUMERIC(10, 2),
    is_late_delivery BOOLEAN,
    customer_order_seq INTEGER NOT NULL,
    is_repeat_order BOOLEAN NOT NULL
);

WITH item_totals AS (
    SELECT
        order_id,
        COUNT(*)::INTEGER AS item_count,
        SUM(price) AS total_item_value,
        SUM(COALESCE(freight_value, 0)) AS total_freight_value
    FROM staging.order_items
    GROUP BY order_id
),
order_sequences AS (
    SELECT
        orders.order_id,
        ROW_NUMBER() OVER (
            PARTITION BY customers.customer_unique_id
            ORDER BY orders.order_purchase_timestamp, orders.order_id
        )::INTEGER AS customer_order_seq
    FROM staging.orders AS orders
    INNER JOIN staging.customers AS customers
        ON orders.customer_id = customers.customer_id
)
INSERT INTO analytics.fct_orders (
    order_id,
    customer_id,
    purchase_date_key,
    order_status,
    order_purchase_timestamp,
    order_delivered_customer_date,
    order_estimated_delivery_date,
    item_count,
    total_item_value,
    total_freight_value,
    gross_order_value,
    delivery_days,
    estimated_delivery_days,
    is_late_delivery,
    customer_order_seq,
    is_repeat_order
)
SELECT
    orders.order_id,
    orders.customer_id,
    TO_CHAR(orders.order_purchase_timestamp::DATE, 'YYYYMMDD')::INTEGER
        AS purchase_date_key,
    orders.order_status,
    orders.order_purchase_timestamp,
    orders.order_delivered_customer_date,
    orders.order_estimated_delivery_date,
    COALESCE(item_totals.item_count, 0) AS item_count,
    COALESCE(item_totals.total_item_value, 0) AS total_item_value,
    COALESCE(item_totals.total_freight_value, 0) AS total_freight_value,
    COALESCE(item_totals.total_item_value, 0)
        + COALESCE(item_totals.total_freight_value, 0) AS gross_order_value,
    CASE
        WHEN orders.order_delivered_customer_date IS NOT NULL THEN
            ROUND(
                (
                    EXTRACT(
                        EPOCH FROM (
                            orders.order_delivered_customer_date
                            - orders.order_purchase_timestamp
                        )
                    ) / 86400.0
                )::NUMERIC,
                2
            )
    END AS delivery_days,
    CASE
        WHEN orders.order_estimated_delivery_date IS NOT NULL THEN
            ROUND(
                (
                    EXTRACT(
                        EPOCH FROM (
                            orders.order_estimated_delivery_date
                            - orders.order_purchase_timestamp
                        )
                    ) / 86400.0
                )::NUMERIC,
                2
            )
    END AS estimated_delivery_days,
    CASE
        WHEN orders.order_delivered_customer_date IS NOT NULL
         AND orders.order_estimated_delivery_date IS NOT NULL THEN
            orders.order_delivered_customer_date
                > orders.order_estimated_delivery_date
    END AS is_late_delivery,
    order_sequences.customer_order_seq,
    order_sequences.customer_order_seq > 1 AS is_repeat_order
FROM staging.orders AS orders
INNER JOIN order_sequences
    ON orders.order_id = order_sequences.order_id
LEFT JOIN item_totals
    ON orders.order_id = item_totals.order_id
ON CONFLICT (order_id) DO UPDATE
SET
    customer_id = EXCLUDED.customer_id,
    purchase_date_key = EXCLUDED.purchase_date_key,
    order_status = EXCLUDED.order_status,
    order_purchase_timestamp = EXCLUDED.order_purchase_timestamp,
    order_delivered_customer_date = EXCLUDED.order_delivered_customer_date,
    order_estimated_delivery_date = EXCLUDED.order_estimated_delivery_date,
    item_count = EXCLUDED.item_count,
    total_item_value = EXCLUDED.total_item_value,
    total_freight_value = EXCLUDED.total_freight_value,
    gross_order_value = EXCLUDED.gross_order_value,
    delivery_days = EXCLUDED.delivery_days,
    estimated_delivery_days = EXCLUDED.estimated_delivery_days,
    is_late_delivery = EXCLUDED.is_late_delivery,
    customer_order_seq = EXCLUDED.customer_order_seq,
    is_repeat_order = EXCLUDED.is_repeat_order
WHERE
    analytics.fct_orders.customer_id IS DISTINCT FROM EXCLUDED.customer_id
    OR analytics.fct_orders.purchase_date_key IS DISTINCT FROM EXCLUDED.purchase_date_key
    OR analytics.fct_orders.order_status IS DISTINCT FROM EXCLUDED.order_status
    OR analytics.fct_orders.order_purchase_timestamp IS DISTINCT FROM EXCLUDED.order_purchase_timestamp
    OR analytics.fct_orders.order_delivered_customer_date IS DISTINCT FROM EXCLUDED.order_delivered_customer_date
    OR analytics.fct_orders.order_estimated_delivery_date IS DISTINCT FROM EXCLUDED.order_estimated_delivery_date
    OR analytics.fct_orders.item_count IS DISTINCT FROM EXCLUDED.item_count
    OR analytics.fct_orders.total_item_value IS DISTINCT FROM EXCLUDED.total_item_value
    OR analytics.fct_orders.total_freight_value IS DISTINCT FROM EXCLUDED.total_freight_value
    OR analytics.fct_orders.gross_order_value IS DISTINCT FROM EXCLUDED.gross_order_value
    OR analytics.fct_orders.delivery_days IS DISTINCT FROM EXCLUDED.delivery_days
    OR analytics.fct_orders.estimated_delivery_days IS DISTINCT FROM EXCLUDED.estimated_delivery_days
    OR analytics.fct_orders.is_late_delivery IS DISTINCT FROM EXCLUDED.is_late_delivery
    OR analytics.fct_orders.customer_order_seq IS DISTINCT FROM EXCLUDED.customer_order_seq
    OR analytics.fct_orders.is_repeat_order IS DISTINCT FROM EXCLUDED.is_repeat_order;

CREATE INDEX IF NOT EXISTS idx_fct_orders_purchase_date_key
    ON analytics.fct_orders (purchase_date_key);

CREATE INDEX IF NOT EXISTS idx_fct_orders_customer_id
    ON analytics.fct_orders (customer_id);

CREATE INDEX IF NOT EXISTS idx_fct_orders_order_status
    ON analytics.fct_orders (order_status);

CREATE TABLE IF NOT EXISTS analytics.fct_order_items (
    order_id TEXT NOT NULL
        REFERENCES analytics.fct_orders (order_id),
    order_item_id INTEGER NOT NULL,
    customer_id TEXT NOT NULL
        REFERENCES analytics.dim_customers (customer_id),
    purchase_date_key INTEGER NOT NULL
        REFERENCES analytics.dim_date (date_key),
    order_status TEXT NOT NULL,
    product_id TEXT,
    seller_id TEXT,
    shipping_limit_date TIMESTAMP WITHOUT TIME ZONE,
    price NUMERIC NOT NULL,
    freight_value NUMERIC NOT NULL,
    total_line_value NUMERIC NOT NULL,
    PRIMARY KEY (order_id, order_item_id)
);

INSERT INTO analytics.fct_order_items (
    order_id,
    order_item_id,
    customer_id,
    purchase_date_key,
    order_status,
    product_id,
    seller_id,
    shipping_limit_date,
    price,
    freight_value,
    total_line_value
)
SELECT
    items.order_id,
    items.order_item_id,
    orders.customer_id,
    TO_CHAR(orders.order_purchase_timestamp::DATE, 'YYYYMMDD')::INTEGER
        AS purchase_date_key,
    orders.order_status,
    items.product_id,
    items.seller_id,
    items.shipping_limit_date,
    items.price,
    COALESCE(items.freight_value, 0) AS freight_value,
    items.price + COALESCE(items.freight_value, 0) AS total_line_value
FROM staging.order_items AS items
INNER JOIN staging.orders AS orders
    ON items.order_id = orders.order_id
ON CONFLICT (order_id, order_item_id) DO UPDATE
SET
    customer_id = EXCLUDED.customer_id,
    purchase_date_key = EXCLUDED.purchase_date_key,
    order_status = EXCLUDED.order_status,
    product_id = EXCLUDED.product_id,
    seller_id = EXCLUDED.seller_id,
    shipping_limit_date = EXCLUDED.shipping_limit_date,
    price = EXCLUDED.price,
    freight_value = EXCLUDED.freight_value,
    total_line_value = EXCLUDED.total_line_value
WHERE
    analytics.fct_order_items.customer_id IS DISTINCT FROM EXCLUDED.customer_id
    OR analytics.fct_order_items.purchase_date_key IS DISTINCT FROM EXCLUDED.purchase_date_key
    OR analytics.fct_order_items.order_status IS DISTINCT FROM EXCLUDED.order_status
    OR analytics.fct_order_items.product_id IS DISTINCT FROM EXCLUDED.product_id
    OR analytics.fct_order_items.seller_id IS DISTINCT FROM EXCLUDED.seller_id
    OR analytics.fct_order_items.shipping_limit_date IS DISTINCT FROM EXCLUDED.shipping_limit_date
    OR analytics.fct_order_items.price IS DISTINCT FROM EXCLUDED.price
    OR analytics.fct_order_items.freight_value IS DISTINCT FROM EXCLUDED.freight_value
    OR analytics.fct_order_items.total_line_value IS DISTINCT FROM EXCLUDED.total_line_value;

CREATE INDEX IF NOT EXISTS idx_fct_order_items_purchase_date_key
    ON analytics.fct_order_items (purchase_date_key);

CREATE INDEX IF NOT EXISTS idx_fct_order_items_customer_id
    ON analytics.fct_order_items (customer_id);

COMMIT;