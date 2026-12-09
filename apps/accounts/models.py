
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


class User(AbstractUser):

    class Role(models.TextChoices):
        CUSTOMER = "TENANT", "Customer"
        OWNER = "OWNER", "Property Owner"
        ADMIN = "ADMIN", "Admin"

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

    is_email_verified = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role"],
                condition=Q(role="OWNER"),
                name="only_one_owner_account",
            ),
            models.UniqueConstraint(
                fields=["role"],
                condition=Q(role="ADMIN"),
                name="only_one_admin_account",
            ),
        ]

    def __str__(self):
        return f"{self.username} ({self.role})"

    def get_role_display(self):
        if self.is_staff or self.is_superuser:
            return self.Role.ADMIN.label
        return dict(self.Role.choices).get(self.role, self.role)

    @property
    def is_owner(self):
        return self.role == self.Role.OWNER

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN or self.is_staff or self.is_superuser

    @property
    def is_tenant(self):
        return self.role == self.Role.CUSTOMER


class VerificationState(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="verification_state",
    )
    email_last_sent_at = models.DateTimeField(null=True, blank=True)
    email_window_started_at = models.DateTimeField(null=True, blank=True)
    email_sends_in_window = models.PositiveSmallIntegerField(default=0)
    email_otp_digest = models.CharField(max_length=64, blank=True)
    email_verification_address = models.EmailField(blank=True)
    email_verification_expires_at = models.DateTimeField(null=True, blank=True)
    email_otp_attempts = models.PositiveSmallIntegerField(default=0)
    pending_email_change = models.EmailField(blank=True)
    password_reset_challenge_digest = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
    )
    password_reset_otp_digest = models.CharField(max_length=64, blank=True)
    password_reset_expires_at = models.DateTimeField(null=True, blank=True)
    password_reset_attempts = models.PositiveSmallIntegerField(default=0)
    password_reset_last_sent_at = models.DateTimeField(null=True, blank=True)
    password_reset_window_started_at = models.DateTimeField(null=True, blank=True)
    password_reset_sends_in_window = models.PositiveSmallIntegerField(default=0)
    password_reset_session_digest = models.CharField(max_length=64, blank=True)
    password_reset_session_expires_at = models.DateTimeField(
        null=True,
        blank=True,
    )


class LoginOTPState(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="login_otp_state",
    )
    challenge_digest = models.CharField(max_length=64, blank=True, db_index=True)
    otp_digest = models.CharField(max_length=64, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    window_started_at = models.DateTimeField(null=True, blank=True)
    sends_in_window = models.PositiveSmallIntegerField(default=0)
