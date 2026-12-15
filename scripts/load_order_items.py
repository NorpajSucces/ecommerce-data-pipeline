# Load or verify order items data in snapshot or upsert mode.

from pathlib import Path

from loader_cli import run_loader_cli

project_root = Path(__file__).resolve().parent.parent

run_loader_cli(
    description="Load or verify order item data.",
    display_name="Order items",
    table_name="order_items",
    default_input=project_root / "data" / "raw" / "olist_order_items_dataset.csv",
    expected_columns=[
        "order_id",
        "order_item_id",
        "product_id",
        "seller_id",
        "shipping_limit_date",
        "price",
        "freight_value",
    ],
    key_columns=["order_id", "order_item_id"],
)
