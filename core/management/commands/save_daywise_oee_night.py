"""Management command to save night-segment daywise OEE."""

from django.core.management.base import BaseCommand

from core.tasks import run_daywise_oee


class Command(BaseCommand):
    """Save night (00:00–07:55 IST) OEE segment and full summary."""

    help = (
        "Save night segment (00:00-07:55 IST) and full 08:00-08:00 summary for the report. "
        "Schedule at 07:55 IST."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            default=None,
            metavar="YYYY-MM-DD",
            help="Business date (default: auto from 08:00 IST cutoff at 07:55).",
        )

    def handle(self, *args, **options):
        business_date = options.get("date")
        run_daywise_oee(
            segments=["night"],
            business_date_override=business_date or None,
        )
        self.stdout.write(
            self.style.SUCCESS("Daywise OEE night segment saved successfully")
        )
