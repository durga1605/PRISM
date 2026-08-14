"""Run MTLink collector once (test / manual)."""

from django.core.management.base import BaseCommand

from core.mtlink_collector import collect_mtlink_data


class Command(BaseCommand):
    help = "Collect FANUC MTLink API events into MongoDB mtlink_data"

    def add_arguments(self, parser):
        parser.add_argument(
            "--machine",
            type=str,
            default=None,
            help="Collect one machine only (e.g. M01)",
        )

    def handle(self, *args, **options):
        machine = options.get("machine")
        result = collect_mtlink_data.run(machine=machine)
        self.stdout.write(self.style.SUCCESS(f"Done: {result}"))
