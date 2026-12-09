from datetime import date, timedelta
from decimal import Decimal
import hashlib
import hmac
import json
import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Booking
from apps.bookings.services import cancel_booking, create_extension
from apps.payments.models import Payment, Refund
from apps.payments.services import apply_captured_payment, apply_payment_failure
from apps.properties.models import Property

from .models import RentInvoice, RentReminder
from .services import (
    RentOperationError,
    confirm_offline_rent_payment,
    ensure_booking_rent_invoices,
    send_due_rent_reminders,
)


User = get_user_model()


class RentWorkflowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="rent-customer",
            email="rent-customer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.owner = User.objects.create_user(
            username="rent-owner",
            email="rent-owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        self.other_owner = User.objects.create_user(
            username="other-rent-owner",
            email="other-rent-owner@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.property = Property.objects.create(
            owner=self.owner,
            title="Monthly Rent PG",
            slug="monthly-rent-pg",
            description="Rent workflow fixture.",
            property_type="SINGLE",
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
            move_in_date=timezone.localdate() + timedelta(days=5),
            rental_months=3,
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            status="TOKEN_PENDING",
            payment_status="PENDING",
        )
        self.token_payment = Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="PENDING",
            gateway_order_id="order-rent-token",
        )

    def capture_token(self):
        return apply_captured_payment(
            self.token_payment.pk,
            {
                "id": "pay-rent-token",
                "order_id": self.token_payment.gateway_order_id,
                "amount": 50000,
                "currency": "INR",
                "status": "captured",
            },
        )

    def test_verified_booking_token_creates_separate_idempotent_monthly_invoices(self):
        self.capture_token()
        self.capture_token()

        invoices = list(
            RentInvoice.objects.filter(booking=self.booking).order_by("due_date")
        )
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "CONFIRMED")
        self.assertEqual(len(invoices), 3)
        self.assertEqual(
            [invoice.amount for invoice in invoices],
            [Decimal("10000.00")] * 3,
        )
        self.assertEqual(self.token_payment.amount, Decimal("500.00"))
        self.assertTrue(
            all(invoice.status == RentInvoice.Status.UNPAID for invoice in invoices)
        )

    def test_legacy_pending_booking_confirms_after_payment_and_gets_rent_invoices(self):
        self.booking.status = "PENDING"
        self.booking.save(update_fields=["status"])

        self.capture_token()

        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "CONFIRMED")
        self.assertEqual(
            RentInvoice.objects.filter(booking=self.booking).count(),
            self.booking.rental_months,
        )

    def test_invoice_schedule_handles_end_of_month_dates(self):
        self.booking.move_in_date = date(2027, 1, 31)
        self.booking.rental_months = 2
        self.booking.save(update_fields=["move_in_date", "rental_months"])

        self.capture_token()

        periods = list(
            RentInvoice.objects.filter(booking=self.booking)
            .order_by("period_start")
            .values_list("period_start", "period_end")
        )
        self.assertEqual(
            periods,
            [
                (
                    date(2027, 1, 31),
                    date(2027, 2, 28),
                ),
                (
                    date(2027, 2, 28),
                    date(2027, 3, 31),
                ),
            ],
        )

    def test_paid_extension_does_not_create_a_duplicate_rent_invoice(self):
        self.capture_token()
        extension = create_extension(
            self.booking.pk,
            self.customer,
            1,
        )
        payment = Payment.objects.create(
            booking=self.booking,
            extension=extension,
            user=self.customer,
            payment_type="BOOKING_EXTENSION",
            amount=extension.amount,
            status="PENDING",
            gateway_order_id="order-rent-extension",
        )

        apply_captured_payment(
            payment.pk,
            {
                "id": "pay-rent-extension",
                "order_id": payment.gateway_order_id,
                "amount": 1000000,
                "currency": "INR",
                "status": "captured",
            },
        )

        extension.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(
            RentInvoice.objects.filter(booking=self.booking).count(),
            3,
        )
        self.assertFalse(
            RentInvoice.objects.filter(
                booking=self.booking,
                period_start=extension.start_date,
            ).exists()
        )
        self.assertEqual(extension.status, "CONFIRMED")
        self.assertEqual(payment.payment_type, "BOOKING_EXTENSION")
        self.assertEqual(payment.status, "SUCCESS")

    def test_monthly_rent_capture_marks_only_its_invoice_paid(self):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        rent_payment = Payment.objects.create(
            booking=self.booking,
            rent_invoice=invoice,
            user=self.customer,
            payment_type="MONTHLY_RENT",
            amount=invoice.amount,
            status="PENDING",
            gateway_order_id="order-monthly-rent",
        )

        apply_captured_payment(
            rent_payment.pk,
            {
                "id": "pay-monthly-rent",
                "order_id": rent_payment.gateway_order_id,
                "amount": 1000000,
                "currency": "INR",
                "status": "captured",
            },
        )

        invoice.refresh_from_db()
        rent_payment.refresh_from_db()
        self.assertEqual(invoice.status, RentInvoice.Status.PAID)
        self.assertEqual(invoice.payment_method, RentInvoice.PaymentMethod.RAZORPAY)
        self.assertEqual(rent_payment.status, "SUCCESS")
        self.assertEqual(
            RentInvoice.objects.filter(
                booking=self.booking,
                status=RentInvoice.Status.PAID,
            ).count(),
            1,
        )

    def test_failed_rent_payment_keeps_invoice_unpaid_and_retryable(self):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        payment = Payment.objects.create(
            booking=self.booking,
            rent_invoice=invoice,
            user=self.customer,
            payment_type="MONTHLY_RENT",
            amount=invoice.amount,
            status="PENDING",
            gateway_order_id="order-failed-rent",
        )

        apply_payment_failure(
            payment.pk,
            {
                "id": "pay-failed-rent",
                "order_id": payment.gateway_order_id,
                "amount": 1000000,
                "currency": "INR",
                "status": "failed",
            },
        )

        invoice.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(invoice.status, RentInvoice.Status.UNPAID)
        self.assertEqual(payment.status, "FAILED")
        replacement = Payment.objects.create(
            booking=self.booking,
            rent_invoice=invoice,
            user=self.customer,
            payment_type="MONTHLY_RENT",
            amount=invoice.amount,
            status="PENDING",
            gateway_order_id="order-retry-rent",
        )
        self.assertEqual(replacement.rent_invoice, invoice)

    @override_settings(RAZORPAY_WEBHOOK_SECRET="rent-webhook-test-secret")
    def test_signed_webhook_settles_rent_invoice_and_duplicate_is_idempotent(self):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        payment = Payment.objects.create(
            booking=self.booking,
            rent_invoice=invoice,
            user=self.customer,
            payment_type="MONTHLY_RENT",
            amount=invoice.amount,
            status="PENDING",
            gateway_order_id="order-rent-webhook",
        )
        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay-rent-webhook",
                        "order_id": payment.gateway_order_id,
                        "amount": 1000000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }
        body = json.dumps(payload).encode()
        signature = hmac.new(
            b"rent-webhook-test-secret",
            body,
            hashlib.sha256,
        ).hexdigest()
        headers = {
            "HTTP_X_RAZORPAY_SIGNATURE": signature,
            "HTTP_X_RAZORPAY_EVENT_ID": "evt_rent_webhook",
        }

        first = self.client.post(
            "/payments/webhooks/razorpay/",
            body,
            content_type="application/json",
            **headers,
        )
        duplicate = self.client.post(
            "/payments/webhooks/razorpay/",
            body,
            content_type="application/json",
            **headers,
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(duplicate.status_code, 200)
        invoice.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(invoice.status, RentInvoice.Status.PAID)
        self.assertEqual(payment.status, "SUCCESS")
    @patch("apps.payments.services.submit_refund")
    def test_late_online_payment_after_offline_confirmation_is_refunded(
        self,
        submit_refund,
    ):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        payment = Payment.objects.create(
            booking=self.booking,
            rent_invoice=invoice,
            user=self.customer,
            payment_type="MONTHLY_RENT",
            amount=invoice.amount,
            status="PENDING",
            gateway_order_id="order-offline-race",
        )
        confirm_offline_rent_payment(
            invoice.pk,
            self.owner,
            reference="receipt-101",
        )

        apply_captured_payment(
            payment.pk,
            {
                "id": "pay-offline-race",
                "order_id": payment.gateway_order_id,
                "amount": 1000000,
                "currency": "INR",
                "status": "captured",
            },
        )

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, RentInvoice.Status.PAID)
        refund = Refund.objects.get(original_payment=payment)
        self.assertEqual(refund.amount, invoice.amount)
        self.assertEqual(refund.status, "PENDING")
        submit_refund.assert_called_once_with(refund.pk)

    @patch("apps.bookings.services.submit_refund")
    def test_booking_cancellation_voids_unpaid_future_rent_invoices(
        self,
        submit_refund,
    ):
        self.capture_token()
        invoices = list(
            RentInvoice.objects.filter(booking=self.booking).order_by("due_date")
        )
        invoices[0].period_start = timezone.localdate() - timedelta(days=30)
        invoices[0].period_end = timezone.localdate()
        invoices[0].due_date = timezone.localdate() - timedelta(days=1)
        invoices[0].save(
            update_fields=["period_start", "period_end", "due_date"]
        )
        cancel_booking(
            self.booking.pk,
            self.customer,
            "Plans changed.",
        )

        self.assertEqual(
            RentInvoice.objects.filter(
                booking=self.booking,
                status=RentInvoice.Status.VOID,
            ).count(),
            2,
        )
        self.assertEqual(
            RentInvoice.objects.get(pk=invoices[0].pk).status,
            RentInvoice.Status.UNPAID,
        )
        submit_refund.assert_called_once()

    def test_only_the_property_owner_can_confirm_offline_rent(self):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()

        with self.assertRaisesMessage(
            RentOperationError,
            "Only the property's Owner",
        ):
            confirm_offline_rent_payment(invoice.pk, self.other_owner)
        with self.assertRaisesMessage(RentOperationError, "Only the property's Owner"):
            confirm_offline_rent_payment(invoice.pk, self.customer)

        confirmed = confirm_offline_rent_payment(
            invoice.pk,
            self.owner,
            reference="cash-receipt-24",
            notes="Received in person",
        )
        with self.assertRaisesMessage(RentOperationError, "no longer unpaid"):
            confirm_offline_rent_payment(invoice.pk, self.owner)

        self.assertEqual(confirmed.status, RentInvoice.Status.PAID)
        self.assertEqual(confirmed.payment_method, RentInvoice.PaymentMethod.OFFLINE)
        self.assertEqual(confirmed.offline_confirmed_by, self.owner)
        self.assertEqual(confirmed.offline_reference, "cash-receipt-24")

    def test_unpaid_rent_invoice_cannot_be_paid_by_another_customer(self):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        other_customer = User.objects.create_user(
            username="rent-other-customer",
            email="rent-other@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.client.force_login(other_customer)

        response = self.client.post(
            reverse("payments:rent_initiate", args=[invoice.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Payment.objects.filter(rent_invoice=invoice).exists())

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_rent_key",
        RAZORPAY_KEY_SECRET="test-rent-secret",
    )
    def test_rent_is_offline_only_even_when_gateway_is_configured(self):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("payments:rent_initiate", args=[invoice.pk]),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Monthly rent must be paid offline")
        self.assertContains(
            response,
            "Pay rent offline to the Owner at the property",
        )
        self.assertNotContains(response, "Pay ₹10000.00 securely")
        self.assertFalse(Payment.objects.filter(rent_invoice=invoice).exists())
        create_order_url = reverse("payments:rent_initiate", args=[invoice.pk])
        dashboard_response = self.client.get(reverse("rent:customer"))
        self.assertEqual(dashboard_response.status_code, 200)
        self.assertNotContains(dashboard_response, create_order_url)

    def test_owner_and_customer_dashboards_are_role_restricted(self):
        self.client.force_login(self.customer)
        self.assertEqual(
            self.client.get(reverse("rent:owner")).status_code,
            302,
        )
        self.assertEqual(
            self.client.get(reverse("rent:admin")).status_code,
            302,
        )
        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.get(reverse("rent:customer")).status_code,
            302,
        )
        self.assertEqual(
            self.client.get(reverse("rent:admin")).status_code,
            302,
        )
        self.assertEqual(
            self.client.get(reverse("rent:owner")).status_code,
            200,
        )

    def test_owner_offline_confirmation_endpoint_records_payment(self):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("rent:confirm_offline", args=[invoice.pk]),
            {"reference": "bank-ref-88", "notes": "Transfer received"},
        )

        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, RentInvoice.Status.PAID)
        self.assertEqual(invoice.payment_method, RentInvoice.PaymentMethod.OFFLINE)

    @patch("apps.payments.views.submit_refund")
    def test_admin_can_request_a_partial_refund_for_captured_rent_payment(
        self,
        submit_refund,
    ):
        self.capture_token()
        invoice = RentInvoice.objects.filter(booking=self.booking).first()
        payment = Payment.objects.create(
            booking=self.booking,
            rent_invoice=invoice,
            user=self.customer,
            payment_type="MONTHLY_RENT",
            amount=invoice.amount,
            status="SUCCESS",
            gateway_payment_id="pay-rent-refund",
        )
        invoice.status = RentInvoice.Status.PAID
        invoice.payment_method = RentInvoice.PaymentMethod.RAZORPAY
        invoice.paid_at = timezone.now()
        invoice.save(
            update_fields=["status", "payment_method", "paid_at"]
        )
        admin = User.objects.create_user(
            username="rent-admin",
            email="rent-admin@example.com",
            password="StrongPassword123!",
            is_staff=True,
        )
        self.client.force_login(admin)
        monitor = self.client.get(reverse("rent:admin"))
        self.assertContains(
            monitor,
            reverse("payments:request_payment_refund", args=[payment.pk]),
        )
        submit_refund.side_effect = lambda refund_id: Refund.objects.get(
            pk=refund_id
        )
        url = reverse("payments:request_payment_refund", args=[payment.pk])
        get_response = self.client.get(url)
        request_token = get_response.context["form"]["request_token"].value()

        response = self.client.post(
            url,
            {
                "amount": "2500.00",
                "reason": "Rent adjustment approved",
                "request_token": str(request_token or uuid.uuid4()),
            },
        )

        self.assertEqual(response.status_code, 302)
        refund = Refund.objects.get(original_payment=payment)
        self.assertEqual(refund.amount, Decimal("2500.00"))
        self.assertEqual(refund.booking, self.booking)
        submit_refund.assert_called_once_with(refund.pk)

    def test_owner_and_customer_dashboards_render(self):
        self.client.force_login(self.customer)
        self.assertEqual(
            self.client.get(reverse("customers:dashboard")).status_code,
            200,
        )
        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.get(reverse("owners:dashboard")).status_code,
            200,
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_due_reminders_are_idempotent_per_channel_and_day(self):
        self.booking.move_in_date = timezone.localdate()
        self.booking.save(update_fields=["move_in_date"])
        self.capture_token()

        first = send_due_rent_reminders(today=timezone.localdate())
        second = send_due_rent_reminders(today=timezone.localdate())

        self.assertEqual(first["sent"], 1)
        self.assertEqual(second["skipped"], 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            RentReminder.objects.filter(channel="EMAIL", status="SENT").count(),
            1,
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    @patch("apps.rent.services.send_mail", side_effect=OSError("SMTP unavailable"))
    def test_failed_email_reminder_is_recorded_and_can_be_retried(
        self,
        send_mail,
    ):
        self.booking.move_in_date = timezone.localdate()
        self.booking.save(update_fields=["move_in_date"])
        self.capture_token()

        first = send_due_rent_reminders(today=timezone.localdate())
        second = send_due_rent_reminders(today=timezone.localdate())

        reminder = RentReminder.objects.get(
            channel=RentReminder.Channel.EMAIL,
            invoice__booking=self.booking,
        )
        self.assertEqual(first["failed"], 1)
        self.assertEqual(second["failed"], 1)
        self.assertEqual(reminder.status, RentReminder.Status.FAILED)
        self.assertEqual(reminder.attempt_count, 2)
        self.assertEqual(reminder.error_message, "SMTP unavailable")
        self.assertEqual(send_mail.call_count, 2)
