import re
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase, override_settings

from apps.accounts.models import VerificationState
from apps.accounts.verification import (
    VerificationError,
    VerificationServiceUnavailable,
    confirm_email_verification,
    confirm_phone_verification,
    send_email_verification,
    send_phone_verification_code,
)

User = get_user_model()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountRegistrationTests(TestCase):
    def test_homepage_and_public_information_pages_render(self):
        for path in (
            "/",
            "/about/",
            "/contact/",
            "/privacy/",
            "/cancellation-policy/",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)

    def test_public_registration_creates_customer_even_if_owner_role_is_posted(self):
        response = self.client.post(
            "/register/",
            {
                "username": "newcustomer",
                "first_name": "New",
                "last_name": "Customer",
                "email": "new@example.com",
                "phone": "9876543210",
                "role": "OWNER",
                "password1": "StrongPassword123!",
                "password2": "StrongPassword123!",
            },
        )

        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="newcustomer")
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertTrue(user.check_password("StrongPassword123!"))
        self.assertFalse(hasattr(user, "owner_profile"))

    def test_customer_registration_rejects_invalid_indian_mobile(self):
        response = self.client.post(
            "/register/",
            {
                "username": "badphone",
                "first_name": "New",
                "last_name": "Customer",
                "email": "badphone@example.com",
                "phone": "12345",
                "password1": "StrongPassword123!",
                "password2": "StrongPassword123!",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="badphone").exists())

    def test_database_rejects_a_second_owner(self):
        User.objects.create_user(
            username="firstowner",
            email="firstowner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    username="secondowner",
                    email="secondowner@example.com",
                    password="StrongPassword123!",
                    role=User.Role.OWNER,
                )

    def test_owner_registration_is_closed_when_an_owner_exists(self):
        User.objects.create_user(
            username="existingowner",
            email="owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
        )

        response = self.client.get("/owners/register/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/register/")

        homepage = self.client.get("/")
        self.assertNotContains(homepage, "Owner Registration")

    def test_only_staff_can_view_admin_dashboard(self):
        response = self.client.get("/admin-dashboard/")
        self.assertEqual(response.status_code, 302)

        staff = User.objects.create_user(
            username="platformadmin",
            email="platformadmin@example.com",
            password="StrongPassword123!",
            is_staff=True,
        )
        self.client.force_login(staff)
        response = self.client.get("/admin-dashboard/")
        self.assertEqual(response.status_code, 200)

    def test_authenticated_user_can_change_password(self):
        user = User.objects.create_user(
            username="passwordchange",
            email="passwordchange@example.com",
            password="OriginalPassword123!",
        )
        self.client.force_login(user)

        response = self.client.post(
            "/password/change/",
            {
                "old_password": "OriginalPassword123!",
                "new_password1": "UpdatedPassword123!",
                "new_password2": "UpdatedPassword123!",
            },
        )

        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.check_password("UpdatedPassword123!"))


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SECRET_KEY="test-verification-secret",
)
class AccountVerificationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="verificationcustomer",
            email="verify@example.com",
            phone="9876543210",
            password="StrongPassword123!",
        )

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_signed_email_link_verifies_current_account_address(self, send_mail):
        request = RequestFactory().get(
            "/",
            HTTP_HOST="testserver",
        )

        send_email_verification(self.user, request)

        body = send_mail.call_args.args[1]
        verify_url = re.search(r"https?://\S+", body).group(0)
        token = parse_qs(urlparse(verify_url).query)["token"][0]
        verified_user = confirm_email_verification(token)

        self.assertEqual(verified_user.pk, self.user.pk)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)

    @override_settings(
        TWILIO_ACCOUNT_SID="ACtest",
        TWILIO_AUTH_TOKEN="test-auth-token",
        TWILIO_FROM_NUMBER="+15005550006",
    )
    @patch("apps.accounts.verification._send_twilio_sms")
    def test_phone_code_is_sent_and_one_time_code_verifies_number(self, send_sms):
        send_phone_verification_code(self.user)
        body = send_sms.call_args.args[1]
        code = re.search(r"\b([0-9]{6})\b", body).group(1)

        confirm_phone_verification(self.user, code)

        self.user.refresh_from_db()
        state = VerificationState.objects.get(user=self.user)
        self.assertTrue(self.user.is_phone_verified)
        self.assertEqual(state.phone_code_digest, "")
        self.assertEqual(send_sms.call_args.args[0], "+919876543210")

    @override_settings(
        TWILIO_ACCOUNT_SID="ACtest",
        TWILIO_AUTH_TOKEN="test-auth-token",
        TWILIO_FROM_NUMBER="+15005550006",
    )
    @patch("apps.accounts.verification._send_twilio_sms")
    def test_phone_code_has_a_five_attempt_limit(self, send_sms):
        send_phone_verification_code(self.user)
        issued_code = re.search(
            r"\b([0-9]{6})\b",
            send_sms.call_args.args[1],
        ).group(1)
        wrong_code = "000001" if issued_code != "000001" else "000002"
        for _ in range(5):
            with self.assertRaisesMessage(
                VerificationError,
                "verification code is incorrect",
            ):
                confirm_phone_verification(self.user, wrong_code)

        state = VerificationState.objects.get(user=self.user)
        self.assertEqual(state.phone_attempts, 5)
        with self.assertRaisesMessage(VerificationError, "Too many incorrect"):
            confirm_phone_verification(self.user, wrong_code)

    def test_phone_verification_requires_real_provider_credentials(self):
        with self.assertRaises(VerificationServiceUnavailable):
            send_phone_verification_code(self.user)
