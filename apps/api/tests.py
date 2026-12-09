from datetime import timedelta
from decimal import Decimal
import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.utils import timezone
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.bookings.models import Booking
from apps.accounts.verification import VerificationServiceUnavailable
from apps.payments.models import Payment
from apps.properties.models import Property
from apps.rent.models import RentInvoice

from rest_framework.authtoken.models import Token


User = get_user_model()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RentalApiTests(APITestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="api-customer",
            email="api-customer@example.com",
            password="StrongPassword123!",
            phone="9876543210",
            is_email_verified=True,
        )
        self.owner = User.objects.create_user(
            username="api-owner",
            email="api-owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        self.approved = Property.objects.create(
            owner=self.owner,
            title="API Approved PG",
            slug="api-approved-pg",
            description="An approved API listing.",
            property_type="DOUBLE",
            monthly_rent=Decimal("9500.00"),
            token_amount=Decimal("500.00"),
            address="FC Road",
            city="Pune",
            district="Pune district",
            pincode="411004",
            total_beds=3,
            available_beds=2,
            approval_status="APPROVED",
        )
        Property.objects.create(
            owner=self.owner,
            title="API Pending PG",
            slug="api-pending-pg",
            description="A pending API listing.",
            property_type="SINGLE",
            monthly_rent=Decimal("7000.00"),
            token_amount=Decimal("500.00"),
            address="Baner Road",
            city="Pune",
            pincode="411045",
            approval_status="PENDING",
        )

    def test_registration_creates_customer_and_returns_token(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "username": "new-api-customer",
                "email": "new-api-customer@example.com",
                "first_name": "Asha",
                "last_name": "Patil",
                "phone": "9123456789",
                "password": "StrongPassword123!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["token"])
        self.assertTrue(response.data["email_verification_sent"])
        self.assertEqual(response.data["user"]["role"], "Customer")
        self.assertNotIn("password", response.data["user"])
        user = User.objects.get(username="new-api-customer")
        self.assertTrue(user.check_password("StrongPassword123!"))
        self.assertEqual(user.role, User.Role.CUSTOMER)
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        self.assertNotIn("http://", mail.outbox[-1].body)
        self.assertFalse(user.is_email_verified)

        self.client.force_authenticate(user=user)
        verified = self.client.post(
            "/api/auth/verification/email/confirm/",
            {"code": code},
            format="json",
        )
        self.assertEqual(verified.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.is_email_verified)

        reused = self.client.post(
            "/api/auth/verification/email/confirm/",
            {"code": code},
            format="json",
        )
        self.assertEqual(reused.status_code, 400)
        self.assertEqual(
            str(reused.data["detail"]),
            "The verification code is invalid or expired.",
        )

    def test_api_registration_cannot_assign_owner_or_admin_privileges(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "username": "role-escalation-attempt",
                "email": "role-escalation@example.com",
                "first_name": "Attempt",
                "last_name": "Customer",
                "phone": "9123456788",
                "password": "StrongPassword123!",
                "role": "ADMIN",
                "is_staff": True,
                "is_superuser": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="role-escalation-attempt")
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_customer_profile_cannot_change_role_or_staff_privileges(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.patch(
            "/api/auth/profile/",
            {"role": "Admin", "is_staff": True, "is_superuser": True},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.role, User.Role.CUSTOMER)
        self.assertFalse(self.customer.is_staff)
        self.assertFalse(self.customer.is_superuser)

    def test_customer_api_profile_cannot_bypass_email_change_verification(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.patch(
            "/api/auth/profile/",
            {"email": "unverified-api-change@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, "api-customer@example.com")
        self.assertTrue(self.customer.is_email_verified)

    def test_phone_number_remains_an_editable_contact_field(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.patch(
            "/api/auth/profile/",
            {"phone": "9123456788"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.phone, "9123456788")

    def test_phone_verification_api_routes_are_removed(self):
        self.client.force_authenticate(user=self.customer)

        for path in (
            "/api/auth/verification/phone/",
            "/api/auth/verification/phone/confirm/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, {}, format="json").status_code, 404)

    def test_email_otp_confirmation_requires_authentication(self):
        response = self.client.post(
            "/api/auth/verification/email/confirm/",
            {"code": "123456"},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    def test_unverified_api_user_is_blocked_from_customer_features_but_can_resend(self):
        unverified = User.objects.create_user(
            username="api-unverified",
            email="api-unverified@example.com",
            password="StrongPassword123!",
        )
        self.client.force_authenticate(user=unverified)

        booking_list = self.client.get("/api/bookings/")
        self.assertEqual(booking_list.status_code, 403)
        self.assertEqual(
            booking_list.data["detail"],
            "Please verify your email address.",
        )

        resend = self.client.post(
            "/api/auth/verification/email/",
            {},
            format="json",
        )
        self.assertEqual(resend.status_code, 202)

    def test_login_and_logout_issue_and_revoke_token(self):
        response = self.client.post(
            "/api/auth/login/",
            {
                "username": self.customer.username,
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 202)
        challenge_id = response.data["challenge_id"]
        self.assertNotIn("token", response.data)
        self.assertFalse(Token.objects.filter(user=self.customer).exists())
        malformed = self.client.post(
            "/api/auth/login/verify/",
            {"challenge_id": challenge_id, "code": "invalid"},
            format="json",
        )
        self.assertEqual(malformed.status_code, 400)
        self.customer.login_otp_state.refresh_from_db()
        self.assertEqual(self.customer.login_otp_state.attempts, 1)
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)

        response = self.client.post(
            "/api/auth/login/verify/",
            {"challenge_id": challenge_id, "code": code},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        token = response.data["token"]
        self.assertTrue(Token.objects.filter(key=token).exists())

        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        response = self.client.post("/api/auth/logout/", {}, format="json")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Token.objects.filter(key=token).exists())

        self.client.credentials()
        second_login = self.client.post(
            "/api/auth/login/",
            {
                "username": self.customer.email,
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self.assertEqual(second_login.status_code, 202)
        self.assertNotEqual(second_login.data["challenge_id"], challenge_id)
        self.assertNotIn("token", second_login.data)

    def test_api_login_otp_resend_invalidates_the_previous_challenge(self):
        challenge = self.client.post(
            "/api/auth/login/",
            {
                "username": self.customer.email,
                "password": "StrongPassword123!",
            },
            format="json",
        )
        old_challenge_id = challenge.data["challenge_id"]
        state = self.customer.login_otp_state
        state.last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["last_sent_at"])

        resent = self.client.post(
            "/api/auth/login/resend/",
            {"challenge_id": old_challenge_id},
            format="json",
        )
        self.assertEqual(resent.status_code, 202)
        self.assertNotEqual(resent.data["challenge_id"], old_challenge_id)
        old_code = re.search(r"\b([0-9]{6})\b", mail.outbox[0].body).group(1)
        invalid = self.client.post(
            "/api/auth/login/verify/",
            {"challenge_id": old_challenge_id, "code": old_code},
            format="json",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertFalse(Token.objects.filter(user=self.customer).exists())

        new_code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        confirmed = self.client.post(
            "/api/auth/login/verify/",
            {
                "challenge_id": resent.data["challenge_id"],
                "code": new_code,
            },
            format="json",
        )
        self.assertEqual(confirmed.status_code, 200)

    def test_api_admin_login_requires_email_otp(self):
        admin = User.objects.create_superuser(
            username="api-login-admin",
            email="api-login-admin@example.com",
            password="AdminLogin!2026X",
        )
        challenge = self.client.post(
            "/api/auth/login/",
            {
                "username": admin.email,
                "password": "AdminLogin!2026X",
            },
            format="json",
        )
        self.assertEqual(challenge.status_code, 202)
        self.assertNotIn("token", challenge.data)
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        confirmed = self.client.post(
            "/api/auth/login/verify/",
            {
                "challenge_id": challenge.data["challenge_id"],
                "code": code,
            },
            format="json",
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.data["user"]["role"], "Admin")

    @patch(
        "apps.api.views.send_login_otp",
        side_effect=VerificationServiceUnavailable("Mail unavailable."),
    )
    def test_api_login_email_delivery_failure_does_not_issue_token(self, send_otp):
        response = self.client.post(
            "/api/auth/login/",
            {
                "username": self.customer.email,
                "password": "StrongPassword123!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(Token.objects.filter(user=self.customer).exists())

    def test_api_unverified_customer_cannot_start_authenticated_login(self):
        unverified = User.objects.create_user(
            username="api-login-unverified",
            email="api-login-unverified@example.com",
            password="StrongPassword123!",
        )
        response = self.client.post(
            "/api/auth/login/",
            {
                "username": unverified.email,
                "password": "StrongPassword123!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertNotIn("token", response.data)
        self.assertFalse(Token.objects.filter(user=unverified).exists())

    def test_property_search_returns_only_approved_listings(self):
        response = self.client.get(
            "/api/properties/",
            {"location": "FC Road", "max_rent": "10000"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.data["results"]],
            [self.approved.pk],
        )

    def test_property_search_and_serialization_include_district(self):
        response = self.client.get(
            "/api/properties/",
            {"location": "Pune district"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.data["results"]],
            [self.approved.pk],
        )
        self.assertEqual(
            response.data["results"][0]["district"],
            "Pune district",
        )

    def test_map_coordinates_and_radius_are_not_property_search_filters(self):
        response = self.client.get(
            "/api/properties/",
            {"lat": "19.7515", "lng": "75.7139", "radius_km": "10"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.data["results"]],
            [self.approved.pk],
        )

    def test_invalid_non_finite_rent_filter_returns_validation_error(self):
        response = self.client.get(
            "/api/properties/",
            {"min_rent": "NaN"},
        )

        self.assertEqual(response.status_code, 400)

    def test_customer_can_book_and_other_customer_cannot_read_booking(self):
        self.client.force_authenticate(user=self.customer)
        response = self.client.post(
            "/api/bookings/",
            {
                "property_id": self.approved.pk,
                "move_in_date": (
                    timezone.localdate() + timedelta(days=5)
                ).isoformat(),
                "rental_months": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        booking_id = response.data["id"]
        self.assertEqual(
            Booking.objects.get(pk=booking_id).tenant_id,
            self.customer.pk,
        )

        other_customer = User.objects.create_user(
            username="api-other",
            email="api-other@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.client.force_authenticate(user=other_customer)
        response = self.client.get(f"/api/bookings/{booking_id}/")

        self.assertEqual(response.status_code, 404)

    def test_owner_cannot_create_customer_booking(self):
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            "/api/bookings/",
            {
                "property_id": self.approved.pk,
                "move_in_date": (
                    timezone.localdate() + timedelta(days=5)
                ).isoformat(),
                "rental_months": 1,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Booking.objects.exists())

    def test_rent_invoice_api_is_scoped_to_the_authenticated_customer(self):
        booking = Booking.objects.create(
            tenant=self.customer,
            property=self.approved,
            move_in_date=timezone.localdate(),
            rental_months=1,
            monthly_rent=self.approved.monthly_rent,
            token_amount=self.approved.token_amount,
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )
        invoice = RentInvoice.objects.create(
            booking=booking,
            period_start=booking.move_in_date,
            period_end=booking.end_date,
            due_date=booking.move_in_date,
            amount=booking.monthly_rent,
        )
        other_customer = User.objects.create_user(
            username="api-rent-other",
            email="api-rent-other@example.com",
            password="StrongPassword123!",
        )
        other_booking = Booking.objects.create(
            tenant=other_customer,
            property=self.approved,
            move_in_date=timezone.localdate(),
            rental_months=1,
            monthly_rent=self.approved.monthly_rent,
            token_amount=self.approved.token_amount,
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )
        other_invoice = RentInvoice.objects.create(
            booking=other_booking,
            period_start=other_booking.move_in_date,
            period_end=other_booking.end_date,
            due_date=other_booking.move_in_date,
            amount=other_booking.monthly_rent,
        )
        self.client.force_authenticate(user=self.customer)

        response = self.client.get("/api/rent-invoices/")
        detail = self.client.get(f"/api/rent-invoices/{other_invoice.pk}/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["id"] for row in response.data["results"]],
            [invoice.pk],
        )
        self.assertEqual(detail.status_code, 404)

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_api_key",
        RAZORPAY_KEY_SECRET="sandbox-api-placeholder",
    )
    @patch("apps.api.views.create_order")
    def test_customer_cannot_create_a_monthly_rent_payment_order(
        self,
        create_order,
    ):
        booking = Booking.objects.create(
            tenant=self.customer,
            property=self.approved,
            move_in_date=timezone.localdate(),
            rental_months=1,
            monthly_rent=self.approved.monthly_rent,
            token_amount=self.approved.token_amount,
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )
        invoice = RentInvoice.objects.create(
            booking=booking,
            period_start=booking.move_in_date,
            period_end=booking.end_date,
            due_date=booking.move_in_date,
            amount=booking.monthly_rent,
        )
        self.client.force_authenticate(user=self.customer)

        response = self.client.post(
            "/api/payments/orders/",
            {"rent_invoice_id": invoice.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("paid offline", str(response.data["rent_invoice_id"]))
        self.assertFalse(Payment.objects.filter(rent_invoice=invoice).exists())
        create_order.assert_not_called()

    def test_owner_can_confirm_offline_rent_through_api(self):
        booking = Booking.objects.create(
            tenant=self.customer,
            property=self.approved,
            move_in_date=timezone.localdate(),
            rental_months=1,
            monthly_rent=self.approved.monthly_rent,
            token_amount=self.approved.token_amount,
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        )
        invoice = RentInvoice.objects.create(
            booking=booking,
            period_start=booking.move_in_date,
            period_end=booking.end_date,
            due_date=booking.move_in_date,
            amount=booking.monthly_rent,
        )
        self.client.force_authenticate(user=self.owner)

        response = self.client.post(
            f"/api/rent-invoices/{invoice.pk}/confirm-offline/",
            {"reference": "api-bank-ref"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, RentInvoice.Status.PAID)
        self.assertEqual(invoice.offline_reference, "api-bank-ref")
