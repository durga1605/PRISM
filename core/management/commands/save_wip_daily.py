"""Package/module `core.management.commands.save_wip_daily`."""
from django.core.management.base import BaseCommand

from core.tasks import run_wip_daily


class Command(BaseCommand):
    """Django management command."""
    help = "Save WIP daily dashboard data (same logic as Celery task core.tasks.save_wip_daily)."

    def add_arguments(self, parser):
        """Add Arguments for this object."""
        parser.add_argument(
            "--date",
            type=str,
            default=None,
            metavar="YYYY-MM-DD",
            help="Business date to save (default: auto from Asia/Kolkata 8 AM cutoff).",
        )

    def handle(self, *args, **options):
        """Execute the management command."""
        business_date = options.get("date")
        result = run_wip_daily(business_date_override=business_date or None)
        self.stdout.write(self.style.SUCCESS(result))
