from django.core.management.base import BaseCommand
from core.tasks import run_wip_daily


class Command(BaseCommand):
    help = "Save WIP daily dashboard data"

    def handle(self, *args, **kwargs):
        result = run_wip_daily()
        self.stdout.write(self.style.SUCCESS(result))
