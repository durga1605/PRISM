import os
import sys
from datetime import datetime, timezone

# Set up Django environment
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "PMS.settings")
sys.path.append(os.getcwd())

from core.mongo_connection import get_db_connection_machine

def inspect():
    plant_code = "034"
    print(f"--- Inspecting Plant: {plant_code} ---")

    try:
        db = get_db_connection_machine(plant_code)
        
        # 1. List Collections
        collections = db.list_collection_names()
        print(f"Collections: {collections}")

        # 2. Check machine_data
        print("\n--- Checking machine_data ---")
        if "machine_data" in collections:
            # Check for recent data
            recent = db["machine_data"].find().sort("cycle_start", -1).limit(1)
            for doc in recent:
                print(f"Latest machine_data doc: {doc}")
        else:
            print("Collection 'machine_data' not found.")

        # 3. Check Mbd
        print("\n--- Checking Mbd ---")
        if "Mbd" in collections:
            recent = db["Mbd"].find().sort("cycle_start", -1).limit(1)
            for doc in recent:
                print(f"Latest Mbd doc: {doc}")
        else:
            print("Collection 'Mbd' not found.")

        # 4. Check PMS_machine_info for category mapping
        print("\n--- Checking PMS_machine_info ---")
        if "PMS_machine_info" in collections:
            # Let's see what machine_name and category we have
            machines = db["PMS_machine_info"].find({}, {"machine_name": 1, "category": 1}).limit(10)
            for doc in machines:
                print(f"Machine Info: {doc}")
        else:
            print("Collection 'PMS_machine_info' not found.")

        # 5. Check machine_name in machine_data (case sensitivity/alias check)
        print("\n--- Checking machine_name samples in machine_data ---")
        if "machine_data" in collections:
             sample = db["machine_data"].find({}, {"machine_name": 1}).limit(5)
             for doc in sample:
                 print(f"Sample machine_name in machine_data: {doc.get('machine_name')}")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    inspect()
