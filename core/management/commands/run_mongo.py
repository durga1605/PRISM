"""Package/module `core.management.commands.run_mongo`."""
from django.core.management.base import BaseCommand
from core.test_mail import SaveData


class Command(BaseCommand):
    """Django management command."""
    help = "Run MongoDB insert manually"

    def handle(self, *args, **kwargs):
        """Execute the management command."""
        SaveData()
        self.stdout.write(self.style.SUCCESS("Data inserted successfully"))
