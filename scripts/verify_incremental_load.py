# Verify Batch 1 -> Batch 2 -> Rerun Batch 2 incremental loading and audit metrics.

from pathlib import Path
from uuid import uuid4

from psycopg import sql

from db import get_connection
from incremental_loader import load_incremental
from pipeline_audit import finish_run, record_step_metrics, start_run

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BATCH_ROOT = PROJECT_ROOT / "data" / "raw" / "simulated_batches"

DATASETS = [
    (
        "customers",
        [
            "customer_id",
            "customer_unique_id",
            "customer_zip_code_prefix",
            "customer_city",
            "customer_state",
        ],
        ["customer_id"],
    ),
    (
        "orders",
        [
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
        ["order_id"],
    ),
    (
        "order_items",
        [
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "shipping_limit_date",
            "price",
            "freight_value",
        ],
        ["order_id", "order_item_id"],
    ),
]

RELATIONSHIPS = [
    ("orders", "customer_id", "customers", "customer_id"),
    ("order_items", "order_id", "orders", "order_id"),
]

# Expected (inserted, updated, unchanged, total_db_rows) per pass.
PASSES = [
    (
        "Batch 1 (initial cut)",
        "incremental_test_batch_1",
        "batch_1",
        {
            "customers": (86617, 0, 0, 86617),
            "orders": (86617, 0, 0, 86617),
            "order_items": (98309, 0, 0, 98309),
        },
    ),
    (
        "Batch 2 (incremental new + updates + unchanged)",
        "incremental_test_batch_2",
        "batch_2",
        {
            "customers": (12824, 0, 500, 99441),
            "orders": (12824, 1705, 500, 99441),
            "order_items": (14341, 0, 577, 112650),
        },
    ),
    (
        "Rerun Batch 2 (idempotency check)",
        "incremental_test_batch_2_rerun",
        "batch_2",
        {
            "customers": (0, 0, 13324, 99441),
            "orders": (0, 0, 15029, 99441),
            "order_items": (0, 0, 14918, 112650),
        },
    ),
]


def main():
    suffix = uuid4().hex
    table_names = {
        name: f"validation_inc_{name}_{suffix}" for name, _, _ in DATASETS
    }
    tables_created = False

    def test_table(name):
        return sql.Identifier("staging", table_names[name])

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                for name, _, _ in DATASETS:
                    cursor.execute(
                        sql.SQL(
                            "CREATE TABLE {} (LIKE {} INCLUDING ALL);"
                        ).format(
                            test_table(name),
                            sql.Identifier("staging", name),
                        )
                    )

                for child, child_col, parent, parent_col in RELATIONSHIPS:
                    cursor.execute(
                        sql.SQL(
                            "ALTER TABLE {} "
                            "ADD FOREIGN KEY ({}) REFERENCES {} ({});"
                        ).format(
                            test_table(child),
                            sql.Identifier(child_col),
                            test_table(parent),
                            sql.Identifier(parent_col),
                        )
                    )

        tables_created = True

        for label, pipeline_name, batch_dir, expected_by_table in PASSES:
            run_id = start_run(pipeline_name)
            current_step = "Incremental test setup"
            print(f"\n=== {label} (run_id: {run_id}) ===", flush=True)

            try:
                for name, columns, keys in DATASETS:
                    current_step = f"Upsert {name}"
                    result = load_incremental(
                        table_name=table_names[name],
                        file_path=BATCH_ROOT / batch_dir / f"{name}.csv",
                        expected_columns=columns,
                        key_columns=keys,
                    )

                    record_step_metrics(
                        run_id,
                        table_name=f"staging.{name}",
                        load_mode=result["mode"],
                        source_rows=result["source_rows"],
                        inserted_rows=result["inserted_rows"],
                        updated_rows=result["updated_rows"],
                        unchanged_rows=result["unchanged_rows"],
                    )

                    actual = (
                        result["inserted_rows"],
                        result["updated_rows"],
                        result["unchanged_rows"],
                        result["database_rows"],
                    )
                    expected = expected_by_table[name]

                    if actual != expected:
                        raise RuntimeError(
                            f"{label} / {name}: expected {expected}, "
                            f"got {actual}."
                        )

                    print(
                        f"  {name:11} | source: {result['source_rows']:6} | "
                        f"inserted: {result['inserted_rows']:5} | "
                        f"updated: {result['updated_rows']:4} | "
                        f"unchanged: {result['unchanged_rows']:5} | "
                        f"db_total: {result['database_rows']:6}",
                        flush=True,
                    )

                finish_run(run_id, status="succeeded", exit_code=0)
            except Exception:
                finish_run(
                    run_id,
                    status="failed",
                    exit_code=1,
                    failed_step=current_step,
                )
                raise

        # Verify final parity against the real staging tables row by row.
        print("\n=== Parity Check vs Original Staging Tables ===", flush=True)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                for name, columns, _ in DATASETS:
                    col_sql = sql.SQL(", ").join(
                        sql.Identifier(col) for col in columns
                    )
                    cursor.execute(
                        sql.SQL(
                            """
                            SELECT EXISTS (
                                (
                                    SELECT {cols} FROM {test_tbl}
                                    EXCEPT ALL
                                    SELECT {cols} FROM {orig_tbl}
                                )
                                UNION ALL
                                (
                                    SELECT {cols} FROM {orig_tbl}
                                    EXCEPT ALL
                                    SELECT {cols} FROM {test_tbl}
                                )
                            );
                            """
                        ).format(
                            cols=col_sql,
                            test_tbl=test_table(name),
                            orig_tbl=sql.Identifier("staging", name),
                        )
                    )
                    differs = cursor.fetchone()[0]
                    if differs:
                        raise RuntimeError(
                            f"Final parity mismatch for {name}."
                        )
                    print(
                        f"  {name:11} | exact row-by-row match: OK",
                        flush=True,
                    )

    finally:
        if tables_created:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    for name, _, _ in reversed(DATASETS):
                        cursor.execute(
                            sql.SQL("DROP TABLE {};").format(test_table(name))
                        )
            print("\nTest tables removed.", flush=True)

    print("Incremental load verification passed.")


if __name__ == "__main__":
    main()
