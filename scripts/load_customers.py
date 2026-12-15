# Load or verify customers data in snapshot or upsert mode.

from pathlib import Path

from loader_cli import run_loader_cli

project_root = Path(__file__).resolve().parent.parent

run_loader_cli(
    description="Load or verify customer data.",
    display_name="Customers",
    table_name="customers",
    default_input=project_root / "data" / "raw" / "olist_customers_dataset.csv",
    expected_columns=[
        "customer_id",
        "customer_unique_id",
        "customer_zip_code_prefix",
        "customer_city",
        "customer_state",
    ],
    key_columns=["customer_id"],
)
