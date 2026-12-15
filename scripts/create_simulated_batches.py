# Generate deterministic simulated Batch 1 and Batch 2 CSVs from the Olist dataset.

import csv
from pathlib import Path

CUTOFF_TIMESTAMP = "2018-07-01 00:00:00"
UNCHANGED_ORDER_SAMPLE_SIZE = 500

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
OUTPUT_DIR = RAW_DIR / "simulated_batches"


def read_csv_rows(file_path):
    with file_path.open(mode="r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if not reader.fieldnames:
            raise ValueError(f"Missing header in {file_path}.")
        return list(reader.fieldnames), list(reader)


def write_csv_rows(file_path, fieldnames, rows):
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open(mode="w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def build_pre_cutoff_order(row):
    simulated_row = dict(row)
    simulated_row["order_delivered_customer_date"] = ""

    if (
        simulated_row["order_delivered_carrier_date"]
        and simulated_row["order_delivered_carrier_date"] >= CUTOFF_TIMESTAMP
    ):
        simulated_row["order_delivered_carrier_date"] = ""
        simulated_row["order_status"] = "processing"
    else:
        simulated_row["order_status"] = "shipped"

    return simulated_row


def main():
    customer_fields, customers = read_csv_rows(
        RAW_DIR / "olist_customers_dataset.csv"
    )
    order_fields, orders = read_csv_rows(
        RAW_DIR / "olist_orders_dataset.csv"
    )
    item_fields, order_items = read_csv_rows(
        RAW_DIR / "olist_order_items_dataset.csv"
    )

    batch_1_orders = []
    batch_2_new_orders = []
    batch_2_updated_orders = []
    batch_2_unchanged_orders = []

    batch_1_order_ids = set()
    batch_2_new_order_ids = set()
    unchanged_order_ids = set()

    for row in orders:
        order_id = row["order_id"]

        if row["order_purchase_timestamp"] < CUTOFF_TIMESTAMP:
            batch_1_order_ids.add(order_id)

            is_delivered_after_cutoff = (
                row["order_status"] == "delivered"
                and row["order_delivered_customer_date"] >= CUTOFF_TIMESTAMP
            )

            if is_delivered_after_cutoff:
                batch_1_orders.append(build_pre_cutoff_order(row))
                batch_2_updated_orders.append(row)
            else:
                batch_1_orders.append(row)
                if len(unchanged_order_ids) < UNCHANGED_ORDER_SAMPLE_SIZE:
                    unchanged_order_ids.add(order_id)
                    batch_2_unchanged_orders.append(row)
        else:
            batch_2_new_order_ids.add(order_id)
            batch_2_new_orders.append(row)

    batch_2_orders = (
        batch_2_new_orders
        + batch_2_updated_orders
        + batch_2_unchanged_orders
    )

    batch_1_customer_ids = {row["customer_id"] for row in batch_1_orders}
    batch_2_customer_ids = {
        row["customer_id"]
        for row in (batch_2_new_orders + batch_2_unchanged_orders)
    }

    batch_1_customers = [
        row for row in customers if row["customer_id"] in batch_1_customer_ids
    ]
    batch_2_customers = [
        row for row in customers if row["customer_id"] in batch_2_customer_ids
    ]

    batch_1_items = [
        row for row in order_items if row["order_id"] in batch_1_order_ids
    ]
    batch_2_new_items = [
        row for row in order_items if row["order_id"] in batch_2_new_order_ids
    ]
    batch_2_unchanged_items = [
        row for row in order_items if row["order_id"] in unchanged_order_ids
    ]
    batch_2_items = batch_2_new_items + batch_2_unchanged_items

    batch_1_dir = OUTPUT_DIR / "batch_1"
    batch_2_dir = OUTPUT_DIR / "batch_2"

    write_csv_rows(batch_1_dir / "customers.csv", customer_fields, batch_1_customers)
    write_csv_rows(batch_1_dir / "orders.csv", order_fields, batch_1_orders)
    write_csv_rows(batch_1_dir / "order_items.csv", item_fields, batch_1_items)

    write_csv_rows(batch_2_dir / "customers.csv", customer_fields, batch_2_customers)
    write_csv_rows(batch_2_dir / "orders.csv", order_fields, batch_2_orders)
    write_csv_rows(batch_2_dir / "order_items.csv", item_fields, batch_2_items)

    print(f"Simulated batches created in: {OUTPUT_DIR}")
    print(f"Cutoff timestamp: {CUTOFF_TIMESTAMP}")
    print()
    print("Batch 1 (initial cut):")
    print(f"  customers:   {len(batch_1_customers)}")
    print(f"  orders:      {len(batch_1_orders)}")
    print(f"  order_items: {len(batch_1_items)}")
    print()
    print("Batch 2 (incremental):")
    print(
        f"  customers:   {len(batch_2_customers)} "
        f"(new: {len(batch_2_new_order_ids)}, "
        f"unchanged: {len(unchanged_order_ids)})"
    )
    print(
        f"  orders:      {len(batch_2_orders)} "
        f"(new: {len(batch_2_new_orders)}, "
        f"updated: {len(batch_2_updated_orders)}, "
        f"unchanged: {len(batch_2_unchanged_orders)})"
    )
    print(
        f"  order_items: {len(batch_2_items)} "
        f"(new: {len(batch_2_new_items)}, "
        f"unchanged: {len(batch_2_unchanged_items)})"
    )


if __name__ == "__main__":
    main()
