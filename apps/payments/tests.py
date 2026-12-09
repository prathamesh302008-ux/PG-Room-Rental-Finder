import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from io import StringIO

from apps.bookings.models import Booking
from apps.bookings.services import create_extension
from apps.payments.models import Payment, Refund, WebhookEvent
from apps.payments.gateway import PaymentGatewayError, _request
from apps.payments.services import (
    apply_captured_payment,
    create_refund_request,
    reconcile_refund,
    submit_refund,
    verify_webhook_signature,
)
from apps.properties.models import Property


User = get_user_model()


class PaymentRequestTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="paymentcustomer",
            email="paymentcustomer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.owner = User.objects.create_user(
            username="paymentowner",
            email="paymentowner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        property_obj = Property.objects.create(
            owner=self.owner,
            title="Payment Test PG",
            slug="payment-test-pg",
            description="A property for payment request tests.",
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
            property=property_obj,
            move_in_date=timezone.localdate() + timedelta(days=5),
            rental_months=1,
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            status="TOKEN_PENDING",
        )

    def test_payment_intent_is_pending_and_not_confirmed(self):
        self.client.force_login(self.customer)

        for _ in range(2):
            response = self.client.post(
                f"/payments/booking/{self.booking.pk}/pay/"
            )
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "No payment has been processed")

        self.assertEqual(
            Payment.objects.filter(
                booking=self.booking,
                payment_type="BOOKING_TOKEN",
                status="PENDING",
            ).count(),
            1,
        )
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "TOKEN_PENDING")
        self.assertEqual(self.booking.payment_status, "PENDING")


class PaymentWebhookAndRefundTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="webhookcustomer",
            email="webhookcustomer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.owner = User.objects.create_user(
            username="webhookowner",
            email="webhookowner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        property_obj = Property.objects.create(
            owner=self.owner,
            title="Webhook Test PG",
            slug="webhook-test-pg",
            description="A property for webhook and refund tests.",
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
            property=property_obj,
            move_in_date=timezone.localdate() + timedelta(days=5),
            rental_months=1,
            monthly_rent=Decimal("10000.00"),
            token_amount=Decimal("500.00"),
            status="TOKEN_PENDING",
        )

    def create_pending_payment(self, gateway_order_id="order_hook_1"):
        return Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="PENDING",
            gateway_name="Razorpay",
            gateway_order_id=gateway_order_id,
        )

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="test-secret",
    )
    @patch(
        "apps.payments.management.commands.reconcile_razorpay_payments.fetch_order_payments"
    )
    def test_reconciliation_applies_captured_gateway_payment(self, fetch_order_payments):
        payment = self.create_pending_payment("order_reconcile")
        fetch_order_payments.return_value = [
            {
                "id": "pay_reconcile",
                "order_id": payment.gateway_order_id,
                "amount": 50000,
                "currency": "INR",
                "status": "captured",
                "created_at": 1,
            }
        ]
        output = StringIO()

        call_command(
            "reconcile_razorpay_payments",
            "--older-than-minutes=0",
            stdout=output,
        )

        payment.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(payment.status, "SUCCESS")
        self.assertEqual(self.booking.status, "CONFIRMED")
        self.assertIn("1 captured", output.getvalue())

    @override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET="")
    def test_reconciliation_requires_gateway_credentials(self):
        with self.assertRaises(CommandError):
            call_command("reconcile_razorpay_payments")

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    def test_webhook_signature_is_verified_against_raw_body(self):
        body = b'{"event":"payment.captured"}'
        signature = hmac.new(
            b"webhook-secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        self.assertTrue(verify_webhook_signature(body, signature))
        self.assertFalse(verify_webhook_signature(body, "invalid"))

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    def test_duplicate_payment_captured_webhook_is_idempotent(self):
        payment = self.create_pending_payment()
        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_hook_1",
                        "order_id": payment.gateway_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "captured",
                        "email": "customer-private@example.com",
                    }
                }
            },
        }
        body = json.dumps(payload).encode()
        signature = hmac.new(
            b"webhook-secret",
            body,
            hashlib.sha256,
        ).hexdigest()
        headers = {
            "HTTP_X_RAZORPAY_SIGNATURE": signature,
            "HTTP_X_RAZORPAY_EVENT_ID": "evt_hook_1",
        }

        first = self.client.post(
            "/payments/webhooks/razorpay/",
            body,
            content_type="application/json",
            **headers,
        )
        second = self.client.post(
            "/payments/webhooks/razorpay/",
            body,
            content_type="application/json",
            **headers,
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        event = WebhookEvent.objects.get(event_id="evt_hook_1")
        self.assertEqual(event.status, "PROCESSED")
        self.assertEqual(event.attempts, 1)
        self.assertNotIn("email", event.payload["payload"]["payment"]["entity"])
        payment.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(payment.status, "SUCCESS")
        self.assertEqual(self.booking.status, "CONFIRMED")

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    def test_unauthorized_webhook_cannot_change_payment(self):
        payment = self.create_pending_payment()
        payload = json.dumps({"event": "payment.captured"}).encode()
        response = self.client.post(
            "/payments/webhooks/razorpay/",
            payload,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="bad",
            HTTP_X_RAZORPAY_EVENT_ID="evt_invalid",
        )

        self.assertEqual(response.status_code, 403)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "PENDING")
        self.assertFalse(WebhookEvent.objects.filter(event_id="evt_invalid").exists())

    @patch("apps.payments.services.create_refund")
    def test_partial_refund_is_idempotent_and_stores_gateway_id(self, create_refund):
        payment = Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="SUCCESS",
            gateway_name="Razorpay",
            gateway_payment_id="pay_refund_1",
        )
        refund, created = create_refund_request(
            self.booking,
            Decimal("125.00"),
            "Approved partial refund",
            "partial-refund-test-1",
        )
        duplicate, duplicate_created = create_refund_request(
            self.booking,
            Decimal("125.00"),
            "Approved partial refund",
            "partial-refund-test-1",
        )
        create_refund.return_value = {
            "id": "rfnd_test_1",
            "payment_id": payment.gateway_payment_id,
            "amount": 12500,
            "status": "processed",
        }

        processed = submit_refund(refund.pk)

        self.assertTrue(created)
        self.assertFalse(duplicate_created)
        self.assertEqual(duplicate.pk, refund.pk)
        self.assertEqual(processed.status, "PROCESSED")
        self.assertEqual(processed.gateway_refund_id, "rfnd_test_1")
        self.assertEqual(create_refund.call_count, 1)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "SUCCESS")

    def test_refund_allocation_cannot_exceed_capture(self):
        Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="SUCCESS",
            gateway_name="Razorpay",
            gateway_payment_id="pay_refund_2",
        )
        create_refund_request(
            self.booking,
            Decimal("400.00"),
            "First partial refund",
            "partial-refund-test-2",
        )

        with self.assertRaisesMessage(ValueError, "cannot exceed"):
            create_refund_request(
                self.booking,
                Decimal("100.01"),
                "Excess partial refund",
                "partial-refund-test-3",
            )

    def test_refund_reconciliation_matches_remote_transaction(self):
        payment = Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="SUCCESS",
            gateway_name="Razorpay",
            gateway_payment_id="pay_reconcile_refund",
        )
        refund, _ = create_refund_request(
            self.booking,
            Decimal("125.00"),
            "Reconciliation test",
            "reconcile-refund-test",
        )
        refund.status = "RECONCILIATION"
        refund.save(update_fields=["status"])

        reconcile_refund(
            refund.pk,
            {
                "id": "rfnd_reconciled",
                "payment_id": payment.gateway_payment_id,
                "amount": 12500,
                "status": "processed",
                "notes": {
                    "refund_request_id": refund.idempotency_key,
                },
            },
        )

        refund.refresh_from_db()
        self.assertEqual(refund.status, "PROCESSED")
        self.assertEqual(refund.gateway_refund_id, "rfnd_reconciled")

    @override_settings(
        RAZORPAY_KEY_ID="rzp_live_restricted",
        RAZORPAY_KEY_SECRET="live-secret",
        RAZORPAY_LIVE_PAYMENTS_ENABLED=False,
    )
    def test_live_gateway_calls_are_disabled_by_default(self):
        with self.assertRaisesMessage(
            PaymentGatewayError,
            "Live Razorpay payments are disabled",
        ):
            _request("orders", method="POST", payload={})

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    def test_refund_webhook_updates_status_and_duplicate_is_idempotent(self):
        payment = Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="SUCCESS",
            gateway_name="Razorpay",
            gateway_payment_id="pay_refund_webhook",
        )
        refund, _ = create_refund_request(
            self.booking,
            Decimal("125.00"),
            "Partial refund",
            "webhook-refund-request",
        )
        refund.status = "PROCESSING"
        refund.save(update_fields=["status"])
        payload = {
            "event": "refund.processed",
            "payload": {
                "refund": {
                    "entity": {
                        "id": "rfnd_webhook_1",
                        "payment_id": payment.gateway_payment_id,
                        "amount": 12500,
                        "notes": {
                            "refund_request_id": refund.idempotency_key,
                        },
                    }
                }
            },
        }
        body = json.dumps(payload).encode()
        signature = hmac.new(
            b"webhook-secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        for _ in range(2):
            response = self.client.post(
                "/payments/webhooks/razorpay/",
                body,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=signature,
                HTTP_X_RAZORPAY_EVENT_ID="evt_refund_processed",
            )
            self.assertEqual(response.status_code, 200)

        refund.refresh_from_db()
        self.assertEqual(refund.status, "PROCESSED")
        self.assertEqual(refund.gateway_refund_id, "rfnd_webhook_1")
        event = WebhookEvent.objects.get(event_id="evt_refund_processed")
        self.assertEqual(event.attempts, 1)

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    def test_failed_payment_webhook_records_failure_without_booking_confirmation(self):
        payment = self.create_pending_payment("order_hook_failed")
        payload = {
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_hook_failed",
                        "order_id": payment.gateway_order_id,
                        "amount": 50000,
                        "currency": "INR",
                        "status": "failed",
                    }
                }
            },
        }
        body = json.dumps(payload).encode()
        signature = hmac.new(
            b"webhook-secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        response = self.client.post(
            "/payments/webhooks/razorpay/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID="evt_payment_failed",
        )

        self.assertEqual(response.status_code, 200)
        payment.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(payment.status, "FAILED")
        self.assertEqual(self.booking.status, "TOKEN_PENDING")

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    def test_failed_refund_webhook_records_failed_refund(self):
        payment = Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            status="SUCCESS",
            gateway_name="Razorpay",
            gateway_payment_id="pay_failed_refund",
        )
        refund, _ = create_refund_request(
            self.booking,
            Decimal("125.00"),
            "Partial refund",
            "webhook-refund-failed",
        )
        refund.status = "PROCESSING"
        refund.save(update_fields=["status"])
        payload = {
            "event": "refund.failed",
            "payload": {
                "refund": {
                    "entity": {
                        "id": "rfnd_failed_1",
                        "payment_id": payment.gateway_payment_id,
                        "amount": 12500,
                        "error_description": "Bank rejected the refund.",
                        "notes": {
                            "refund_request_id": refund.idempotency_key,
                        },
                    }
                }
            },
        }
        body = json.dumps(payload).encode()
        signature = hmac.new(
            b"webhook-secret",
            body,
            hashlib.sha256,
        ).hexdigest()

        response = self.client.post(
            "/payments/webhooks/razorpay/",
            body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
            HTTP_X_RAZORPAY_EVENT_ID="evt_refund_failed",
        )

        self.assertEqual(response.status_code, 200)
        refund.refresh_from_db()
        self.assertEqual(refund.status, "FAILED")
        self.assertEqual(
            refund.error_message,
            "Bank rejected the refund.",
        )

    def test_extension_is_confirmed_only_after_verified_capture(self):
        self.booking.status = "CONFIRMED"
        self.booking.payment_status = "TOKEN_PAID"
        self.booking.save(update_fields=["status", "payment_status"])
        extension = create_extension(self.booking.pk, self.customer, 1)
        payment = Payment.objects.create(
            booking=self.booking,
            extension=extension,
            user=self.customer,
            payment_type="BOOKING_EXTENSION",
            amount=extension.amount,
            status="PENDING",
            gateway_order_id="order_extension",
        )
        self.assertEqual(extension.status, "PENDING")
        self.assertEqual(self.booking.rental_months, 1)

        apply_captured_payment(
            payment.pk,
            {
                "id": "pay_extension",
                "order_id": "order_extension",
                "amount": int(extension.amount * 100),
                "currency": "INR",
                "status": "captured",
            },
        )

        extension.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(extension.status, "CONFIRMED")
        self.assertEqual(self.booking.rental_months, 2)

    def test_paid_extension_that_becomes_invalid_uses_its_own_payment_for_refund(self):
        self.booking.status = "CONFIRMED"
        self.booking.payment_status = "TOKEN_PAID"
        self.booking.save(update_fields=["status", "payment_status"])
        extension = create_extension(self.booking.pk, self.customer, 1)
        payment = Payment.objects.create(
            booking=self.booking,
            extension=extension,
            user=self.customer,
            payment_type="BOOKING_EXTENSION",
            amount=extension.amount,
            status="PENDING",
            gateway_order_id="order_invalid_extension",
        )
        self.booking.status = "CANCELLED"
        self.booking.save(update_fields=["status"])

        apply_captured_payment(
            payment.pk,
            {
                "id": "pay_invalid_extension",
                "order_id": "order_invalid_extension",
                "amount": int(extension.amount * 100),
                "currency": "INR",
                "status": "captured",
            },
        )

        refund = Refund.objects.get(
            idempotency_key=f"invalid-extension-payment-{extension.pk}"
        )
        self.assertEqual(refund.original_payment, payment)
        self.assertEqual(refund.amount, extension.amount)
        self.assertEqual(refund.status, "PENDING")

    def test_payment_creation_requires_post(self):
        self.client.force_login(self.customer)
        response = self.client.get(
            f"/payments/booking/{self.booking.pk}/pay/"
        )

        self.assertEqual(response.status_code, 405)
        self.assertFalse(Payment.objects.filter(booking=self.booking).exists())

    def test_authenticated_checkout_callbacks_require_csrf(self):
        payment = Payment.objects.create(
            booking=self.booking,
            user=self.customer,
            payment_type="BOOKING_TOKEN",
            amount=Decimal("500.00"),
            gateway_order_id="order_csrf",
        )
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.customer)

        verify_response = client.post(
            f"/payments/verify/{payment.pk}/",
            {
                "razorpay_order_id": payment.gateway_order_id,
                "razorpay_payment_id": "pay_csrf",
                "razorpay_signature": "invalid",
            },
        )
        failure_response = client.post(
            f"/payments/failure/{payment.pk}/",
            {
                "razorpay_order_id": payment.gateway_order_id,
                "razorpay_payment_id": "pay_csrf",
            },
        )

        self.assertEqual(verify_response.status_code, 403)
        self.assertEqual(failure_response.status_code, 403)

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="test-secret",
    )
    @patch("apps.payments.views.create_order")
    def test_gateway_order_is_created_and_reused(self, create_order):
        create_order.return_value = {"id": "order_test_123", "amount": 50000}
        self.client.force_login(self.customer)

        first_response = self.client.post(
            f"/payments/booking/{self.booking.pk}/pay/"
        )
        second_response = self.client.post(
            f"/payments/booking/{self.booking.pk}/pay/"
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertContains(first_response, "Pay booking token")
        self.assertEqual(create_order.call_count, 1)
        payment = Payment.objects.get(booking=self.booking)
        self.assertEqual(payment.gateway_order_id, "order_test_123")
        self.assertEqual(payment.gateway_name, "Razorpay")

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="test-secret",
    )
    @patch("apps.payments.views.create_order")
    def test_extension_checkout_uses_rent_specific_copy(self, create_order):
        create_order.return_value = {
            "id": "order_extension_copy",
            "amount": 1000000,
        }
        self.booking.status = "CONFIRMED"
        self.booking.payment_status = "TOKEN_PAID"
        self.booking.save(update_fields=["status", "payment_status"])
        extension = create_extension(self.booking.pk, self.customer, 1)
        self.client.force_login(self.customer)

        response = self.client.post(
            f"/payments/extension/{extension.pk}/pay/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pay extension rent")
        self.assertContains(response, "Your stay extension is confirmed only")
        self.assertNotContains(response, "Pay booking token")

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="test-secret",
    )
    @patch("apps.payments.views.fetch_payment")
    @patch("apps.payments.views.create_order")
    def test_only_captured_signed_payment_confirms_booking(
        self,
        create_order,
        fetch_payment,
    ):
        create_order.return_value = {"id": "order_test_456", "amount": 50000}
        fetch_payment.return_value = {
            "id": "pay_test_456",
            "order_id": "order_test_456",
            "amount": 50000,
            "currency": "INR",
            "status": "captured",
        }
        self.client.force_login(self.customer)
        self.client.post(f"/payments/booking/{self.booking.pk}/pay/")
        payment = Payment.objects.get(booking=self.booking)

        signature = hmac.new(
            b"test-secret",
            b"order_test_456|pay_test_456",
            hashlib.sha256,
        ).hexdigest()
        response = self.client.post(
            f"/payments/verify/{payment.pk}/",
            {
                "razorpay_order_id": "order_test_456",
                "razorpay_payment_id": "pay_test_456",
                "razorpay_signature": signature,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.booking.refresh_from_db()
        payment = Payment.objects.get(booking=self.booking)
        self.assertEqual(self.booking.status, "CONFIRMED")
        self.assertEqual(self.booking.payment_status, "TOKEN_PAID")
        self.assertEqual(payment.status, "SUCCESS")
        self.assertEqual(payment.gateway_payment_id, "pay_test_456")

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="test-secret",
    )
    @patch("apps.payments.views.fetch_payment")
    @patch("apps.payments.views.create_order")
    def test_invalid_signature_never_confirms_booking(
        self,
        create_order,
        fetch_payment,
    ):
        create_order.return_value = {"id": "order_test_789", "amount": 50000}
        self.client.force_login(self.customer)
        self.client.post(f"/payments/booking/{self.booking.pk}/pay/")
        payment = Payment.objects.get(booking=self.booking)

        response = self.client.post(
            f"/payments/verify/{payment.pk}/",
            {
                "razorpay_order_id": "order_test_789",
                "razorpay_payment_id": "pay_test_789",
                "razorpay_signature": "invalid",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(fetch_payment.called)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "TOKEN_PENDING")
        self.assertEqual(
            Payment.objects.get(booking=self.booking).status,
            "PENDING",
        )

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="test-secret",
    )
    @patch("apps.payments.views.fetch_payment")
    @patch("apps.payments.views.create_order")
    def test_gateway_confirmed_failure_is_recorded_without_confirming_booking(
        self,
        create_order,
        fetch_payment,
    ):
        create_order.return_value = {"id": "order_test_failed", "amount": 50000}
        fetch_payment.return_value = {
            "id": "pay_test_failed",
            "order_id": "order_test_failed",
            "amount": 50000,
            "currency": "INR",
            "status": "failed",
        }
        self.client.force_login(self.customer)
        self.client.post(f"/payments/booking/{self.booking.pk}/pay/")
        payment = Payment.objects.get(booking=self.booking)

        response = self.client.post(
            f"/payments/failure/{payment.pk}/",
            {
                "razorpay_order_id": "order_test_failed",
                "razorpay_payment_id": "pay_test_failed",
            },
        )

        self.assertEqual(response.status_code, 302)
        payment.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(payment.status, "FAILED")
        self.assertEqual(payment.gateway_payment_id, "pay_test_failed")
        self.assertEqual(self.booking.status, "TOKEN_PENDING")
        self.assertEqual(self.booking.payment_status, "PENDING")
