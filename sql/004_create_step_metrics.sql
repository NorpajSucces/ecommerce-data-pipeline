BEGIN;

CREATE TABLE IF NOT EXISTS audit.pipeline_step_metrics (
    run_id UUID NOT NULL
        REFERENCES audit.pipeline_runs (run_id),
    table_name TEXT NOT NULL,
    load_mode TEXT NOT NULL,
    source_rows INTEGER NOT NULL,
    inserted_rows INTEGER NOT NULL,
    updated_rows INTEGER NOT NULL,
    unchanged_rows INTEGER NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),

    PRIMARY KEY (run_id, table_name),

    CONSTRAINT pipeline_step_metrics_table_name_check
        CHECK (length(btrim(table_name)) > 0),

    CONSTRAINT pipeline_step_metrics_load_mode_check
        CHECK (load_mode IN ('snapshot', 'upsert')),

    CONSTRAINT pipeline_step_metrics_non_negative_check
        CHECK (
            source_rows >= 0
            AND inserted_rows >= 0
            AND updated_rows >= 0
            AND unchanged_rows >= 0
        ),

    CONSTRAINT pipeline_step_metrics_row_accounting_check
        CHECK (
            inserted_rows + updated_rows + unchanged_rows = source_rows
        )
);

COMMIT;