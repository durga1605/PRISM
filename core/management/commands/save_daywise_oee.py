"""Package/module `core.management.commands.save_daywise_oee`."""
from django.core.management.base import BaseCommand
from core.tasks import run_daywise_oee


class Command(BaseCommand):
    """Django management command."""
    help = "Save Daywise OEE"

    def handle(self, *args, **kwargs):
        """Execute the management command."""
        run_daywise_oee()
        self.stdout.write(self.style.SUCCESS("Daywise OEE saved successfully"))
