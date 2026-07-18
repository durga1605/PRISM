"""Management command to save daywise OEE."""

from django.core.management.base import BaseCommand

from core.tasks import run_daywise_oee


class Command(BaseCommand):
    """Save day and optional night OEE segments for a business day."""

    help = (
        "Save daywise OEE: day segment (08:00-23:55) and full 08:00-08:00 summary "
        "for the daily report (matches machine dashboard). "
        "With --date, also saves the night segment for a complete business day."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            default=None,
            metavar="YYYY-MM-DD",
            help="Business date for backfill (saves day + night + full). "
            "Omit for tonight's 23:55 run (day + full snapshot).",
        )

    def handle(self, *args, **options):
        business_date = options.get("date")
        segments = ["day", "night"] if business_date else ["day"]
        run_daywise_oee(
            segments=segments,
            business_date_override=business_date or None,
        )
        self.stdout.write(
            self.style.SUCCESS(
                "Daywise OEE saved (full 08:00-08:00 summary for daily report)"
            )
        )
