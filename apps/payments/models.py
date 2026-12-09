
from django.conf import settings
from django.db import models
from django.db.models import Q


class Payment(models.Model):

    PAYMENT_TYPES = [
        ("BOOKING_TOKEN", "Booking Token"),
        ("BOOKING_EXTENSION", "Booking Extension"),
        ("PREMIUM_SUBSCRIPTION", "Premium Subscription"),
        ("MONTHLY_RENT", "Monthly Rent"),
        ("REFUND", "Refund"),
    ]

    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("SUCCESS", "Success"),
        ("FAILED", "Failed"),
        ("REFUNDED", "Refunded"),
    ]

    booking = models.ForeignKey(
        "bookings.Booking",
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
    )

    extension = models.ForeignKey(
        "bookings.BookingExtension",
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
    )

    subscription = models.ForeignKey(
        "subscriptions.OwnerSubscription",
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
    )

    rent_invoice = models.ForeignKey(
        "rent.RentInvoice",
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payments"
    )

    payment_type = models.CharField(
        max_length=20,
        choices=PAYMENT_TYPES,
        default="BOOKING_TOKEN"
    )

    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="PENDING"
    )

    gateway_name = models.CharField(max_length=50, blank=True)
    gateway_order_id = models.CharField(max_length=150, blank=True)
    gateway_payment_id = models.CharField(max_length=150, blank=True)
    gateway_signature = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Payment #{self.pk} - {self.amount}"

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["booking", "payment_type"],
                condition=Q(status="PENDING") & ~Q(payment_type="MONTHLY_RENT"),
                name="one_pending_payment_per_booking_type",
            ),
            models.UniqueConstraint(
                fields=["extension"],
                condition=Q(status="PENDING", extension__isnull=False),
                name="one_pending_payment_per_extension",
            ),
            models.UniqueConstraint(
                fields=["subscription"],
                condition=Q(status="PENDING", subscription__isnull=False),
                name="one_pending_payment_per_subscription",
            ),
            models.UniqueConstraint(
                fields=["rent_invoice"],
                condition=Q(status="PENDING", rent_invoice__isnull=False),
                name="one_pending_payment_per_rent_invoice",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        payment_type="MONTHLY_RENT",
                        rent_invoice__isnull=False,
                        booking__isnull=False,
                        extension__isnull=True,
                        subscription__isnull=True,
                    )
                    | (
                        ~Q(payment_type="MONTHLY_RENT")
                        & Q(rent_invoice__isnull=True)
                    )
                ),
                name="monthly_rent_payment_has_invoice",
            ),
            models.UniqueConstraint(
                fields=["gateway_order_id"],
                condition=~Q(gateway_order_id=""),
                name="unique_nonempty_gateway_order_id",
            ),
        ]


class Refund(models.Model):
    STATUS_CHOICES = [
        ("PENDING", "Pending submission"),
        ("PROCESSING", "Processing"),
        ("PROCESSED", "Processed"),
        ("FAILED", "Failed"),
        ("RECONCILIATION", "Needs gateway reconciliation"),
    ]

    original_payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="refunds",
    )
    booking = models.ForeignKey(
        "bookings.Booking",
        on_delete=models.PROTECT,
        related_name="refunds",
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reason = models.TextField()
    idempotency_key = models.CharField(max_length=100, unique=True)
    gateway_refund_id = models.CharField(
        max_length=150,
        blank=True,
        null=True,
        unique=True,
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="PENDING")
    requested_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    error_message = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-requested_at"]


class WebhookEvent(models.Model):
    STATUS_CHOICES = [
        ("RECEIVED", "Received"),
        ("PROCESSING", "Processing"),
        ("PROCESSED", "Processed"),
        ("FAILED", "Failed"),
    ]

    event_id = models.CharField(max_length=150, unique=True)
    event_type = models.CharField(max_length=100)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="RECEIVED")
    attempts = models.PositiveIntegerField(default=0)
    error_message = models.CharField(max_length=500, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]
