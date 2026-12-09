from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class RentInvoice(models.Model):
    class Status(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PAID = "PAID", "Paid"
        VOID = "VOID", "Void"

    class PaymentMethod(models.TextChoices):
        RAZORPAY = "RAZORPAY", "Razorpay"
        OFFLINE = "OFFLINE", "Offline"

    booking = models.ForeignKey(
        "bookings.Booking",
        on_delete=models.PROTECT,
        related_name="rent_invoices",
    )
    period_start = models.DateField()
    period_end = models.DateField()
    due_date = models.DateField()
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(1)],
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.UNPAID,
    )
    paid_at = models.DateTimeField(null=True, blank=True)
    payment_method = models.CharField(
        max_length=10,
        choices=PaymentMethod.choices,
        blank=True,
    )
    offline_reference = models.CharField(max_length=100, blank=True)
    offline_notes = models.CharField(max_length=500, blank=True)
    offline_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="confirmed_rent_payments",
    )
    offline_confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_date", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["booking", "period_start"],
                name="one_rent_invoice_per_booking_period",
            ),
            models.CheckConstraint(
                condition=models.Q(period_end__gt=models.F("period_start")),
                name="rent_invoice_period_is_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="rent_invoice_amount_is_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "due_date"],
                name="rent_status_due_idx",
            ),
        ]

    @property
    def is_overdue(self):
        return (
            self.status == self.Status.UNPAID
            and self.due_date < timezone.localdate()
        )

    def __str__(self):
        return f"Rent invoice #{self.pk} for booking #{self.booking_id}"


class RentReminder(models.Model):
    class Channel(models.TextChoices):
        EMAIL = "EMAIL", "Email"

    class Status(models.TextChoices):
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"

    invoice = models.ForeignKey(
        RentInvoice,
        on_delete=models.CASCADE,
        related_name="reminders",
    )
    channel = models.CharField(max_length=5, choices=Channel.choices)
    reminder_date = models.DateField()
    status = models.CharField(max_length=6, choices=Status.choices)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    error_message = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-reminder_date", "channel"]
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "channel", "reminder_date"],
                name="one_rent_reminder_channel_per_day",
            )
        ]

    def __str__(self):
        return f"{self.channel} reminder for rent invoice #{self.invoice_id}"
