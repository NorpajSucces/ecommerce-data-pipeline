# Load or verify orders data in snapshot or upsert mode.

from pathlib import Path

from loader_cli import run_loader_cli

project_root = Path(__file__).resolve().parent.parent

run_loader_cli(
    description="Load or verify order data.",
    display_name="Orders",
    table_name="orders",
    default_input=project_root / "data" / "raw" / "olist_orders_dataset.csv",
    expected_columns=[
        "order_id",
        "customer_id",
        "order_status",
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ],
    key_columns=["order_id"],
)
