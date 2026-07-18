"""Management command to save shiftwise OEE."""

from django.core.management.base import BaseCommand

from core.oeetask import save_shiftwise_oee


class Command(BaseCommand):
    """Run save_shiftwise_oee for a given shift."""

    help = "Save Shiftwise OEE"

    def add_arguments(self, parser):
        parser.add_argument("--shift", type=str, required=True)

    def handle(self, *args, **options):
        shift = options["shift"]
        save_shiftwise_oee.run(shift=shift)
        self.stdout.write(self.style.SUCCESS(f"{shift} OEE saved successfully"))
