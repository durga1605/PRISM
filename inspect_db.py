"""Inspect MongoDB collections for a plant."""

import os
import sys

# Set up Django environment
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "PMS.settings")
sys.path.append(os.getcwd())

from core.mongo_connection import get_db_connection_machine


def inspect():
    """Print collections and sample docs for plant 034."""
    plant_code = "034"
    print(f"--- Inspecting Plant: {plant_code} ---")

    try:
        db = get_db_connection_machine(plant_code)

        # 1. List Collections
        collections = db.list_collection_names()
        print(f"Collections: {collections}")

        # 2. Sample sqf_data
        print("\n--- Sample from sqf_data ---")
        sqf = db["sqf_data"]
        sample_cursor = sqf.find({}, {"message": 1}).limit(5)
        for i, doc in enumerate(sample_cursor):
            print(f"Doc {i}: {doc.get('message')}")

        # 3. Search for specific patterns
        print("\n--- Searching for tags with 'TEMP' or 'RPM' ---")
        pattern_cursor = sqf.find(
            {"message.name": {"$regex": "TEMP|RPM|CP|OIL|AGIT|ALARM"}},
            {"message.name": 1},
        ).limit(20)

        found_any = False
        for doc in pattern_cursor:
            print(f"Found Tag: {doc['message']['name']}")
            found_any = True

        if not found_any:
            print("No tags matching the pattern were found.")

    except Exception as e:
        print(f"Error: {e}")


if __name__ == "__main__":
    inspect()
