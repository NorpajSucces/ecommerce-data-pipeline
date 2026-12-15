# Build or refresh the analytics Star Schema (dimensions and fact tables).

from pathlib import Path

from db import get_connection

PROJECT_ROOT = Path(__file__).resolve().parent.parent

SQL_FILES = [
    PROJECT_ROOT / "sql" / "005_create_dimensions.sql",
    PROJECT_ROOT / "sql" / "006_create_facts.sql",
]


def main():
    with get_connection() as connection:
        # Each SQL file manages its own explicit BEGIN/COMMIT transaction.
        connection.autocommit = True

        with connection.cursor() as cursor:
            for sql_path in SQL_FILES:
                sql_text = sql_path.read_text(encoding="utf-8")
                cursor.execute(sql_text)
                print(f"Applied: {sql_path.name}", flush=True)

            cursor.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM analytics.dim_date),
                    (SELECT COUNT(*) FROM analytics.dim_customers),
                    (SELECT COUNT(*) FROM analytics.fct_orders),
                    (SELECT COUNT(*) FROM analytics.fct_order_items);
                """
            )
            dim_date, dim_customers, fct_orders, fct_order_items = (
                cursor.fetchone()
            )

    print("Star schema build completed.")
    print(f"  analytics.dim_date:        {dim_date}")
    print(f"  analytics.dim_customers:   {dim_customers}")
    print(f"  analytics.fct_orders:      {fct_orders}")
    print(f"  analytics.fct_order_items: {fct_order_items}")


if __name__ == "__main__":
    main()
