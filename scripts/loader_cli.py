# Shared CLI runner for staging table loaders supporting snapshot and upsert modes.

import argparse
from pathlib import Path
from uuid import UUID

from incremental_loader import load_incremental
from pipeline_audit import record_step_metrics
from snapshot_loader import load_snapshot


def run_loader_cli(
    *,
    description,
    display_name,
    table_name,
    default_input,
    expected_columns,
    key_columns,
    argv=None,
):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--input",
        type=Path,
        default=default_input,
        help="Path to the source CSV file.",
    )
    parser.add_argument(
        "--mode",
        choices=("snapshot", "upsert"),
        default="snapshot",
        help="Load policy: strict snapshot (default) or incremental upsert.",
    )
    parser.add_argument(
        "--run-id",
        type=UUID,
        default=None,
        help="Optional audit run_id to record per-table row metrics.",
    )
    args = parser.parse_args(argv)

    if args.mode == "snapshot":
        result = load_snapshot(
            table_name=table_name,
            file_path=args.input,
            expected_columns=expected_columns,
            key_columns=key_columns,
        )
        inserted_rows = (
            result["source_rows"] if result["status"] == "loaded" else 0
        )
        updated_rows = 0
        unchanged_rows = (
            result["source_rows"] if result["status"] == "skipped" else 0
        )

        if args.run_id is not None:
            record_step_metrics(
                args.run_id,
                table_name=f"staging.{table_name}",
                load_mode="snapshot",
                source_rows=result["source_rows"],
                inserted_rows=inserted_rows,
                updated_rows=updated_rows,
                unchanged_rows=unchanged_rows,
            )

        print(f"{display_name} load status: {result['status']}")
        print(f"CSV rows: {result['source_rows']}")
        print(f"Database rows: {result['database_rows']}")
        return result

    result = load_incremental(
        table_name=table_name,
        file_path=args.input,
        expected_columns=expected_columns,
        key_columns=key_columns,
    )

    if args.run_id is not None:
        record_step_metrics(
            args.run_id,
            table_name=f"staging.{table_name}",
            load_mode="upsert",
            source_rows=result["source_rows"],
            inserted_rows=result["inserted_rows"],
            updated_rows=result["updated_rows"],
            unchanged_rows=result["unchanged_rows"],
        )

    print(f"{display_name} load mode: upsert")
    print(f"CSV rows: {result['source_rows']}")
    print(
        f"Inserted: {result['inserted_rows']} | "
        f"Updated: {result['updated_rows']} | "
        f"Unchanged: {result['unchanged_rows']}"
    )
    print(f"Database rows: {result['database_rows']}")
    return result
