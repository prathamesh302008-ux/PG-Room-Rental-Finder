
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError


class SubscriptionPlan(models.Model):

    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    duration_days = models.PositiveIntegerField(default=30)
    property_limit = models.PositiveIntegerField(default=1)
    is_premium = models.BooleanField(default=False)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    def clean(self):
        if self.duration_days not in {30, 60, 90}:
            raise ValidationError(
                {"duration_days": "Premium plans must last 30, 60, or 90 days."}
            )
        if self.price < 0:
            raise ValidationError({"price": "Plan price cannot be negative."})


class OwnerSubscription(models.Model):

    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("ACTIVE", "Active"),
        ("EXPIRED", "Expired"),
        ("CANCELLED", "Cancelled"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="subscriptions"
    )

    plan = models.ForeignKey(
        SubscriptionPlan,
        on_delete=models.PROTECT,
        related_name="subscriptions"
    )

    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(null=True, blank=True)

    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="PENDING"
    )

    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def is_active(self):
        return (
            self.status == "ACTIVE"
            and self.start_date is not None
            and self.start_date <= timezone.now()
            and self.end_date is not None
            and self.end_date > timezone.now()
        )

    def __str__(self):
        return f"{self.owner.username} - {self.plan.name}"

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "plan"],
                condition=models.Q(status="PENDING"),
                name="one_pending_owner_subscription_plan",
            )
        ]
