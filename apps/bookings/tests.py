from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from unittest.mock import patch

from apps.bookings.models import Booking
from apps.bookings.services import (
    BookingOperationError,
    cancel_extension,
    complete_booking_for_owner,
    create_extension,
)
from apps.payments.models import Payment, Refund
from apps.properties.models import Property


User = get_user_model()


class CancellationPolicyTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="customer",
            email="customer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        self.property = Property.objects.create(
            owner=self.owner,
            title="Central PG",
            description="A property for testing cancellation.",
            property_type="DOUBLE",
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            address="Main Road",
            city="Pune",
            pincode="411001",
            total_beds=2,
            available_beds=1,
            approval_status="APPROVED",
        )
        self.booking = Booking.objects.create(
            tenant=self.customer,
            property=self.property,
            move_in_date=timezone.localdate() + timedelta(days=10),
            rental_months=1,
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )

    def test_immediate_cancellation_refunds_full_token(self):
        self.assertEqual(
            self.booking.cancellation_refund_amount(),
            Decimal("500.00"),
        )

    def test_cancellation_after_two_days_deducts_ten_percent(self):
        cancelled_at = timezone.now()
        self.booking.created_at = cancelled_at - timedelta(days=3)

        self.assertEqual(
            self.booking.cancellation_refund_amount(cancelled_at),
            Decimal("450.0000"),
        )

    def test_cancellation_one_or_two_days_before_move_in_forfeits_token(self):
        cancelled_at = timezone.now()
        self.booking.created_at = cancelled_at - timedelta(days=3)
        self.booking.move_in_date = timezone.localdate(cancelled_at) + timedelta(days=2)

        self.assertEqual(
            self.booking.cancellation_refund_amount(cancelled_at),
            Decimal("0"),
        )

    @patch("apps.bookings.services.submit_refund")
    def test_cancellation_records_refund_and_releases_bed(self, submit_refund):
        Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="SUCCESS",
            gateway_name="Razorpay",
            gateway_payment_id="pay_captured",
        )
        self.client.force_login(self.customer)
        response = self.client.post(
            f"/bookings/{self.booking.pk}/cancel/",
            {"cancellation_reason": "Plans changed."},
        )

        self.assertEqual(response.status_code, 302)
        self.booking.refresh_from_db()
        self.property.refresh_from_db()
        self.assertEqual(self.booking.status, "CANCELLED")
        self.assertEqual(self.booking.refund_amount, Decimal("500.00"))
        self.assertEqual(self.booking.refund_status, "PENDING")
        self.assertEqual(self.property.available_beds, 2)
        refund = Refund.objects.get(booking=self.booking)
        self.assertEqual(refund.amount, Decimal("500.00"))
        self.assertEqual(refund.status, "PENDING")
        submit_refund.assert_called_once_with(refund.pk)


class BookingExtensionTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="extension-customer",
            email="extension-customer@example.com",
            password="StrongPassword123!",
        )
        self.owner = User.objects.create_user(
            username="extension-owner",
            email="extension-owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        self.property = Property.objects.create(
            owner=self.owner,
            title="Extension PG",
            slug="extension-pg",
            description="A property for extension tests.",
            property_type="SINGLE",
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            address="Main Road",
            city="Pune",
            pincode="411001",
            total_beds=1,
            available_beds=0,
            is_available=False,
            approval_status="APPROVED",
        )
        self.booking = Booking.objects.create(
            tenant=self.customer,
            property=self.property,
            move_in_date=timezone.localdate(),
            rental_months=1,
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )

    def test_extension_is_payment_pending_without_changing_booking_term(self):
        extension = create_extension(
            self.booking.pk,
            self.customer,
            1,
        )

        self.booking.refresh_from_db()
        self.assertEqual(extension.status, "PENDING")
        self.assertEqual(extension.start_date, self.booking.end_date)
        self.assertEqual(self.booking.rental_months, 1)

    def test_extension_is_rejected_when_all_beds_are_reserved_for_period(self):
        other_customer = User.objects.create_user(
            username="overlap-customer",
            email="overlap-customer@example.com",
            password="StrongPassword123!",
        )
        Booking.objects.create(
            tenant=other_customer,
            property=self.property,
            move_in_date=self.booking.end_date,
            rental_months=1,
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )

        with self.assertRaisesMessage(BookingOperationError, "overlaps"):
            create_extension(self.booking.pk, self.customer, 1)

    def test_customer_can_cancel_unpaid_extension_and_create_another(self):
        extension = create_extension(self.booking.pk, self.customer, 1)

        cancelled = cancel_extension(extension.pk, self.customer)
        next_extension = create_extension(self.booking.pk, self.customer, 1)

        self.assertEqual(cancelled.status, "CANCELLED")
        self.assertEqual(next_extension.status, "PENDING")


class BookingCompletionTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="completion-customer",
            email="completion-customer@example.com",
            password="StrongPassword123!",
        )
        self.owner = User.objects.create_user(
            username="completion-owner",
            email="completion-owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
        )
        self.property = Property.objects.create(
            owner=self.owner,
            title="Completed Stay PG",
            slug="completed-stay-pg",
            description="A property for completion tests.",
            property_type="SINGLE",
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            address="Main Road",
            city="Pune",
            pincode="411001",
            total_beds=1,
            available_beds=0,
            is_available=False,
            approval_status="APPROVED",
        )
        self.booking = Booking.objects.create(
            tenant=self.customer,
            property=self.property,
            move_in_date=timezone.localdate() - timedelta(days=40),
            rental_months=1,
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )

    def test_owner_completes_ended_booking_and_releases_bed(self):
        booking = complete_booking_for_owner(self.booking.pk, self.owner)

        self.property.refresh_from_db()
        self.assertEqual(booking.status, "COMPLETED")
        self.assertEqual(self.property.available_beds, 1)
        self.assertTrue(self.property.is_available)
        self.assertTrue(
            self.customer.notifications.filter(
                title="Booking completed"
            ).exists()
        )

    def test_owner_cannot_complete_future_booking_and_customer_cannot_complete(self):
        self.booking.move_in_date = timezone.localdate()
        self.booking.save(update_fields=["move_in_date"])

        with self.assertRaisesMessage(BookingOperationError, "after its stay ends"):
            complete_booking_for_owner(self.booking.pk, self.owner)
        with self.assertRaisesMessage(BookingOperationError, "Booking not found"):
            complete_booking_for_owner(self.booking.pk, self.customer)

        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "CONFIRMED")
