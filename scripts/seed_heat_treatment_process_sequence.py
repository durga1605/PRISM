"""Seed heat_treatment_process_sequence collection with default process order."""

import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "PMS.settings")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + "/..")
django.setup()

from core.mongo_connection import get_db_connection_machine  # noqa: E402

SEQUENCE = [
    {"process_name": "prewashing", "sequence": 1},
    {"process_name": "preheating", "sequence": 2},
    {"process_name": "heating", "sequence": 3},
    {"process_name": "quenching", "sequence": 4},
    {"process_name": "tempering", "sequence": 5},
]


def seed(plant_code: str) -> None:
    db = get_db_connection_machine(plant_code)
    col = db["heat_treatment_process_sequence"]

    existing = list(col.find({}, {"_id": 0, "process_name": 1}))
    existing_names = {str(d.get("process_name", "")).strip().lower() for d in existing}

    to_insert = []
    for item in SEQUENCE:
        if item["process_name"].lower() not in existing_names:
            to_insert.append(item)

    if to_insert:
        col.insert_many(to_insert)
        print(
            f"Inserted {len(to_insert)} process sequence records for plant {plant_code}."
        )
    else:
        print(f"Process sequence already seeded for plant {plant_code}.")


if __name__ == "__main__":
    plant = sys.argv[1] if len(sys.argv) > 1 else "041"
    seed(plant)
