import os

from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q


class Command(BaseCommand):
    help = "Create the single platform Admin from secure environment credentials."

    def handle(self, *args, **options):
        credentials = {
            "PLATFORM_ADMIN_USERNAME": os.environ.get(
                "PLATFORM_ADMIN_USERNAME", ""
            ).strip(),
            "PLATFORM_ADMIN_EMAIL": os.environ.get(
                "PLATFORM_ADMIN_EMAIL", ""
            ).strip().lower(),
            "PLATFORM_ADMIN_PASSWORD": os.environ.get(
                "PLATFORM_ADMIN_PASSWORD", ""
            ),
        }
        missing = [key for key, value in credentials.items() if not value]
        if missing:
            raise CommandError(
                "Set these environment variables before provisioning Admin: "
                + ", ".join(missing)
            )

        User = get_user_model()
        username = credentials["PLATFORM_ADMIN_USERNAME"]
        email = credentials["PLATFORM_ADMIN_EMAIL"]
        password = credentials["PLATFORM_ADMIN_PASSWORD"]

        staff_users = User.objects.filter(is_staff=True)
        if staff_users.exists():
            existing_admin = staff_users.filter(
                username__iexact=username,
                email__iexact=email,
                is_superuser=True,
            ).first()
            if staff_users.count() == 1 and existing_admin:
                if existing_admin.role != User.Role.ADMIN:
                    existing_admin.role = User.Role.ADMIN
                    existing_admin.save(update_fields=["role"])
                self.stdout.write(
                    self.style.SUCCESS("The configured platform Admin already exists.")
                )
                return
            raise CommandError(
                "A different staff account already exists. Refusing to create "
                "a second platform Admin."
            )

        if User.objects.filter(
            Q(username__iexact=username) | Q(email__iexact=email)
        ).exists():
            raise CommandError(
                "The configured Admin username or email belongs to another account."
            )

        candidate = User(username=username, email=email)
        try:
            User._meta.get_field("username").clean(username, None)
            User._meta.get_field("email").clean(email, None)
            password_validation.validate_password(password, candidate)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error

        try:
            with transaction.atomic():
                user = User.objects.create_superuser(
                    username=username,
                    email=email,
                    password=password,
                    role=User.Role.ADMIN,
                )
        except IntegrityError as error:
            raise CommandError(
                "The platform Admin could not be created because the account "
                "or Admin role already exists."
            ) from error

        self.stdout.write(
            self.style.SUCCESS(
                f"Created the platform Admin account for {user.email}."
            )
        )
