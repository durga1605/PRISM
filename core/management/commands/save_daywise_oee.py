from django.core.management.base import BaseCommand
from core.tasks import run_daywise_oee


class Command(BaseCommand):
    help = "Save Daywise OEE"

    def handle(self, *args, **kwargs):
        run_daywise_oee()
        self.stdout.write(self.style.SUCCESS("Daywise OEE saved successfully"))
