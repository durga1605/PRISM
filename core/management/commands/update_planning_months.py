"""Package/module `core.management.commands.update_planning_months`."""
from django.core.management.base import BaseCommand
from core.mongo_connection import get_db_connection_machine


class Command(BaseCommand):
    """Django management command."""
    help = "Update planning_month fields to 3-letter abbreviations"

    def add_arguments(self, parser):
        """Add Arguments for this object."""
        parser.add_argument("plant_code", type=str, help="Plant code to update")

    def handle(self, *args, **options):
        """Execute the management command."""
        plant_code = options["plant_code"]

        db = get_db_connection_machine(plant_code)
        collection = db["PMS_timing_sprocket_planning"]

        month_abbrev = {
            "JANUARY": "JAN",
            "FEBRUARY": "FEB",
            "MARCH": "MAR",
            "APRIL": "APR",
            "MAY": "MAY",
            "JUNE": "JUN",
            "JULY": "JUL",
            "AUGUST": "AUG",
            "SEPTEMBER": "SEP",
            "OCTOBER": "OCT",
            "NOVEMBER": "NOV",
            "DECEMBER": "DEC",
        }

        # Find all documents
        documents = list(collection.find({}))

        updated_count = 0
        for doc in documents:
            planning_month = doc.get("planning_month", "")
            if planning_month and len(planning_month) > 3:
                new_month = month_abbrev.get(
                    planning_month.upper(), planning_month.upper()[:3]
                )
                if new_month != planning_month:
                    # Update document
                    collection.update_one(
                        {"_id": doc["_id"]}, {"$set": {"planning_month": new_month}}
                    )
                    # Also update in data array
                    data = doc.get("data", [])
                    for item in data:
                        if item.get("planning_month") == planning_month:
                            item["planning_month"] = new_month
                    collection.update_one({"_id": doc["_id"]}, {"$set": {"data": data}})
                    updated_count += 1
                    self.stdout.write(
                        f"Updated {doc['_id']} from {planning_month} to {new_month}"
                    )

        self.stdout.write(
            self.style.SUCCESS(f"Successfully updated {updated_count} documents")
        )
