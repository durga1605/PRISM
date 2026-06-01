"""Package/module `core.management.commands.send_tool_calibration_due_soon_mail`."""
from django.core.management.base import BaseCommand

from core.tasks import run_tool_calibration_due_soon_mail


class Command(BaseCommand):
    """Django management command."""
    help = "Send due-soon tool calibration mail digest per plant"

    def add_arguments(self, parser):
        """Add Arguments for this object."""
        parser.add_argument(
            "--due-within-days",
            type=int,
            default=7,
            help="Due soon threshold in days (default: 7)",
        )

    def handle(self, *args, **options):
        """Execute the management command."""
        result = run_tool_calibration_due_soon_mail(
            due_within_days=options["due_within_days"]
        )
        _report(self, result, label="Due soon tool calibration")


def _report(cmd, result, label):
    """Report."""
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
