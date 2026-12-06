from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.properties.models import Property
from apps.subscriptions.models import OwnerSubscription, SubscriptionPlan


User = get_user_model()


class PremiumExpiryTests(TestCase):
    def test_expired_premium_is_downgraded_and_unapproved_is_not_featured(self):
        owner = User.objects.create_user(
            username="premium-owner",
            email="premium-owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
        )
        approved = Property.objects.create(
            owner=owner,
            title="Featured listing",
            slug="premium-expiry-approved",
            description="Approved listing.",
            property_type="SINGLE",
            monthly_rent=Decimal("8000.00"),
            token_amount=Decimal("500.00"),
            address="Main Road",
            city="Pune",
            pincode="411001",
            approval_status="APPROVED",
            is_featured=True,
        )
        pending = Property.objects.create(
            owner=owner,
            title="Pending listing",
            slug="premium-expiry-pending",
            description="Pending listing.",
            property_type="DOUBLE",
            monthly_rent=Decimal("9000.00"),
            token_amount=Decimal("500.00"),
            address="Another Road",
            city="Pune",
            pincode="411002",
            approval_status="PENDING",
            is_featured=True,
        )
        plan = SubscriptionPlan.objects.create(
            name="Premium 30 Days",
            price=Decimal("250.00"),
            duration_days=30,
            property_limit=1,
            is_premium=True,
        )
        now = timezone.now()
        subscription = OwnerSubscription.objects.create(
            owner=owner,
            plan=plan,
            start_date=now - timedelta(days=31),
            end_date=now - timedelta(days=1),
            status="ACTIVE",
        )

        call_command("expire_premium_listings")

        subscription.refresh_from_db()
        approved.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(subscription.status, "EXPIRED")
        self.assertFalse(approved.is_featured)
        self.assertFalse(pending.is_featured)
