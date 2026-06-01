"""Package/module `core.management.commands.send_report_mail`."""
from django.core.management.base import BaseCommand

from core.tasks import REPORT_CATEGORY_TITLES, run_all_report_mails


class Command(BaseCommand):
    """Django management command."""
    help = "Send configured report category mails (single category or all)"

    def add_arguments(self, parser):
        """Add Arguments for this object."""
        parser.add_argument(
            "--category",
            type=str,
            default="all",
            help=(
                "Report category key (e.g. report_workorder) or 'all'. "
                f"Allowed: {', '.join(sorted(REPORT_CATEGORY_TITLES.keys()))}"
            ),
        )

    def handle(self, *args, **options):
        """Execute the management command."""
        category = (options.get("category") or "all").strip()
        if category == "all":
            selected = list(REPORT_CATEGORY_TITLES.keys())
        else:
            if category not in REPORT_CATEGORY_TITLES:
                self.stdout.write(self.style.ERROR(f"Invalid category: {category}"))
                self.stdout.write(
                    self.style.WARNING(
                        f"Use one of: {', '.join(sorted(REPORT_CATEGORY_TITLES.keys()))}"
                    )
                )
                return
            selected = [category]

        result = run_all_report_mails(categories=selected)
        sent = result.get("sent", [])
        failed = result.get("failed", [])

        if sent:
            self.stdout.write(self.style.SUCCESS("Report mails sent:"))
            for msg in sent:
                self.stdout.write(self.style.SUCCESS(f"  - {msg}"))

        if failed:
            self.stdout.write(self.style.WARNING("Report mail failures/skips:"))
            for msg in failed:
                self.stdout.write(self.style.WARNING(f"  - {msg}"))

        if failed and not sent:
            self.stdout.write(self.style.ERROR("No report mails sent"))
        else:
            self.stdout.write(self.style.SUCCESS("Report mail command completed"))
