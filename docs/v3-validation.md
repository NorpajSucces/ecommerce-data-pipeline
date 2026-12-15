# V3A Validation — Analytics Star Schema

## Scope
Kimball-style dimensional model in schema `analytics` built from the existing
`staging` tables (`customers`, `orders`, `order_items`) using idempotent
PostgreSQL SQL transformations:

- `sql/005_create_dimensions.sql` → `analytics.dim_date`, `analytics.dim_customers`
- `sql/006_create_facts.sql` → `analytics.fct_orders`, `analytics.fct_order_items`
- `scripts/build_star_schema.py` → Python orchestrator applying both SQL files
- `scripts/verify_star_schema.py` → Automated 4-layer reconciliation checks
- `scripts/run_pipeline.py` → Expanded from 5 to 7 sequential steps (adding Star Schema build and verification)

## Design Decisions
- **Materialized physical tables (not views):** Dimension and fact tables are
  stored physically with explicit `PRIMARY KEY`, `FOREIGN KEY`, and secondary
  FK/filter indexes (`purchase_date_key`, `customer_id`, `order_status`).
- **Idempotent refreshes without breaking FKs:** Dimensions and facts use
  `INSERT ... ON CONFLICT (...) DO UPDATE ... WHERE (...) IS DISTINCT FROM (...)`
  (and `DO NOTHING` for immutable calendar dates), allowing safe re-execution
  without `DROP TABLE CASCADE`.
- **Anti fan-out aggregation:** `fct_orders` aggregates `staging.order_items`
  per `order_id` first and uses `LEFT JOIN` with `COALESCE(..., 0)` so the 775
  orders without items are preserved accurately.
- **Deterministic repeat-customer sequencing:** `customer_order_seq` uses
  `ROW_NUMBER() OVER (PARTITION BY customer_unique_id ORDER BY order_purchase_timestamp, order_id)`
  with `order_id` as a deterministic tie-breaker.
- **Delivery SLA metrics:** `delivery_days`, `estimated_delivery_days`, and
  `is_late_delivery` are computed only when timestamps are populated (`NULL`
  otherwise).

## Executed Checks

### Dimensions Build (`sql/005_create_dimensions.sql`)
- Executed via `psql` with `-v ON_ERROR_STOP=1` and verified in pgAdmin
  (reviewed from terminal and pgAdmin screenshots supplied by the learner):
  - `analytics.dim_date`: `774` rows (`2016-09-04` to `2018-10-17`, zero date gaps).
  - `analytics.dim_customers`: `99,441` rows.

### Facts Build & Business Query (`sql/006_create_facts.sql`)
- Executed via `psql` with `-v ON_ERROR_STOP=1` and verified in pgAdmin
  (reviewed from terminal and pgAdmin screenshots):
  - `analytics.fct_orders`: `99,441` rows (3 secondary indexes created).
  - `analytics.fct_order_items`: `112,650` rows (2 secondary indexes created).
- Top 5 states delivered-order query in pgAdmin (`0.820s`):

| State | Delivered Orders | Total Item Revenue | Avg Delivery Days | Late Delivery % | Repeat Orders |
|---|---:|---:|---:|---:|---:|
| `SP` | 40,501 | 5,067,633.16 | 8.76 | 5.89% | 1,397 |
| `RJ` | 12,350 | 1,759,651.13 | 15.31 | 13.47% | 456 |
| `MG` | 11,354 | 1,552,481.83 | 12.01 | 5.61% | 366 |
| `RS` | 5,345 | 728,897.47 | 15.30 | 7.15% | 183 |
| `PR` | 4,923 | 666,063.51 | 11.99 | 5.00% | 160 |

### Automated Build & 4-Layer Reconciliation
- Executed `uv run --env-file .env python scripts/build_star_schema.py` and
  `uv run --env-file .env python scripts/verify_star_schema.py` (reviewed from
  terminal screenshot):
  - Idempotent re-application confirmed exact counts (`774`, `99,441`, `99,441`, `112,650`).
  - Cross-fact totals matched across `fct_orders` and `fct_order_items`
    (`All-orders item value: 13591643.70`).
  - Delivered totals matched `analytics.monthly_order_summary`
    (`Delivered orders: 96,478`, `Delivered item value: 13221498.11`).
  - Zero row-level business logic invariant violations.

### End-to-End 7-Step Pipeline & Offline Unit Tests
- Offline unit tests (`uv run python -m unittest discover -s tests -v`):
  17 tests passed (`OK`), covering the 7-step runner sequence and verifying
  `--mode` / `--run-id` are forwarded only to the 3 loader steps.
- End-to-end pipeline (`uv run --env-file .env python scripts/run_pipeline.py`):
  - `run_id`: `5abf1e01-5c03-4cf4-a9a8-52419f48e4a8`.
  - Audited in `audit.pipeline_runs`: `status = succeeded`, `failed_step = NULL`,
    `exit_code = 0`, duration `24.18s`.

### V3B — Ruff Linter & GitHub Actions CI
- Added `ruff` as a dev dependency (`uv add --dev ruff`) with `[tool.ruff]`
  configuration (`target-version = "py313"`, `line-length = 88`, rules `E`, `F`, `W`).
- Initial scan found zero logic (`F`) or style (`E`) errors and 22 trailing-newline
  findings (`W292`), all auto-fixed via `uv run ruff check --fix .` → `All checks passed!`.
- Added `.github/workflows/ci.yml` running `uv sync --locked`, `uv run ruff check .`,
  and `uv run python -m unittest discover -s tests -v` on `ubuntu-latest` for every
  push and pull request to `main`.
- Verified live on GitHub Actions (`CI #1`, commit `855c2d1`, reviewed from screenshot):
  passed green in `12s`, confirming reproducible dependency installation and
  cross-platform (Windows + Linux) test parity.

## Remaining Optional Enhancements
- Optional dimension expansion (`dim_products`, `dim_sellers`) if additional
  Olist CSVs are added.
- Fresh-clone local database setup reproduction from scratch.
- Optional dbt migration or BI dashboard layer on top of `analytics.*`.
