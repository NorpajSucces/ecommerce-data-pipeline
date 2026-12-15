# Shared incremental (MERGE/upsert) loading for staging tables.

import csv
from pathlib import Path

from psycopg import sql

from db import get_connection


def load_incremental(*, table_name, file_path, expected_columns, key_columns):
    file_path = Path(file_path)

    if (
        not expected_columns
        or not key_columns
        or not set(key_columns).issubset(expected_columns)
    ):
        raise ValueError("Invalid column configuration for the loader.")

    non_key_columns = [
        column for column in expected_columns if column not in key_columns
    ]
    if not non_key_columns:
        raise ValueError("Upsert requires at least one non-key column.")

    target_table = sql.Identifier("staging", table_name)
    incoming_table = sql.Identifier("incoming_batch")

    column_names = sql.SQL(", ").join(
        sql.Identifier(column) for column in expected_columns
    )
    source_column_names = sql.SQL(", ").join(
        sql.SQL("source.{col}").format(col=sql.Identifier(column))
        for column in expected_columns
    )
    join_condition = sql.SQL(" AND ").join(
        sql.SQL("target.{col} = source.{col}").format(
            col=sql.Identifier(column)
        )
        for column in key_columns
    )
    change_condition = sql.SQL(" OR ").join(
        sql.SQL("target.{col} IS DISTINCT FROM source.{col}").format(
            col=sql.Identifier(column)
        )
        for column in non_key_columns
    )
    update_assignments = sql.SQL(", ").join(
        sql.SQL("{col} = source.{col}").format(col=sql.Identifier(column))
        for column in non_key_columns
    )

    source_row_count = 0

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '10s';")
            cursor.execute(
                sql.SQL(
                    "LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE;"
                ).format(target_table)
            )

            cursor.execute(
                sql.SQL(
                    "CREATE TEMP TABLE {} "
                    "(LIKE {} INCLUDING ALL) ON COMMIT DROP;"
                ).format(incoming_table, target_table)
            )

            with file_path.open(
                mode="r",
                encoding="utf-8-sig",
                newline="",
            ) as csv_file:
                reader = csv.DictReader(csv_file)

                if reader.fieldnames != expected_columns:
                    raise ValueError(
                        f"{table_name} CSV columns do not match "
                        "the expected header."
                    )

                copy_query = sql.SQL(
                    "COPY {} ({}) FROM STDIN"
                ).format(incoming_table, column_names)

                with cursor.copy(copy_query) as copy:
                    for row in reader:
                        source_row_count += 1

                        if None in row or any(
                            value is None for value in row.values()
                        ):
                            raise ValueError(
                                f"Malformed CSV record: {source_row_count}"
                            )

                        for key_column in key_columns:
                            if not row[key_column].strip():
                                raise ValueError(
                                    f"Missing {key_column} "
                                    f"at record {source_row_count}"
                                )

                        values = tuple(
                            None if row[column] == "" else row[column]
                            for column in expected_columns
                        )
                        copy.write_row(values)

            if source_row_count == 0:
                raise ValueError(f"{table_name} CSV has no data rows.")

            merge_query = sql.SQL(
                """
                WITH merge_results AS (
                    MERGE INTO {target} AS target
                    USING {incoming} AS source
                    ON ({join_condition})
                    WHEN MATCHED AND ({change_condition}) THEN
                        UPDATE SET {update_assignments}
                    WHEN NOT MATCHED THEN
                        INSERT ({columns})
                        VALUES ({source_columns})
                    RETURNING merge_action() AS action
                )
                SELECT
                    COUNT(*) FILTER (WHERE action = 'INSERT') AS inserted_rows,
                    COUNT(*) FILTER (WHERE action = 'UPDATE') AS updated_rows
                FROM merge_results;
                """
            ).format(
                target=target_table,
                incoming=incoming_table,
                join_condition=join_condition,
                change_condition=change_condition,
                update_assignments=update_assignments,
                columns=column_names,
                source_columns=source_column_names,
            )

            cursor.execute(merge_query)
            inserted_rows, updated_rows = cursor.fetchone()
            unchanged_rows = source_row_count - inserted_rows - updated_rows

            if unchanged_rows < 0:
                raise RuntimeError(
                    f"Inconsistent merge accounting for staging.{table_name}."
                )

            cursor.execute(
                sql.SQL("SELECT COUNT(*) FROM {};").format(target_table)
            )
            database_row_count = cursor.fetchone()[0]

    return {
        "mode": "upsert",
        "source_rows": source_row_count,
        "inserted_rows": inserted_rows,
        "updated_rows": updated_rows,
        "unchanged_rows": unchanged_rows,
        "database_rows": database_row_count,
    }
