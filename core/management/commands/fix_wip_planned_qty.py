"""Backfill WIP planned qty from pre_packing counts."""

from datetime import datetime, timedelta, time

from django.conf import settings
from django.core.management.base import BaseCommand

from core.mongo_connection import get_db_connection_machine


class Command(BaseCommand):
    """Management command to fix WIP planned_qty fields."""

    help = (
        "Backfill PMS_wip_daily.planned_qty using pre_packing count "
        "(8AM-8AM IST naive window), aligned with WIP dashboard."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--start-date",
            type=str,
            required=True,
            help="Start business_date (YYYY-MM-DD)",
        )
        parser.add_argument(
            "--end-date",
            type=str,
            required=True,
            help="End business_date (YYYY-MM-DD)",
        )
        parser.add_argument(
            "--plant-code",
            type=str,
            default="",
            help="Optional plant code. If omitted, all configured plants are processed.",
        )

    def handle(self, *args, **options):
        start_date = datetime.strptime(options["start_date"], "%Y-%m-%d").date()
        end_date = datetime.strptime(options["end_date"], "%Y-%m-%d").date()
        if end_date < start_date:
            self.stdout.write(self.style.ERROR("end-date must be >= start-date"))
            return

        requested_plant = (options.get("plant_code") or "").strip()
        if requested_plant:
            plants = [requested_plant]
        else:
            plants = list(settings.PLANT_CODES)

        total_updates = 0
        current = start_date
        while current <= end_date:
            bdate = current.strftime("%Y-%m-%d")
            shift_start = datetime.combine(current, time(8, 0, 0))
            shift_end = shift_start + timedelta(days=1)

            for plant_code in plants:
                try:
                    db = get_db_connection_machine(plant_code)
                    pre_packing_count = db["pre_packing"].count_documents(
                        {"submitted_at": {"$gte": shift_start, "$lt": shift_end}}
                    )

                    result = db["PMS_wip_daily"].update_one(
                        {"plant_code": plant_code, "business_date": bdate},
                        {
                            "$set": {
                                "planned_qty": pre_packing_count,
                                "planned_qty_fixed_at": datetime.now(),
                            }
                        },
                    )
                    if result.matched_count:
                        total_updates += 1
                        self.stdout.write(
                            self.style.SUCCESS(
                                f"{plant_code} {bdate}: planned_qty={pre_packing_count}"
                            )
                        )
                    else:
                        self.stdout.write(
                            self.style.WARNING(
                                f"{plant_code} {bdate}: no PMS_wip_daily row to update"
                            )
                        )
                except Exception as exc:
                    self.stdout.write(
                        self.style.ERROR(f"{plant_code} {bdate}: failed - {exc}")
                    )

            current += timedelta(days=1)

        self.stdout.write(
            self.style.SUCCESS(f"Completed. Updated rows: {total_updates}")
        )
