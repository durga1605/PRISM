"""Management command to test daywise OEE split into test collection."""

from datetime import datetime
from datetime import time as dtime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand

from core.mongo_connection import get_db_connection_machine
from core.oee_daywise_test import (TEST_COLLECTION, get_daywise_business_day,
                                   merge_daywise_oee_records,
                                   run_daywise_oee_test)


class Command(BaseCommand):
    """Run day/night OEE split tests without touching production."""

    help = (
        "Test daywise OEE split (day 08:00-23:56 + night 00:00-08:00) into "
        f"{TEST_COLLECTION} only — never touches daily_oee_report."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dummy",
            action="store_true",
            help="Insert dashboard-style dummy segment docs (default).",
        )
        parser.add_argument(
            "--live",
            action="store_true",
            help="Run real OEE calc per segment into test collection.",
        )
        parser.add_argument(
            "--date",
            type=str,
            help="Business date YYYY-MM-DD (default: current business day).",
        )
        parser.add_argument(
            "--plant",
            type=str,
            help="Plant code for dummy seed (default: first PLANT_CODES).",
        )
        parser.add_argument(
            "--preview",
            action="store_true",
            help="Print merged rows after save (reads test collection only).",
        )

    def handle(self, *args, **options):
        use_dummy = not options["live"] or options["dummy"]
        business_day = options.get("date")
        if business_day:
            business_day = datetime.strptime(business_day, "%Y-%m-%d").date()
        else:
            business_day = get_daywise_business_day()

        plant = options.get("plant") or settings.PLANT_CODES[0]
        mode = "dummy" if use_dummy else "live"

        self.stdout.write(
            self.style.WARNING(
                f"Test mode={mode} collection={TEST_COLLECTION} business_day={business_day} "
                f"(daily_oee_report NOT modified)"
            )
        )

        result = run_daywise_oee_test(
            dummy=use_dummy,
            business_day=business_day,
            plant_code=plant if use_dummy else None,
            plant_codes=None if use_dummy else [plant],
        )
        self.stdout.write(self.style.SUCCESS(str(result)))

        if options["preview"]:
            db = get_db_connection_machine(plant)
            ist = ZoneInfo("Asia/Kolkata")
            business_date = datetime.combine(business_day, dtime(0, 0), tzinfo=ist)
            raw = list(db[TEST_COLLECTION].find({"date": business_date}))
            merged = merge_daywise_oee_records(raw)
            self.stdout.write(f"Raw segment rows: {len(raw)} → merged: {len(merged)}")
            for row in merged[:15]:
                self.stdout.write(
                    f"  {row.get('machine')}: OEE={row.get('overall_oee')} "
                    f"parts={row.get('total_parts')} planned={row.get('planned')} "
                    f"actual={row.get('actual')}"
                )
