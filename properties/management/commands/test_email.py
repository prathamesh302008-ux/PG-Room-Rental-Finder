from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Send one safe test email using the configured Django email backend.'

    def add_arguments(self, parser):
        parser.add_argument('--to', required=True, help='Recipient email address.')
        parser.add_argument('--subject', default='PG Finder email configuration test')
        parser.add_argument('--message', default='This is a test message from PG Room Rental Finder.')

    def handle(self, *args, **options):
        recipient = options['to']
        self.stdout.write(f'Email backend: {settings.EMAIL_BACKEND}')
        try:
            sent = send_mail(
                options['subject'],
                options['message'],
                settings.DEFAULT_FROM_EMAIL,
                [recipient],
                fail_silently=False,
            )
        except Exception as exc:
            raise CommandError(f'Email backend failed: {exc}') from exc

        if sent != 1:
            raise CommandError('The email backend did not accept the test message.')
        self.stdout.write(self.style.SUCCESS(
            'The configured backend accepted the test message. '
            'Acceptance is not proof of final inbox delivery.'
        ))
