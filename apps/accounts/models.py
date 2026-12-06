
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


class User(AbstractUser):

    class Role(models.TextChoices):
        CUSTOMER = "TENANT", "Customer"
        OWNER = "OWNER", "Property Owner"

    email = models.EmailField(unique=True)

    phone = models.CharField(
        max_length=15,
        unique=True,
        null=True,
        blank=True
    )

    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.CUSTOMER
    )

    profile_photo = models.ImageField(
        upload_to="profiles/",
        null=True,
        blank=True
    )

    is_phone_verified = models.BooleanField(default=False)
    is_email_verified = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role"],
                condition=Q(role="OWNER"),
                name="only_one_owner_account",
            )
        ]

    def __str__(self):
        return f"{self.username} ({self.role})"

    @property
    def is_owner(self):
        return self.role == self.Role.OWNER

    @property
    def is_tenant(self):
        return self.role == self.Role.CUSTOMER


class VerificationState(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="verification_state",
    )
    phone = models.CharField(max_length=15, blank=True)
    phone_code_digest = models.CharField(max_length=64, blank=True)
    phone_code_created_at = models.DateTimeField(null=True, blank=True)
    phone_code_expires_at = models.DateTimeField(null=True, blank=True)
    phone_last_sent_at = models.DateTimeField(null=True, blank=True)
    phone_window_started_at = models.DateTimeField(null=True, blank=True)
    phone_sends_in_window = models.PositiveSmallIntegerField(default=0)
    phone_attempts = models.PositiveSmallIntegerField(default=0)
    email_last_sent_at = models.DateTimeField(null=True, blank=True)
    email_window_started_at = models.DateTimeField(null=True, blank=True)
    email_sends_in_window = models.PositiveSmallIntegerField(default=0)
