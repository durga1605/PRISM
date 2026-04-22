from django.core.management.base import BaseCommand

from core.tasks import run_tool_calibration_mail


class Command(BaseCommand):
    help = "Send tool calibration digest mail (due soon/completed/overdue)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--due-within-days",
            type=int,
            default=7,
            help="Due soon threshold in days (default: 7)",
        )
        parser.add_argument(
            "--completed-within-days",
            type=int,
            default=7,
            help="Completed window in days back from today (default: 7)",
        )

    def handle(self, *args, **options):
        result = run_tool_calibration_mail(
            due_within_days=options["due_within_days"],
            completed_within_days=options["completed_within_days"],
        )

        sent = result.get("sent", [])
        failed = result.get("failed", [])

        if sent:
            self.stdout.write(self.style.SUCCESS("Mail sent:"))
            for msg in sent:
                self.stdout.write(self.style.SUCCESS(f"  - {msg}"))

        if failed:
            self.stdout.write(self.style.WARNING("Mail failures/skips:"))
            for msg in failed:
                self.stdout.write(self.style.WARNING(f"  - {msg}"))

        if failed and not sent:
            self.stdout.write(self.style.ERROR("No tool calibration mail sent"))
        else:
            self.stdout.write(self.style.SUCCESS("Tool calibration mail command completed"))
