from django.core.management.base import BaseCommand

from core.tasks import run_tool_calibration_completed_mail


class Command(BaseCommand):
    help = "Send weekly completed tool calibration mail digest per plant"

    def handle(self, *args, **options):
        result = run_tool_calibration_completed_mail()
        _report(self, result, label="Completed tool calibration")


def _report(cmd, result, label):
    sent = result.get("sent", [])
    failed = result.get("failed", [])

    if sent:
        cmd.stdout.write(cmd.style.SUCCESS(f"{label} mail sent:"))
        for msg in sent:
            cmd.stdout.write(cmd.style.SUCCESS(f"  - {msg}"))

    if failed:
        cmd.stdout.write(cmd.style.WARNING(f"{label} mail failures/skips:"))
        for msg in failed:
            cmd.stdout.write(cmd.style.WARNING(f"  - {msg}"))

    if failed and not sent:
        cmd.stdout.write(cmd.style.ERROR(f"No {label.lower()} mail sent"))
    else:
        cmd.stdout.write(cmd.style.SUCCESS(f"{label} mail command completed"))
