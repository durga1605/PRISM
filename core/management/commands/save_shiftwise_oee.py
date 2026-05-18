from django.core.management.base import BaseCommand
from core import oeetask


class Command(BaseCommand):
    help = 'Save Shiftwise OEE. Use --shift "Shift 2" to save second shift.'

    def add_arguments(self, parser):
        parser.add_argument("--shift", type=str, help='Shift name (e.g. "Shift 2")')

    def handle(self, *args, **options):
        shift = options.get("shift")
        self.stdout.write(f"Running save_shiftwise_oee for shift={shift}")
        try:
            # Call the Celery task handler synchronously (.run). First arg is task self (None here).
            oeetask.save_shiftwise_oee.run(None, shift)
            self.stdout.write(self.style.SUCCESS("Shiftwise OEE saved successfully"))
        except Exception as e:
            self.stderr.write(f"Failed to save shiftwise OEE: {e}")
            raise
