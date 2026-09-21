"""Dev-only seed script for WorkOrder sample data.

Creates 120 unique WorkOrder documents in the 'workorders' collection
with MongoDB-side indexes. Safe to re-run (skips existing codes).

Usage:
    python manage.py seed_workorders --plant-code=034
"""

import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from pymongo import InsertOne

from core.mongo_connection import get_db_connection_machine

IST = ZoneInfo("Asia/Kolkata")
WO_COL = "workorders"
NUM_RECORDS = 120

OPERATIONS = [
    "Assembly",
    "Molding",
    "Casting",
    "Machining",
    "Welding",
    "Inspection",
    "Heat Treatment",
    "Painting",
    "Polishing",
    "Packaging",
]

PARTS = [
    "Default(Default001)",
    "Bracket(Bracket002)",
    "Housing(Housing003)",
    "Shaft(Shaft004)",
    "Gear(Gear005)",
    "Plate(Plate006)",
    "Flange(Flange007)",
    "Coupling(Coupling008)",
    "Impeller(Impeller009)",
    "Valve(Valve010)",
]

COLORS = [
    "#2196F3",
    "#FF5722",
    "#4CAF50",
    "#9C27B0",
    "#FF9800",
    "#00BCD4",
    "#8BC34A",
    "#E91E63",
    "#FFC107",
    "#607D8B",
    "#3F51B5",
    "#009688",
    "#F44336",
    "#673AB7",
    "#CDD2C2",
]


def random_bool(ratio=0.3):
    return random.random() < ratio


def generate_workorder(i):
    """Generate a single unique work order document (no _id)."""
    seq = 1000 + i
    title = f"H06F896{seq:06d}"
    code = f"01W6363{seq % 1000:03d}"
    part = PARTS[i % len(PARTS)]
    cavity = (i % 6) + 1
    quantity = [50, 100, 200, 500, 1000, 2500, 5000][i % 7]
    operation = OPERATIONS[i % len(OPERATIONS)]
    description = (
        f"Sample WorkOrder for {operation} of {part} — cavity "
        f"{cavity}, qty {quantity}."
    )
    color = COLORS[i % len(COLORS)]
    is_interlock = random_bool(0.3)
    is_secondary = random_bool(0.25)

    days_ago = random.randint(0, 60)
    ts = datetime.now(IST) - timedelta(days=days_ago)
    return {
        "workorder_title": title,
        "workorder_code": code,
        "part": part,
        "cavity": cavity,
        "quantity": quantity,
        "operation": operation,
        "description": description,
        "workorder_color": color,
        "is_interlock": is_interlock,
        "is_secondary_operation": is_secondary,
        "created_at": ts,
        "updated_at": ts,
    }


class Command(BaseCommand):
    help = "Seed 120 sample WorkOrder documents into MongoDB (dev only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--plant-code",
            required=True,
            help="Plant code (e.g. 034) to select the MongoDB database.",
        )
        parser.add_argument(
            "--count",
            type=int,
            default=NUM_RECORDS,
            help=f"Number of work orders to seed (default {NUM_RECORDS}).",
        )

    def handle(self, *args, **options):
        plant_code = options["plant_code"]
        count = options["count"]

        try:
            db = get_db_connection_machine(plant_code)
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"MongoDB connection failed: {exc}"))
            return

        col = db[WO_COL]

        # Create indexes (idempotent)
        col.create_index("workorder_code", unique=True, name="wo_code_unique")
        col.create_index("workorder_title", name="wo_title_idx")
        col.create_index([("created_at", -1)], name="wo_created_desc")
        self.stdout.write(
            self.style.SUCCESS("Indexes ensured on workorders collection.")
        )

        # Generate documents
        candidates = [generate_workorder(i) for i in range(count)]

        # Use Set for O(1) code-uniqueness tracking before insert
        existing_codes = set(
            col.distinct(
                "workorder_code",
                {"workorder_code": {"$in": [c["workorder_code"] for c in candidates]}},
            )
        )

        to_insert = [
            InsertOne(doc)
            for doc in candidates
            if doc["workorder_code"] not in existing_codes
        ]

        if not to_insert:
            self.stdout.write(
                self.style.WARNING("All work orders already exist. Nothing to insert.")
            )
            return

        result = col.bulk_write(to_insert, ordered=False)
        inserted = result.inserted_count

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {inserted} work orders into '{WO_COL}' "
                f"for plant {plant_code}."
            )
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Total work orders in collection: {col.count_documents({})}"
            )
        )
