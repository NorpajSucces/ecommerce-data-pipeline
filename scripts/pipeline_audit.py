# Record pipeline execution history and per-table load metrics in PostgreSQL.

from uuid import uuid4

from db import get_connection


def start_run(pipeline_name):
    run_id = uuid4()

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO audit.pipeline_runs (
                    run_id,
                    pipeline_name,
                    status
                )
                VALUES (%s, %s, 'running');
                """,
                (run_id, pipeline_name),
            )

    return run_id


def finish_run(run_id, *, status, exit_code, failed_step=None):
    if status not in ("succeeded", "failed"):
        raise ValueError("Invalid final pipeline status.")

    if status == "succeeded":
        if exit_code != 0 or failed_step is not None:
            raise ValueError("Inconsistent successful run result.")
    elif exit_code == 0 or not failed_step or not failed_step.strip():
        raise ValueError("A failed run requires a step and nonzero exit code.")

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE audit.pipeline_runs
                SET
                    finished_at = clock_timestamp(),
                    status = %s,
                    failed_step = %s,
                    exit_code = %s
                WHERE run_id = %s
                  AND status = 'running';
                """,
                (status, failed_step, exit_code, run_id),
            )

            if cursor.rowcount != 1:
                raise RuntimeError(
                    "Expected one running audit record to update."
                )


def record_step_metrics(
    run_id,
    *,
    table_name,
    load_mode,
    source_rows,
    inserted_rows,
    updated_rows,
    unchanged_rows,
):
    if not table_name or not table_name.strip():
        raise ValueError("Table name is required.")

    if load_mode not in ("snapshot", "upsert"):
        raise ValueError("Invalid load mode.")

    counts = (source_rows, inserted_rows, updated_rows, unchanged_rows)
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in counts
    ):
        raise ValueError("Row counts must be non-negative integers.")

    if inserted_rows + updated_rows + unchanged_rows != source_rows:
        raise ValueError(
            "Inserted, updated, and unchanged rows must equal source rows."
        )

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO audit.pipeline_step_metrics (
                    run_id,
                    table_name,
                    load_mode,
                    source_rows,
                    inserted_rows,
                    updated_rows,
                    unchanged_rows
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s);
                """,
                (
                    run_id,
                    table_name.strip(),
                    load_mode,
                    source_rows,
                    inserted_rows,
                    updated_rows,
                    unchanged_rows,
                ),
            )
