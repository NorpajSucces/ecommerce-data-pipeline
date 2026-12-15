# E-Commerce Data Pipeline

[![CI](https://github.com/NorpajSucces/ecommerce-data-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/NorpajSucces/ecommerce-data-pipeline/actions/workflows/ci.yml)

A local end-to-end batch data pipeline that loads Olist e-commerce CSV files into
PostgreSQL 17, tracks execution and row-level audit metrics, builds a Kimball
analytics Star Schema, and reconciles outputs independently against source data.

## Problem

Order, customer, and item records are distributed across separate CSV files.
Analysts need reliable, repeatable ingestion (supporting both strict snapshots
and incremental upserts), operational run visibility, and a clean analytical
Star Schema with verified financial and delivery SLA metrics.

## Architecture

```mermaid
flowchart TD
    subgraph Raw["Raw Layer (Local CSV)"]
        CSV["Olist CSVs / Simulated Batches"]
    end

    subgraph Runner["Orchestration (scripts/run_pipeline.py — 7 steps)"]
        LOAD["Shared CLI Loaders (--mode snapshot | upsert)"]
        BUILD["Star Schema Builder (build_star_schema.py)"]
        VERIFY["Reconciliation (verify_monthly_summary & verify_star_schema)"]
    end

    subgraph Staging["PostgreSQL: staging.*"]
        STG_C["staging.customers (99,441)"]
        STG_O["staging.orders (99,441)"]
        STG_I["staging.order_items (112,650)"]
    end

    subgraph Analytics["PostgreSQL: analytics.* (Star Schema + View)"]
        DIM_D["analytics.dim_date (774)"]
        DIM_C["analytics.dim_customers (99,441)"]
        FCT_O["analytics.fct_orders (99,441)"]
        FCT_I["analytics.fct_order_items (112,650)"]
        VIEW_M["analytics.monthly_order_summary (view)"]
    end

    subgraph Audit["PostgreSQL: audit.*"]
        AUD_R["audit.pipeline_runs"]
        AUD_M["audit.pipeline_step_metrics"]
    end

    CSV --> LOAD
    LOAD --> STG_C
    LOAD --> STG_O
    LOAD --> STG_I
    LOAD --> AUD_M
    Runner --> AUD_R

    STG_C --> BUILD
    STG_O --> BUILD
    STG_I --> BUILD
    BUILD --> DIM_D
    BUILD --> DIM_C
    BUILD --> FCT_O
    BUILD --> FCT_I
    STG_O --> VIEW_M
    STG_I --> VIEW_M

    FCT_O --> VERIFY
    FCT_I --> VERIFY
    VIEW_M --> VERIFY
    CSV --> VERIFY
```

## Design Decisions & Trade-offs

| Decision | Why this approach | Trade-off |
|---|---|---|
| **Stage into `TEMP TABLE` via `COPY` before target sync** | High-throughput bulk ingestion with header, type, and PK validation inside a transaction before touching target rows. | Uses temporary disk/memory and holds a `SHARE ROW EXCLUSIVE` table lock during load. |
| **Dual load contracts (`--mode snapshot` vs `--mode upsert`)** | `snapshot` rejects unexpected diffs using two-way `EXCEPT ALL` (full typed rows, not just counts); `upsert` uses PostgreSQL 17 `MERGE ... RETURNING merge_action()` with NULL-safe `IS DISTINCT FROM`. | Maintains two loader modules instead of one, but keeps each policy explicit and testable. |
| **Separate audit transactions + DB `CHECK` constraints** | `audit.pipeline_runs` and `audit.pipeline_step_metrics` commit independently so a loader rollback never erases failure history; DB constraints enforce state and row-accounting invariants (`inserted + updated + unchanged = source_rows`). | An abrupt kill (`SIGKILL`) can leave a run marked `running` without automated cleanup. |
| **Physical Star Schema tables refreshed with `ON CONFLICT`** | Provides indexed, query-ready dimensions and facts (`dim_date`, `dim_customers`, `fct_orders`, `fct_order_items`) that refresh idempotently without `DROP TABLE CASCADE` breaking foreign keys. | Adds a build step after staging loads compared to using views alone. |
| **Pre-aggregated `fct_orders` with `LEFT JOIN` + `COALESCE`** | Eliminates order-to-item fan-out errors while preserving the 775 orders without items, and precomputes delivery SLA (`delivery_days`, `is_late_delivery`) and repeat-order sequence (`ROW_NUMBER()`). | Requires refreshing `fct_orders` whenever underlying order or item rows change. |
| **Offline mocked unit tests + GitHub Actions CI (`ruff` + `unittest`)** | Verifies linting, locked dependency install (`uv sync --locked`), and runner/audit logic in ~12 seconds on Linux without Docker or raw CSVs. | Live PostgreSQL behavior is verified separately via isolated integration scripts. |

## Stack

- Python 3.13.14 and uv
- Psycopg 3
- PostgreSQL 17
- Docker Compose
- SQL
- Ruff & GitHub Actions CI

## Dataset

Source: [Olist Brazilian E-Commerce Dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce).

Download and extract the dataset, then place these files in `data/raw/`:

- `olist_customers_dataset.csv`
- `olist_orders_dataset.csv`
- `olist_order_items_dataset.csv`

Raw datasets are excluded from Git.

## Data Dictionary

This reference follows the table definitions in
[`sql/001_create_staging.sql`](sql/001_create_staging.sql), the view in
[`sql/002_create_monthly_summary.sql`](sql/002_create_monthly_summary.sql),
the audit tables in [`sql/003_create_pipeline_audit.sql`](sql/003_create_pipeline_audit.sql)
and [`sql/004_create_step_metrics.sql`](sql/004_create_step_metrics.sql),
and the Star Schema tables in
[`sql/005_create_dimensions.sql`](sql/005_create_dimensions.sql) and
[`sql/006_create_facts.sql`](sql/006_create_facts.sql).
`Nullable` describes whether the database column accepts SQL NULL; it does not
describe how many missing values were observed during profiling.
All `TIMESTAMP` columns below are `TIMESTAMP WITHOUT TIME ZONE`.

### staging.customers

- Source: `olist_customers_dataset.csv`.
- Grain: one source customer record per `customer_id`.
- Primary key: `customer_id`.

| Column | PostgreSQL type | Nullable | Description |
|---|---|---|---|
| `customer_id` | `TEXT` | No | Customer-record identifier used to join with `staging.orders.customer_id`. |
| `customer_unique_id` | `TEXT` | Yes | Identifier used to recognize the same customer across orders; not declared UNIQUE in this schema. |
| `customer_zip_code_prefix` | `TEXT` | Yes | Customer postal-code prefix, stored as text to preserve leading zeros. |
| `customer_city` | `TEXT` | Yes | Customer city. |
| `customer_state` | `TEXT` | Yes | Customer state abbreviation. |

Use `customer_id` for the order-to-customer JOIN. Use `customer_unique_id` when
studying repeat customers; counting customer records alone does not establish
the number of distinct people.

### staging.orders

- Source: `olist_orders_dataset.csv`.
- Grain: one row per order.
- Primary key: `order_id`.
- Foreign key: `customer_id` references `staging.customers.customer_id`.

| Column | PostgreSQL type | Nullable | Description |
|---|---|---|---|
| `order_id` | `TEXT` | No | Order identifier used to join with `staging.order_items.order_id`. |
| `customer_id` | `TEXT` | No | Reference to the customer record associated with the order. |
| `order_status` | `TEXT` | No | Order status in the historical dataset snapshot. |
| `order_purchase_timestamp` | `TIMESTAMP` | No | Purchase timestamp used to determine the month in the analytical summary. |
| `order_approved_at` | `TIMESTAMP` | Yes | Order approval timestamp. |
| `order_delivered_carrier_date` | `TIMESTAMP` | Yes | Timestamp when the order was handed to the carrier. |
| `order_delivered_customer_date` | `TIMESTAMP` | Yes | Actual delivery timestamp to the customer. |
| `order_estimated_delivery_date` | `TIMESTAMP` | Yes | Estimated customer delivery date. |

Observed source statuses: `delivered`, `shipped`, `canceled`, `unavailable`,
`invoiced`, `processing`, `created`, and `approved`.
The column is TEXT; the schema does not restrict it to this list.

### staging.order_items

- Source: `olist_order_items_dataset.csv`.
- Grain: one item row within an order; an order can contain multiple item rows.
- Composite primary key: (`order_id`, `order_item_id`).
- Foreign key: `order_id` references `staging.orders.order_id`.

| Column | PostgreSQL type | Nullable | Description |
|---|---|---|---|
| `order_id` | `TEXT` | No | Reference to the parent order; can repeat across different item rows. |
| `order_item_id` | `INTEGER` | No | Item identifier within an order; only unique together with `order_id`. |
| `product_id` | `TEXT` | Yes | Product identifier from the source dataset. |
| `seller_id` | `TEXT` | Yes | Seller identifier from the source dataset. |
| `shipping_limit_date` | `TIMESTAMP` | Yes | Seller shipping deadline. |
| `price` | `NUMERIC` | No | Item price included in the monthly `total_item_value` metric. |
| `freight_value` | `NUMERIC` | Yes | Freight amount associated with the item; excluded from `total_item_value`. |

V1 does not load the products or sellers tables, so `product_id` and `seller_id`
have no database foreign-key constraints here.
Item-row count and distinct-product count are different measures; the same
product can appear in multiple item rows.

### analytics.monthly_order_summary

- Object type: view.
- Grain: one row per purchase month represented by delivered orders.
- Source: `staging.orders` joined with item totals aggregated per order.
- Months without delivered orders are omitted.

| Column | PostgreSQL type | Description |
|---|---|---|
| `order_month` | `DATE` | First day of the purchase month, derived from `order_purchase_timestamp`. |
| `order_count` | `BIGINT` | Number of delivered orders purchased in the month, counting each order once. |
| `total_item_value` | `NUMERIC` | Sum of item prices for those orders, excluding freight. |

The view derives its rows from staging when queried; it is not a separate
physical copy of the summary data.

### analytics.dim_date

- Object type: table (`sql/005_create_dimensions.sql`).
- Grain: one row per calendar date from the earliest to the latest order purchase date (`2016-09-04` to `2018-10-17`, 774 days).
- Primary key: `date_key` (`INTEGER` in `YYYYMMDD` format).
- Key columns: `full_date`, `year`, `quarter`, `month`, `month_name`, `day_of_month`, `day_of_week` (ISO `1`–`7`), `day_name`, `is_weekend`.

### analytics.dim_customers

- Object type: table (`sql/005_create_dimensions.sql`).
- Grain: one row per `customer_id`.
- Primary key: `customer_id`.
- Key columns: `customer_unique_id`, `customer_zip_code_prefix`, `customer_city`, `customer_state`.

### analytics.fct_orders

- Object type: table (`sql/006_create_facts.sql`).
- Grain: one row per order (`order_id`), with item totals pre-aggregated to prevent fan-out joins.
- Primary key: `order_id`.
- Foreign keys: `customer_id` → `analytics.dim_customers(customer_id)`, `purchase_date_key` → `analytics.dim_date(date_key)`.
- Key metrics: `item_count`, `total_item_value`, `total_freight_value`, `gross_order_value`, `delivery_days`, `estimated_delivery_days`, `is_late_delivery`, `customer_order_seq`, `is_repeat_order`.

### analytics.fct_order_items

- Object type: table (`sql/006_create_facts.sql`).
- Grain: one row per item line within an order (`order_id`, `order_item_id`).
- Composite primary key: (`order_id`, `order_item_id`).
- Foreign keys: `order_id` → `analytics.fct_orders(order_id)`, `customer_id` → `analytics.dim_customers(customer_id)`, `purchase_date_key` → `analytics.dim_date(date_key)`.
- Key metrics: `product_id`, `seller_id`, `shipping_limit_date`, `price`, `freight_value`, `total_line_value`.

### audit.pipeline_runs

- Grain: one row per recorded pipeline invocation.
- Primary key: `run_id`, generated by Python.
- Audit writes commit separately from the data-loading transactions.

| Column | PostgreSQL type | Nullable | Description |
|---|---|---|---|
| `run_id` | `UUID` | No | Unique execution identifier. |
| `pipeline_name` | `TEXT` | No | Pipeline identifier. |
| `started_at` | `TIMESTAMPTZ` | No | Start time assigned by PostgreSQL. |
| `finished_at` | `TIMESTAMPTZ` | Yes | Completion time; NULL while running. |
| `status` | `TEXT` | No | `running`, `succeeded`, or `failed`. |
| `failed_step` | `TEXT` | Yes | Failed stage label; NULL for successful runs. |
| `exit_code` | `INTEGER` | Yes | Final result code; 0 for success. |

Duration is calculated as `finished_at - started_at`; it is not stored separately.

### audit.pipeline_step_metrics

- Grain: one row per target table processed inside a pipeline run.
- Composite primary key: (`run_id`, `table_name`).
- Foreign key: `run_id` references `audit.pipeline_runs.run_id`.
- Database `CHECK` constraints enforce `load_mode IN ('snapshot', 'upsert')`, non-negative counts, and `inserted_rows + updated_rows + unchanged_rows = source_rows`.

| Column | PostgreSQL type | Nullable | Description |
|---|---|---|---|
| `run_id` | `UUID` | No | Parent pipeline execution identifier. |
| `table_name` | `TEXT` | No | Target table name (for example `staging.orders`). |
| `load_mode` | `TEXT` | No | Load policy used for the table: `snapshot` or `upsert`. |
| `source_rows` | `INTEGER` | No | Number of CSV rows read for the table. |
| `inserted_rows` | `INTEGER` | No | Number of new rows inserted into the target table. |
| `updated_rows` | `INTEGER` | No | Number of existing rows modified because at least one non-key column changed. |
| `unchanged_rows` | `INTEGER` | No | Number of rows skipped or matched with identical values. |
| `recorded_at` | `TIMESTAMPTZ` | No | Timestamp when the step metrics were recorded. |

### Relationships and JOIN Keys

| Referencing column | Referenced column |
|---|---|
| `staging.orders.customer_id` | `staging.customers.customer_id` |
| `staging.order_items.order_id` | `staging.orders.order_id` |
| `analytics.fct_orders.customer_id` | `analytics.dim_customers.customer_id` |
| `analytics.fct_orders.purchase_date_key` | `analytics.dim_date.date_key` |
| `analytics.fct_order_items.order_id` | `analytics.fct_orders.order_id` |
| `analytics.fct_order_items.customer_id` | `analytics.dim_customers.customer_id` |
| `analytics.fct_order_items.purchase_date_key` | `analytics.dim_date.date_key` |
| `audit.pipeline_step_metrics.run_id` | `audit.pipeline_runs.run_id` |

Each order references one customer record, and each item references one order.
When orders are joined to items, order-level fields repeat for each item.
For order counts, use `COUNT(DISTINCT orders.order_id)` or aggregate items to one
row per order before counting, as the monthly summary does.

### Query Examples for pgAdmin

Preview delivered order items together with order and customer information.
The result has one row per item, not one row per order:

```sql
SELECT
    orders.order_id,
    orders.order_purchase_timestamp,
    customers.customer_city,
    customers.customer_state,
    items.order_item_id,
    items.product_id,
    items.price,
    items.freight_value
FROM staging.orders AS orders
INNER JOIN staging.customers AS customers
    ON orders.customer_id = customers.customer_id
INNER JOIN staging.order_items AS items
    ON orders.order_id = items.order_id
WHERE orders.order_status = 'delivered'
ORDER BY orders.order_id, items.order_item_id
LIMIT 20;
```

Read the monthly analytical output:

```sql
SELECT order_month, order_count, total_item_value
FROM analytics.monthly_order_summary
ORDER BY order_month;
```

Analyze top customer states by delivered revenue, delivery SLA, and repeat orders using the Star Schema:

```sql
SELECT
    c.customer_state,
    COUNT(*) AS delivered_orders,
    SUM(f.total_item_value) AS total_item_revenue,
    ROUND(AVG(f.delivery_days), 2) AS avg_delivery_days,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE f.is_late_delivery)
        / NULLIF(COUNT(*) FILTER (WHERE f.is_late_delivery IS NOT NULL), 0),
        2
    ) AS late_delivery_pct,
    COUNT(*) FILTER (WHERE f.is_repeat_order) AS repeat_orders
FROM analytics.fct_orders AS f
INNER JOIN analytics.dim_customers AS c
    ON f.customer_id = c.customer_id
WHERE f.order_status = 'delivered'
GROUP BY c.customer_state
ORDER BY total_item_revenue DESC
LIMIT 5;
```

## Analytical Rules

- Include orders with status `delivered` in the dataset snapshot.
- Group orders by purchase month using `order_purchase_timestamp`.
- Sum item prices, excluding freight.
- Aggregate items per order before counting orders.
- Omit months without delivered orders.
- Preserve all source order statuses in staging.

Output: `analytics.monthly_order_summary`.

## Verified Results

| Check | Result |
|---|---:|
| Customers loaded (`staging.customers` / `analytics.dim_customers`) | 99,441 |
| Orders loaded (`staging.orders` / `analytics.fct_orders`) | 99,441 |
| Order items loaded (`staging.order_items` / `analytics.fct_order_items`) | 112,650 |
| Calendar dates (`analytics.dim_date`, `2016-09-04` to `2018-10-17`) | 774 |
| All-orders item value (`fct_orders` & `fct_order_items`) | 13591643.70 |
| Months reconciled (`analytics.monthly_order_summary`) | 23 |
| Delivered orders (`fct_orders` & `monthly_order_summary`) | 96,478 |
| Delivered item value (`fct_orders` & `monthly_order_summary`) | 13221498.11 |

Each month's order count and item value matched an independent calculation
from the source CSV files using Python and Decimal.

## Fresh Setup — PowerShell

Prerequisites: Git, uv, and Docker Desktop with the Engine running.

### 1. Clone and install dependencies

```powershell
git clone https://github.com/NorpajSucces/ecommerce-data-pipeline.git
Set-Location ecommerce-data-pipeline
uv sync --locked
```

### 2. Configure the local environment

For a new clone:

```powershell
Copy-Item .env.example .env
```

Set a unique `POSTGRES_PASSWORD` in `.env`.
Keep the example database/user `ecommerce` for the commands below.

The default connection from Python is `127.0.0.1:5433`.
The `.env` file is excluded from Git.

Create `data/raw/` and add the three CSV files listed above.

### 3. Profile the source data

```powershell
uv run python scripts/inspect_orders.py
uv run python scripts/inspect_customers.py
uv run python scripts/inspect_order_items.py
```

### 4. Start PostgreSQL and create staging tables

```powershell
docker compose --env-file .env config --quiet
docker compose --env-file .env up -d --wait
```

```powershell
Get-Content -Raw .\sql\001_create_staging.sql | docker compose --env-file .env exec -T postgres psql -U ecommerce -d ecommerce -v ON_ERROR_STOP=1
```

Check the Python connection:

```powershell
uv run --env-file .env python scripts/check_database_connection.py
```

### 5. Perform the initial load

Load in foreign-key dependency order:

```powershell
uv run --env-file .env python scripts/load_customers.py
uv run --env-file .env python scripts/load_orders.py
uv run --env-file .env python scripts/load_order_items.py
```

All three loaders load an empty target, skip matching data, and reject
differing data when the target is populated.

Each loader runs in a transaction and checks source and database row counts
before committing.

Empty CSV fields become SQL NULL. Malformed records and database constraint
violations stop the transaction.

### 6. Create the monthly summary

```powershell
Get-Content -Raw .\sql\002_create_monthly_summary.sql | docker compose --env-file .env exec -T postgres psql -U ecommerce -d ecommerce -v ON_ERROR_STOP=1
```

### 7. Reconcile against the source CSV files

```powershell
uv run --env-file .env python scripts/verify_monthly_summary.py
```

Expected result: reconciliation passes for 23 months, 96,478 delivered orders,
and total item value of 13221498.11.

Inspect the output:

```powershell
docker compose --env-file .env exec postgres psql -U ecommerce -d ecommerce -c "SELECT * FROM analytics.monthly_order_summary ORDER BY order_month;"
```

### 8. Create the pipeline audit tables

```powershell
Get-Content -Raw .\sql\003_create_pipeline_audit.sql | docker compose --env-file .env exec -T postgres psql -U ecommerce -d ecommerce -v ON_ERROR_STOP=1
Get-Content -Raw .\sql\004_create_step_metrics.sql | docker compose --env-file .env exec -T postgres psql -U ecommerce -d ecommerce -v ON_ERROR_STOP=1
```

This creates `audit.pipeline_runs` and `audit.pipeline_step_metrics`. Empty
tables are expected until the audited runner or incremental check is executed.

### 9. Build and verify the analytics Star Schema

```powershell
uv run --env-file .env python scripts/build_star_schema.py
uv run --env-file .env python scripts/verify_star_schema.py
```

`scripts/build_star_schema.py` idempotently applies
`sql/005_create_dimensions.sql` (`analytics.dim_date`, `analytics.dim_customers`)
and `sql/006_create_facts.sql` (`analytics.fct_orders`, `analytics.fct_order_items`)
using `ON CONFLICT` updates. `scripts/verify_star_schema.py` reconciles row
counts against `staging`, financial sums across `fct_orders` and
`fct_order_items`, delivered totals against `analytics.monthly_order_summary`,
and row-level business logic invariants.

## Resuming an Existing Setup

After completing the initial setup, start PostgreSQL and run the pipeline:

```powershell
docker compose --env-file .env up -d --wait
uv run --env-file .env python scripts/run_pipeline.py
```

The runner executes 7 sequential steps: checks the database connection, runs the
customers, orders, and order items loaders in dependency order, refreshes the
analytics Star Schema, reconciles the monthly summary against the original CSV
files, and verifies Star Schema invariants. It stops on the first failed step
and returns a nonzero exit code. Each loader commits independently; the runner
does not wrap all steps in one transaction.

The staging tables, analytical view, and audit tables must already exist. The runner does not
start Docker, execute the setup SQL, or schedule future runs. On the existing
matching dataset, all three loaders report `skipped`, followed by successful
reconciliation and `Pipeline completed successfully.` Optional CLI flags allow
switching load mode (`--mode snapshot` default, or `--mode upsert`) and passing
CSV overrides (`--customers-input`, `--orders-input`, `--order-items-input`) to
the corresponding loader for controlled validation or incremental batch runs.
The runner forwards `--mode` and `--run-id` to each loader so per-table row
metrics are recorded automatically in `audit.pipeline_step_metrics`.

All three loaders support both matching-data snapshot reruns and PostgreSQL 17
`MERGE` incremental upserts via `scripts/loader_cli.py`.
The summary is a view, so its query uses the current staging data.

### Inspect Pipeline History

The runner inserts a `running` audit row before executing the steps and updates
that row to `succeeded` or `failed` when it finishes. Database `CHECK`
constraints enforce consistency across `status`, `finished_at`, `failed_step`,
and `exit_code`. Even a matching-data rerun creates a new audit row and records
per-table row counts in `audit.pipeline_step_metrics`. Success is reported only
after the final audit update succeeds. If initial audit creation fails, the
runner exits before executing steps.

```sql
SELECT
    run_id, pipeline_name, started_at, finished_at,
    finished_at - started_at AS duration,
    status, failed_step, exit_code
FROM audit.pipeline_runs
ORDER BY started_at DESC
LIMIT 10;
```

Inspect per-table row metrics joined with run history:

```sql
SELECT
    r.pipeline_name,
    r.status,
    m.table_name,
    m.load_mode,
    m.source_rows,
    m.inserted_rows,
    m.updated_rows,
    m.unchanged_rows,
    m.recorded_at
FROM audit.pipeline_runs AS r
INNER JOIN audit.pipeline_step_metrics AS m
    ON r.run_id = m.run_id
ORDER BY r.started_at DESC, m.recorded_at ASC
LIMIT 12;
```

If the process is forcibly terminated or the final audit update fails, a row may
remain `running`. Automatic recovery of these records is not implemented.

### Run Linter and Offline Unit Tests

```powershell
uv run ruff check .
uv run python -m unittest discover -s tests -v
```

`ruff` checks Python style and static lint rules (`E`, `F`, `W`) configured in
`pyproject.toml`. The `tests` directory contains unit tests for the pipeline
runner (`tests/test_run_pipeline.py`) and audit helper
(`tests/test_pipeline_audit.py`). They mock subprocess calls and database
connections to verify successful runs, step failure handling, keyboard
interrupts, audit creation/finalization errors, CLI input and `--mode` /
`--run-id` forwarding, audit state validation, and per-table step metrics
accounting without connecting to PostgreSQL or requiring `.env`. Both checks
run automatically on every push and pull request to `main` via
[`.github/workflows/ci.yml`](.github/workflows/ci.yml).

### Check Initial Loading in Isolation

```powershell
uv run --env-file .env python scripts/verify_empty_target.py
```

This check creates three uniquely named test tables in `staging`, copying the
customers, orders, and order items structures. It explicitly adds foreign keys
between the test tables, then loads the original CSVs in dependency order.
A second pass verifies that all matching snapshots are skipped.

Expected results are `loaded` followed by `skipped` for each dataset, with 99,441
customers, 99,441 orders, and 112,650 items. The script drops only its test tables
in reverse dependency order in a `finally` block. The three main staging tables
are not modified. This checks the shared loader with foreign keys active; it
does not perform a fresh-clone setup or deliberately test invalid foreign keys.

### Check Incremental Loading in Isolation

Because Olist is a historical dataset, incremental batches are simulated
deterministically from the raw CSV files using a `2018-07-01 00:00:00` cutoff:

```powershell
uv run python scripts/create_simulated_batches.py
uv run --env-file .env python scripts/verify_incremental_load.py
```

- **Batch 1** contains orders purchased before `2018-07-01` (with 1,705 orders
  that were delivered on or after `2018-07-01` rolled back to pre-delivery
  status `shipped` or `processing` and `NULL` delivery dates).
- **Batch 2** contains new orders from `2018-07-01` onward, the 1,705 updated
  orders restored to their final `delivered` state, and 500 unchanged orders
  carried over from Batch 1.
- `scripts/verify_incremental_load.py` creates three isolated FK-linked test
  tables, runs `Batch 1 → Batch 2 → Rerun Batch 2` using PostgreSQL 17
  `MERGE ... RETURNING merge_action()` with `IS DISTINCT FROM`, records metrics
  into `audit.pipeline_runs` and `audit.pipeline_step_metrics`, confirms exact
  row-by-row parity with the original staging tables via two-way `EXCEPT ALL`,
  and drops the test tables in a `finally` block.

## Data Quality Findings

- Order IDs and customer IDs were populated and unique.
- All item composite keys were populated and unique.
- All checked order/customer references were found.
- There were 775 orders without items, including one shipped order.
- All delivered orders had items.
- All inspected item prices were finite and positive.

The cause of the shipped order without items has not been established.

## Limitations

- Historical dataset and manual execution (incremental batches are simulated
  deterministically from Olist timestamps).
- No scheduling, dashboard, or cloud deployment.
- Freight values and product/seller references were not validated.
- Fresh-clone reproduction is pending verification.

## Documentation

- [Project brief](project-brief.md)
- [Orders profiling](docs/orders-profiling.md)
- [Customers profiling](docs/customers-profiling.md)
- [Order items profiling](docs/order-items-profiling.md)
- [V1 validation results](docs/v1-validation.md)
- [V2 validation results](docs/v2-validation.md)
- [V3 validation results](docs/v3-validation.md)
