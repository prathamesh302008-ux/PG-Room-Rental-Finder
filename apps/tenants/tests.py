import re
from datetime import timedelta

from django.contrib.auth import authenticate, get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import VerificationState
from apps.accounts.verification import VerificationError, confirm_email_verification


User = get_user_model()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class CustomerEmailChangeTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="email-change-customer",
            email="current@example.com",
            password="CustomerLogin!2026X",
            is_email_verified=True,
        )
        self.client.force_login(self.customer)

    def change_email(self, new_email="new-address@example.com", confirm=None):
        return self.client.post(
            reverse("customers:request_email_change"),
            {
                "new_email": new_email,
                "confirm_email": confirm or new_email,
            },
        )

    def code_from_latest_email(self):
        return re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)

    def test_change_updates_login_email_only_after_single_use_otp(self):
        response = self.change_email()

        self.assertRedirects(
            response,
            reverse("customers:profile"),
            fetch_redirect_response=False,
        )
        self.customer.refresh_from_db()
        state = VerificationState.objects.get(user=self.customer)
        self.assertEqual(self.customer.email, "current@example.com")
        self.assertTrue(self.customer.is_email_verified)
        self.assertEqual(
            authenticate(
                email="current@example.com",
                password="CustomerLogin!2026X",
            ),
            self.customer,
        )
        self.assertEqual(state.pending_email_change, "new-address@example.com")
        self.assertEqual(
            state.email_verification_address,
            "new-address@example.com",
        )
        self.assertEqual(len(state.email_otp_digest), 64)
        self.assertNotEqual(
            state.email_otp_digest,
            self.code_from_latest_email(),
        )
        self.assertEqual(mail.outbox[-1].to, ["new-address@example.com"])

        code = self.code_from_latest_email()
        response = self.client.post(
            reverse("accounts:verify_email"),
            {"code": code},
        )

        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        state.refresh_from_db()
        self.assertEqual(self.customer.email, "new-address@example.com")
        self.assertTrue(self.customer.is_email_verified)
        self.assertEqual(
            authenticate(
                email="new-address@example.com",
                password="CustomerLogin!2026X",
            ),
            self.customer,
        )
        self.assertIsNone(
            authenticate(
                email="current@example.com",
                password="CustomerLogin!2026X",
            )
        )
        self.assertEqual(state.pending_email_change, "")
        self.assertEqual(state.email_otp_digest, "")
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_email_verification(self.customer, code)

    def test_profile_shows_current_email_and_password_update_option(self):
        response = self.client.get(reverse("customers:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "current@example.com")
        self.assertContains(response, "Change Email Address")
        self.assertContains(response, "Update Password")

    def test_duplicate_email_is_rejected_without_sending_a_code(self):
        User.objects.create_user(
            username="email-change-existing",
            email="taken@example.com",
            password="CustomerLogin!2026X",
        )

        response = self.change_email("taken@example.com")

        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "already registered", status_code=400)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, "current@example.com")
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_or_mismatched_email_addresses_are_rejected(self):
        response = self.change_email(
            "not-an-email",
            confirm="not-an-email",
        )
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "valid email", status_code=400)

        response = self.change_email(
            "first@example.com",
            confirm="different@example.com",
        )
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "do not match", status_code=400)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_taken_after_request_is_rejected_at_confirmation(self):
        self.change_email()
        code = self.code_from_latest_email()
        User.objects.create_user(
            username="claimed-email-after-request",
            email="new-address@example.com",
            password="CustomerLogin!2026X",
        )

        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_email_verification(self.customer, code)

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, "current@example.com")

    def test_expired_otp_does_not_change_email_and_can_be_resent(self):
        self.change_email()
        state = VerificationState.objects.get(user=self.customer)
        first_code = self.code_from_latest_email()
        state.email_verification_expires_at = timezone.now() - timedelta(seconds=1)
        state.email_last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(
            update_fields=[
                "email_verification_expires_at",
                "email_last_sent_at",
            ]
        )

        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_email_verification(self.customer, first_code)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, "current@example.com")

        self.client.post(reverse("customers:resend_email_change_verification"))
        resent_code = self.code_from_latest_email()
        self.assertNotEqual(first_code, resent_code)
        confirmed_user = confirm_email_verification(self.customer, resent_code)
        self.assertEqual(confirmed_user.email, "new-address@example.com")

    def test_invalid_otp_does_not_change_email(self):
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_email_verification(self.customer, "123456")

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, "current@example.com")

    def test_email_change_request_cannot_target_another_customer(self):
        other_customer = User.objects.create_user(
            username="other-email-change-customer",
            email="other@example.com",
            password="CustomerLogin!2026X",
            is_email_verified=True,
        )

        response = self.client.post(
            reverse("customers:request_email_change"),
            {
                "user_id": other_customer.pk,
                "new_email": "attacker-controlled@example.com",
                "confirm_email": "attacker-controlled@example.com",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        other_customer.refresh_from_db()
        self.assertEqual(self.customer.email, "current@example.com")
        self.assertEqual(other_customer.email, "other@example.com")
        self.assertEqual(
            self.customer.verification_state.pending_email_change,
            "attacker-controlled@example.com",
        )

    def test_non_customer_cannot_submit_email_change(self):
        owner = User.objects.create_user(
            username="email-change-owner",
            email="owner@example.com",
            password="OwnerLogin!2026X",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        self.client.force_login(owner)

        response = self.change_email("owner-new@example.com")

        self.assertEqual(response.status_code, 403)
        owner.refresh_from_db()
        self.assertEqual(owner.email, "owner@example.com")
