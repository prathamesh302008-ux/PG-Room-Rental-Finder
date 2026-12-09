from django.core.management.base import BaseCommand, CommandError

from apps.rent.services import send_due_rent_reminders


class Command(BaseCommand):
    help = "Send idempotent email reminders for monthly rent invoices."

    def add_arguments(self, parser):
        parser.add_argument(
            "--window-days",
            type=int,
            default=3,
            help="Include invoices due within this many days (default: 3).",
        )

    def handle(self, *args, **options):
        window_days = options["window_days"]
        if window_days < 0 or window_days > 30:
            raise CommandError("--window-days must be between 0 and 30.")
        result = send_due_rent_reminders(window_days=window_days)
        self.stdout.write(
            self.style.SUCCESS(
                "Rent reminders: "
                f"{result['sent']} sent, "
                f"{result['failed']} failed, "
                f"{result['skipped']} skipped."
            )
        )
