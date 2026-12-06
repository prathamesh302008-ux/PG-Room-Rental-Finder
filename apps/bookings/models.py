
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from datetime import timedelta
import calendar
from decimal import Decimal
from builtins import property as builtin_property


class Booking(models.Model):

    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("TOKEN_PENDING", "Token Pending"),
        ("CONFIRMED", "Confirmed"),
        ("CANCELLED", "Cancelled"),
        ("REJECTED", "Rejected"),
        ("COMPLETED", "Completed"),
        ("EXPIRED", "Expired"),
    ]

    PAYMENT_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("TOKEN_PAID", "Token Paid"),
        ("REFUNDED", "Refunded"),
    ]

    tenant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tenant_bookings",
        verbose_name="customer",
    )

    property = models.ForeignKey(
        "properties.Property",
        on_delete=models.CASCADE,
        related_name="bookings",
        db_constraint=False,
    )

    move_in_date = models.DateField()

    rental_months = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )

    monthly_rent = models.DecimalField(
        max_digits=10,
        decimal_places=2,
    )

    token_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING",
    )

    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default="PENDING",
    )

    cancellation_reason = models.TextField(blank=True)
    refund_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )
    refund_status = models.CharField(
        max_length=20,
        choices=[
            ("NOT_APPLICABLE", "Not applicable"),
            ("PENDING", "Pending"),
            ("FORFEITED", "Forfeited"),
            ("PROCESSED", "Processed"),
            ("FAILED", "Failed"),
        ],
        default="NOT_APPLICABLE",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @builtin_property
    def total_rent(self):
        return self.monthly_rent * self.rental_months

    @builtin_property
    def remaining_rent(self):
        return self.total_rent - self.token_amount

    @builtin_property
    def end_date(self):
        month_index = self.move_in_date.month - 1 + self.rental_months
        year = self.move_in_date.year + month_index // 12
        month = month_index % 12 + 1
        day = min(
            self.move_in_date.day,
            calendar.monthrange(year, month)[1],
        )
        return self.move_in_date.replace(year=year, month=month, day=day)

    def cancellation_refund_amount(self, cancelled_at=None):
        cancelled_at = cancelled_at or timezone.now()
        days_until_move_in = (self.move_in_date - timezone.localdate(
            cancelled_at
        )).days
        if days_until_move_in <= 2:
            return self.token_amount * 0

        if cancelled_at - self.created_at <= timedelta(days=2):
            return self.token_amount

        return self.token_amount * Decimal("0.90")

    def __str__(self):
        return f"Booking #{self.pk} - {self.tenant}"

    class Meta:
        ordering = ["-created_at"]


class BookingExtension(models.Model):
    STATUS_CHOICES = [
        ("PENDING", "Payment pending"),
        ("CONFIRMED", "Confirmed"),
        ("CANCELLED", "Cancelled"),
        ("FAILED", "Payment failed"),
    ]

    booking = models.ForeignKey(
        Booking,
        on_delete=models.PROTECT,
        related_name="extensions",
    )
    start_date = models.DateField()
    duration_months = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default="PENDING",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["booking"],
                condition=models.Q(status="PENDING"),
                name="one_pending_extension_per_booking",
            )
        ]
