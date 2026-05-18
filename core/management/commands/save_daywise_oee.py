from django.core.management.base import BaseCommand

from core.tasks import run_daywise_oee


class Command(BaseCommand):
    help = (
        "Save daywise OEE day segment (08:00-23:55 IST). "
        "Schedule via crontab at 23:55 IST."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            default=None,
            metavar="YYYY-MM-DD",
            help="Business date (default: auto from calendar day at 23:55).",
        )

    def handle(self, *args, **options):
        business_date = options.get("date")
        run_daywise_oee(
            segments=["day"],
            business_date_override=business_date or None,
        )
        self.stdout.write(
            self.style.SUCCESS("Daywise OEE day segment saved successfully")
        )
