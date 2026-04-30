from django.core.management.base import BaseCommand
from core.test_mail import SaveData


class Command(BaseCommand):
    help = "Run MongoDB insert manually"

    def handle(self, *args, **kwargs):
        SaveData()
        self.stdout.write(self.style.SUCCESS("Data inserted successfully"))
