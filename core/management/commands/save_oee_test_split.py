"""Management command to save daywise OEE into the test collection."""

from datetime import datetime
from datetime import time as dtime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand

from core.mongo_connection import get_db_connection_machine
from core.oee_daywise_test import (
    TEST_COLLECTION,
    get_daywise_business_day,
    run_daywise_oee_test,
)


class Command(BaseCommand):
    """Save live daywise OEE into the test collection only."""

    help = (
        "Save daywise OEE from LIVE trace into "
        f"{TEST_COLLECTION} only (08:00–08:00 IST, same as prod window). "
        "Does not modify daily_oee_report."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            help="Business day YYYY-MM-DD (default: current business day).",
        )
        parser.add_argument(
            "--plant",
            type=str,
            help="Single plant code (default: all PLANT_CODES).",
        )
        parser.add_argument(
            "--preview",
            action="store_true",
            help="Print sample rows after save.",
        )

    def handle(self, *args, **options):
        business_day = options.get("date")
        if business_day:
            business_day = datetime.strptime(business_day, "%Y-%m-%d").date()
        else:
            business_day = get_daywise_business_day()

        plants = [options["plant"]] if options.get("plant") else settings.PLANT_CODES

        self.stdout.write(
            self.style.WARNING(
                f"Reading live PCB_Trace / work_order_entry → writing {TEST_COLLECTION} only. "
                f"Prod daily_oee_report unchanged. business_day={business_day}"
            )
        )

        result = run_daywise_oee_test(business_day=business_day, plant_codes=plants)
        self.stdout.write(self.style.SUCCESS(str(result)))

        if options["preview"]:
            ist = ZoneInfo("Asia/Kolkata")
            plant = plants[0]
            db = get_db_connection_machine(plant)
            business_date = datetime.combine(business_day, dtime(0, 0), tzinfo=ist)
            rows = list(
                db[TEST_COLLECTION].find({"date": business_date, "plant_code": plant})
            )
            self.stdout.write(f"\n{plant}: {len(rows)} machines in {TEST_COLLECTION}")
            for row in rows[:20]:
                self.stdout.write(
                    f"  {row.get('machine')}: OEE={row.get('overall_oee')} "
                    f"parts={row.get('total_parts')} planned={row.get('planned')} "
                    f"actual={row.get('actual')} downtime={row.get('downtime')}"
                )
