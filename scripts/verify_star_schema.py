# Reconcile analytics Star Schema tables against staging and monthly summary.

from db import get_connection


def main():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            # 1. Row count parity between staging and analytics.
            cursor.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM staging.customers),
                    (SELECT COUNT(*) FROM analytics.dim_customers),
                    (SELECT COUNT(*) FROM staging.orders),
                    (SELECT COUNT(*) FROM analytics.fct_orders),
                    (SELECT COUNT(*) FROM staging.order_items),
                    (SELECT COUNT(*) FROM analytics.fct_order_items),
                    (
                        SELECT (
                            MAX(order_purchase_timestamp)::DATE
                            - MIN(order_purchase_timestamp)::DATE + 1
                        )
                        FROM staging.orders
                    ),
                    (SELECT COUNT(*) FROM analytics.dim_date);
                """
            )
            (
                stg_customers,
                dim_customers,
                stg_orders,
                fct_orders,
                stg_items,
                fct_items,
                expected_days,
                dim_date,
            ) = cursor.fetchone()

            if dim_customers != stg_customers:
                raise RuntimeError(
                    f"dim_customers mismatch: {dim_customers} vs {stg_customers}."
                )
            if fct_orders != stg_orders:
                raise RuntimeError(
                    f"fct_orders mismatch: {fct_orders} vs {stg_orders}."
                )
            if fct_items != stg_items:
                raise RuntimeError(
                    f"fct_order_items mismatch: {fct_items} vs {stg_items}."
                )
            if dim_date != expected_days:
                raise RuntimeError(
                    f"dim_date coverage mismatch: {dim_date} vs {expected_days}."
                )

            # 2. Cross-fact financial reconciliation (fct_orders vs fct_order_items).
            cursor.execute(
                """
                SELECT
                    SUM(item_count),
                    SUM(total_item_value),
                    SUM(total_freight_value),
                    SUM(gross_order_value)
                FROM analytics.fct_orders;
                """
            )
            orders_items_sum, orders_price_sum, orders_freight_sum, orders_gross_sum = (
                cursor.fetchone()
            )

            cursor.execute(
                """
                SELECT
                    COUNT(*),
                    SUM(price),
                    SUM(freight_value),
                    SUM(total_line_value)
                FROM analytics.fct_order_items;
                """
            )
            items_count, items_price_sum, items_freight_sum, items_gross_sum = (
                cursor.fetchone()
            )

            if (
                orders_items_sum != items_count
                or orders_price_sum != items_price_sum
                or orders_freight_sum != items_freight_sum
                or orders_gross_sum != items_gross_sum
            ):
                raise RuntimeError(
                    "Financial totals mismatch between fct_orders and fct_order_items."
                )

            # 3. Mart reconciliation (fct_orders delivered vs monthly_order_summary).
            cursor.execute(
                """
                SELECT
                    COUNT(*),
                    SUM(total_item_value)
                FROM analytics.fct_orders
                WHERE order_status = 'delivered';
                """
            )
            fct_delivered_orders, fct_delivered_value = cursor.fetchone()

            cursor.execute(
                """
                SELECT
                    SUM(order_count),
                    SUM(total_item_value)
                FROM analytics.monthly_order_summary;
                """
            )
            summary_delivered_orders, summary_delivered_value = cursor.fetchone()

            if (
                fct_delivered_orders != summary_delivered_orders
                or fct_delivered_value != summary_delivered_value
            ):
                raise RuntimeError(
                    "Delivered totals mismatch between fct_orders "
                    "and monthly_order_summary."
                )

            # 4. Row-level business logic invariants.
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM analytics.fct_orders
                WHERE item_count < 0
                   OR gross_order_value <> total_item_value + total_freight_value
                   OR customer_order_seq < 1
                   OR is_repeat_order <> (customer_order_seq > 1);
                """
            )
            invalid_order_rows = cursor.fetchone()[0]

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM analytics.fct_order_items
                WHERE total_line_value <> price + freight_value;
                """
            )
            invalid_item_rows = cursor.fetchone()[0]

            if invalid_order_rows != 0 or invalid_item_rows != 0:
                raise RuntimeError(
                    f"Business invariant violations: "
                    f"fct_orders={invalid_order_rows}, "
                    f"fct_order_items={invalid_item_rows}."
                )

    print("Star schema verification passed.")
    print(f"  dim_date days:           {dim_date}")
    print(f"  dim_customers rows:      {dim_customers}")
    print(f"  fct_orders rows:         {fct_orders}")
    print(f"  fct_order_items rows:    {fct_items}")
    print(f"  All-orders item value:   {orders_price_sum}")
    print(f"  Delivered orders:        {fct_delivered_orders}")
    print(f"  Delivered item value:    {fct_delivered_value}")


if __name__ == "__main__":
    main()
