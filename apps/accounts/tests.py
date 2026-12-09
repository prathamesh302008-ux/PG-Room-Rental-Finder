from datetime import timedelta
from io import StringIO
import re
import smtplib
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.owners.models import OwnerProfile
from apps.accounts.models import LoginOTPState, VerificationState
from apps.accounts.verification import (
    VerificationError,
    VerificationServiceUnavailable,
    confirm_email_verification,
    confirm_login_otp,
    confirm_password_reset_otp,
    send_email_verification,
    send_login_otp,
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
        user = User.objects.get(email="new@example.com")
        self.assertTrue(user.username)
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertTrue(user.check_password("StrongPassword123!"))
        self.assertFalse(user.is_email_verified)
        self.assertFalse(hasattr(user, "owner_profile"))
        self.assertEqual(response.url, "/verification/email/pending/")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[0].body).group(1)
        verified = self.client.post(
            "/verification/email/confirm/",
            {"code": code},
            follow=True,
        )
        self.assertContains(verified, "Your email address has been verified.")
        self.assertNotIn("_auth_user_id", self.client.session)
        user.refresh_from_db()
        self.assertTrue(user.is_email_verified)
        login_challenge = self.client.post(
            "/login/",
            {"email": user.email, "password": "StrongPassword123!"},
        )
        self.assertRedirects(
            login_challenge,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        login_code = re.search(
            r"\b([0-9]{6})\b",
            mail.outbox[-1].body,
        ).group(1)
        self.client.post("/login/verify/", {"code": login_code})
        self.assertEqual(
            str(self.client.session["_auth_user_id"]),
            str(user.pk),
        )

    def test_registration_without_phone_only_requires_name_email_and_password(self):
        response = self.client.post(
            "/register/",
            {
                "first_name": "New",
                "last_name": "Customer",
                "email": "no-phone@example.com",
                "password1": "StrongPassword123!",
                "password2": "StrongPassword123!",
            },
        )

        self.assertEqual(response.status_code, 302)
        user = User.objects.get(email="no-phone@example.com")
        self.assertIsNone(user.phone)
        self.assertFalse(user.is_email_verified)
        self.assertEqual(len(mail.outbox), 1)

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

        self.assertEqual(response.status_code, 404)

        homepage = self.client.get("/")
        self.assertNotContains(homepage, "Owner Registration")
        admin_registration = self.client.get("/admin/register/")
        self.assertEqual(admin_registration.status_code, 302)
        self.assertIn("/admin/login/", admin_registration.url)

    def test_phone_otp_web_routes_and_dashboard_controls_are_removed(self):
        user = User.objects.create_user(
            username="no-phone-otp",
            email="no-phone-otp@example.com",
            phone="9876543210",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.client.force_login(user)

        for path in (
            "/verification/phone/send/",
            "/verification/phone/confirm/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path).status_code, 404)

        dashboard = self.client.get("/customers/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertNotContains(dashboard, "verification code")
        self.assertNotContains(dashboard, "Verify mobile number")

    def test_customer_can_login_with_email_and_password(self):
        user = User.objects.create_user(
            username="email-login-customer",
            email="email-login@example.com",
            password="CustomerLogin!2026X",
            is_email_verified=True,
        )

        response = self.client.post(
            "/login/",
            {"email": user.email.upper(), "password": "CustomerLogin!2026X"},
        )

        self.assertRedirects(
            response,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        blocked_dashboard = self.client.get("/customers/dashboard/")
        self.assertRedirects(
            blocked_dashboard,
            "/login/?next=/customers/dashboard/",
            fetch_redirect_response=False,
        )
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        completed = self.client.post(
            "/login/verify/",
            {"code": code},
            follow=True,
        )
        self.assertTemplateUsed(completed, "tenants/dashboard.html")
        dashboard = self.client.get("/dashboard/")
        self.assertRedirects(
            dashboard,
            "/customers/dashboard/",
            fetch_redirect_response=False,
        )

    @patch(
        "apps.accounts.verification.secrets.randbelow",
        side_effect=[123456, 234567],
    )
    def test_web_login_resend_replaces_code_without_authenticating(self, randbelow):
        user = User.objects.create_user(
            username="login-resend-customer",
            email="login-resend@example.com",
            password="CustomerLogin!2026X",
            is_email_verified=True,
        )
        challenge = self.client.post(
            "/login/",
            {"email": user.email, "password": "CustomerLogin!2026X"},
        )
        self.assertRedirects(
            challenge,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        first_code = re.search(r"\b([0-9]{6})\b", mail.outbox[0].body).group(1)
        state = user.login_otp_state
        state.last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["last_sent_at"])

        resent = self.client.post("/login/verify/resend/")
        self.assertRedirects(
            resent,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        second_code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        self.assertNotEqual(first_code, second_code)
        self.assertNotIn("_auth_user_id", self.client.session)

        rejected = self.client.post(
            "/login/verify/",
            {"code": first_code},
        )
        self.assertRedirects(
            rejected,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        verified = self.client.post(
            "/login/verify/",
            {"code": second_code},
        )
        self.assertRedirects(
            verified,
            "/dashboard/",
            fetch_redirect_response=False,
        )
        self.assertEqual(str(self.client.session["_auth_user_id"]), str(user.pk))

    @patch(
        "apps.accounts.views.send_login_otp",
        side_effect=VerificationServiceUnavailable("Mail unavailable."),
    )
    def test_web_login_email_delivery_failure_does_not_authenticate(self, send_otp):
        user = User.objects.create_user(
            username="login-mail-failure",
            email="login-mail-failure@example.com",
            password="CustomerLogin!2026X",
            is_email_verified=True,
        )
        response = self.client.post(
            "/login/",
            {"email": user.email, "password": "CustomerLogin!2026X"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mail unavailable.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unverified_customer_login_directs_to_verification_page(self):
        user = User.objects.create_user(
            username="unverified-login-customer",
            email="unverified-login@example.com",
            password="CustomerLogin!2026X",
        )

        response = self.client.post(
            "/login/",
            {"email": user.email, "password": "CustomerLogin!2026X"},
        )

        self.assertRedirects(
            response,
            "/verification/email/pending/",
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unverified_customer_cannot_view_dashboard_or_customer_features(self):
        user = User.objects.create_user(
            username="unverified-feature-gate",
            email="unverified-feature-gate@example.com",
            password="CustomerLogin!2026X",
        )
        self.client.force_login(user)

        dashboard = self.client.get("/customers/dashboard/")
        self.assertRedirects(
            dashboard,
            "/verification/email/pending/",
            fetch_redirect_response=False,
        )
        pending = self.client.get("/verification/email/pending/")
        self.assertContains(pending, "Please verify your email address.")

        favorites = self.client.get("/properties/favorites/")
        self.assertRedirects(
            favorites,
            "/verification/email/pending/",
            fetch_redirect_response=False,
        )

    def test_admin_dashboard_does_not_require_email_verification(self):
        admin = User.objects.create_superuser(
            username="unverified-flag-admin",
            email="unverified-flag-admin@example.com",
            password="AdminLogin!2026X",
            role=User.Role.ADMIN,
        )
        self.client.force_login(admin)

        response = self.client.get("/admin-dashboard/")

        self.assertEqual(response.status_code, 200)

    def test_dashboard_pages_hide_titles_and_greetings_but_keep_nav_links(self):
        customer = User.objects.create_user(
            username="private-customer",
            email="private-customer@example.com",
            password="CustomerLogin!2026X",
            first_name="Private Customer",
            is_email_verified=True,
        )
        owner = User.objects.create_user(
            username="private-owner",
            email="private-owner@example.com",
            password="OwnerLogin!2026X",
            first_name="Private Owner",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        admin = User.objects.create_superuser(
            username="private-admin",
            email="private-admin@example.com",
            password="AdminLogin!2026X",
            first_name="Private Admin",
            role=User.Role.ADMIN,
        )
        dashboards = (
            (
                customer,
                "/customers/dashboard/",
                "Customer Dashboard",
                '<a href="/customers/dashboard/">Customer Dashboard</a>',
            ),
            (
                owner,
                "/owners/dashboard/",
                "Owner Dashboard",
                '<a href="/owners/dashboard/">Owner Dashboard</a>',
            ),
            (
                admin,
                "/admin-dashboard/",
                "Admin Dashboard",
                '<a href="/admin-dashboard/">Admin Dashboard</a>',
            ),
        )

        for user, path, title, nav_link in dashboards:
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(
                    response,
                    f"<h1>{title}</h1>",
                    html=True,
                )
                self.assertNotContains(response, "Welcome,")
                self.assertContains(response, nav_link, html=True)

    def test_success_messages_dismiss_after_five_seconds_but_errors_persist(self):
        customer = User.objects.create_user(
            username="message-customer",
            email="message-customer@example.com",
            password="CustomerLogin!2026X",
            is_email_verified=True,
        )
        challenge = self.client.post(
            "/login/",
            {"email": customer.email, "password": "CustomerLogin!2026X"},
        )
        self.assertRedirects(
            challenge,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        success = self.client.post(
            "/login/verify/",
            {"code": code},
            follow=True,
        )
        self.assertContains(success, 'data-dismiss-after="5000"')
        self.assertContains(success, "success-message")
        self.assertNotContains(
            self.client.get("/customers/dashboard/"),
            "Login successful.",
        )

        self.client.logout()
        error = self.client.post(
            "/login/",
            {"email": customer.email, "password": "incorrect-password"},
        )
        self.assertContains(error, "Invalid email or password.")
        self.assertContains(
            error,
            '<p class="error">Invalid email or password.</p>',
            html=True,
        )

    def test_owner_login_by_email_reaches_owner_dashboard(self):
        owner = User.objects.create_user(
            username="email-login-owner",
            email="email-owner@example.com",
            password="OwnerLogin!2026X",
            role=User.Role.OWNER,
            is_email_verified=True,
        )

        response = self.client.post(
            "/login/",
            {"email": owner.email, "password": "OwnerLogin!2026X"},
        )

        self.assertRedirects(
            response,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        verified = self.client.post(
            "/login/verify/",
            {"code": code},
            follow=True,
        )
        self.assertEqual(verified.status_code, 200)
        self.assertTemplateUsed(verified, "owners/dashboard.html")

    def test_admin_login_by_email_reaches_admin_dashboard(self):
        admin = User.objects.create_superuser(
            username="email-login-admin",
            email="email-admin@example.com",
            password="AdminLogin!2026X",
            role=User.Role.ADMIN,
        )

        response = self.client.post(
            "/login/",
            {"email": admin.email, "password": "AdminLogin!2026X"},
        )

        self.assertRedirects(
            response,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        verified = self.client.post(
            "/login/verify/",
            {"code": code},
            follow=True,
        )
        self.assertEqual(verified.status_code, 200)
        self.assertTemplateUsed(verified, "core/admin_dashboard.html")

    def test_django_admin_login_requires_email_otp_before_session(self):
        admin = User.objects.create_superuser(
            username="django-admin-otp",
            email="django-admin-otp@example.com",
            password="AdminLogin!2026X",
        )

        response = self.client.post(
            "/admin/login/?next=/admin/",
            {"email": admin.email, "password": "AdminLogin!2026X"},
        )
        self.assertRedirects(
            response,
            "/login/verify/",
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get("/admin/").status_code, 302)

        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        verified = self.client.post(
            "/login/verify/",
            {"code": code},
        )
        self.assertRedirects(
            verified,
            "/admin/",
            fetch_redirect_response=False,
        )
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        self.assertEqual(str(self.client.session["_auth_user_id"]), str(admin.pk))

    def test_navbar_links_removed_but_property_browsing_remains(self):
        homepage = self.client.get("/")
        self.assertNotContains(homepage, ">Search PG</a>")
        self.assertNotContains(homepage, ">PG Categories</a>")
        self.assertContains(homepage, "Explore PG Categories")
        self.assertContains(homepage, "Browse all rooms")
        self.assertEqual(self.client.get("/properties/").status_code, 200)

    def test_login_form_does_not_accept_username_in_place_of_email(self):
        user = User.objects.create_user(
            username="username-login",
            email="username-login@example.com",
            password="CustomerLogin!2026X",
        )

        response = self.client.post(
            "/login/",
            {"username": user.username, "password": "CustomerLogin!2026X"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_customer_cannot_create_owner_account(self):
        customer = User.objects.create_user(
            username="owner-creation-blocked",
            email="owner-creation-blocked@example.com",
            password="CustomerLogin!2026X",
        )
        self.client.force_login(customer)

        response = self.client.get("/owners/admin/create/")

        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_owner_with_pending_verification(self):
        media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        with override_settings(MEDIA_ROOT=media_dir.name):
            admin = User.objects.create_superuser(
                username="owner-creator-admin",
                email="owner-creator-admin@example.com",
                password="AdminLogin!2026X",
                role=User.Role.ADMIN,
            )
            self.client.force_login(admin)

            response = self.client.post(
                "/owners/admin/create/",
                {
                    "username": "admin-created-owner",
                    "first_name": "Created",
                    "last_name": "Owner",
                    "email": "created-owner@example.com",
                    "phone": "9876543210",
                    "password1": "OwnerAccess!2026Strong",
                    "password2": "OwnerAccess!2026Strong",
                    "business_name": "Owner Business",
                    "address": "Pune",
                    "city": "Pune",
                    "pincode": "411001",
                    "identity_document": SimpleUploadedFile(
                        "owner-id.pdf",
                        b"test identity document",
                        content_type="application/pdf",
                    ),
                },
            )

        self.assertRedirects(response, "/admin-dashboard/", fetch_redirect_response=False)
        owner = User.objects.get(username="admin-created-owner")
        self.assertEqual(owner.role, User.Role.OWNER)
        self.assertTrue(owner.check_password("OwnerAccess!2026Strong"))
        self.assertFalse(owner.is_email_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [owner.email])
        profile = OwnerProfile.objects.get(user=owner)
        self.assertEqual(profile.verification_status, "PENDING")
        self.assertFalse(profile.is_verified)

    def test_admin_created_owner_verifies_email_without_admin_approval(self):
        admin = User.objects.create_superuser(
            username="otp-owner-creator",
            email="otp-owner-creator@example.com",
            password="AdminLogin!2026X",
            role=User.Role.ADMIN,
        )
        self.client.force_login(admin)
        media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        with override_settings(MEDIA_ROOT=media_dir.name):
            self.client.post(
                "/owners/admin/create/",
                {
                    "username": "otp-owner",
                    "first_name": "OTP",
                    "last_name": "Owner",
                    "email": "otp-owner@example.com",
                    "phone": "9876543210",
                    "password1": "OwnerAccess!2026Strong",
                    "password2": "OwnerAccess!2026Strong",
                    "business_name": "Owner Business",
                    "address": "Pune",
                    "city": "Pune",
                    "pincode": "411001",
                    "identity_document": SimpleUploadedFile(
                        "owner-id.pdf",
                        b"test identity document",
                        content_type="application/pdf",
                    ),
                },
            )
        owner = User.objects.get(username="otp-owner")
        code = re.search(r"\b([0-9]{6})\b", mail.outbox[-1].body).group(1)
        self.client.force_login(owner)
        self.assertRedirects(
            self.client.get("/properties/add/"),
            "/verification/email/pending/",
            fetch_redirect_response=False,
        )

        response = self.client.post(
            "/verification/email/confirm/",
            {"code": code},
            follow=True,
        )

        self.assertContains(response, "Your email address has been verified.")
        owner.refresh_from_db()
        profile = OwnerProfile.objects.get(user=owner)
        self.assertTrue(owner.is_email_verified)
        self.assertEqual(profile.verification_status, "PENDING")
        self.assertFalse(profile.is_verified)
        self.assertRedirects(
            self.client.get("/properties/add/"),
            "/login/?next=/properties/add/",
            fetch_redirect_response=False,
        )

    def test_admin_owner_creation_respects_existing_single_owner(self):
        User.objects.create_user(
            username="existing-owner",
            email="existing-owner@example.com",
            password="ExistingOwner!2026",
            role=User.Role.OWNER,
        )
        admin = User.objects.create_superuser(
            username="existing-owner-admin",
            email="existing-owner-admin@example.com",
            password="AdminLogin!2026X",
            role=User.Role.ADMIN,
        )
        self.client.force_login(admin)

        response = self.client.get("/owners/admin/create/")

        self.assertRedirects(response, "/admin-dashboard/", fetch_redirect_response=False)

    def test_django_admin_user_form_cannot_edit_platform_roles(self):
        admin = User.objects.create_superuser(
            username="readonly-role-admin",
            email="readonly-role-admin@example.com",
            password="AdminLogin!2026X",
            role=User.Role.ADMIN,
        )
        customer = User.objects.create_user(
            username="readonly-role-customer",
            email="readonly-role-customer@example.com",
            password="CustomerLogin!2026X",
        )
        self.client.force_login(admin)

        response = self.client.get(
            f"/admin/accounts/user/{customer.pk}/change/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="role"')
        self.assertNotContains(response, 'name="is_staff"')
        self.assertNotContains(response, 'name="is_superuser"')

    @patch.dict(
        "os.environ",
        {
            "PLATFORM_ADMIN_USERNAME": "configured-admin",
            "PLATFORM_ADMIN_EMAIL": "configured-admin@example.com",
            "PLATFORM_ADMIN_PASSWORD": "A9!kZ4vP2xQ7mN5s",
        },
    )
    def test_platform_admin_command_creates_one_admin_idempotently(self):
        call_command("provision_platform_admin", stdout=StringIO())

        admin = User.objects.get(username="configured-admin")
        self.assertEqual(admin.email, "configured-admin@example.com")
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.check_password("A9!kZ4vP2xQ7mN5s"))

        call_command("provision_platform_admin", stdout=StringIO())
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)

    @patch.dict(
        "os.environ",
        {
            "PLATFORM_ADMIN_USERNAME": "",
            "PLATFORM_ADMIN_EMAIL": "",
            "PLATFORM_ADMIN_PASSWORD": "",
        },
    )
    def test_platform_admin_command_requires_environment_credentials(self):
        with self.assertRaises(CommandError):
            call_command("provision_platform_admin")

    def test_only_staff_can_view_admin_dashboard(self):
        response = self.client.get("/admin-dashboard/")
        self.assertEqual(response.status_code, 302)

        staff = User.objects.create_user(
            username="platformadmin",
            email="platformadmin@example.com",
            password="StrongPassword123!",
            is_staff=True,
            is_email_verified=True,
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

    def request_factory(self):
        return RequestFactory().get("/", HTTP_HOST="testserver")

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_login_otp_is_hashed_single_use_and_creates_no_session_before_verify(
        self,
        send_mail,
    ):
        self.user.is_email_verified = True
        self.user.save(update_fields=["is_email_verified"])
        challenge_id = send_login_otp(self.user)
        code = re.search(
            r"\b([0-9]{6})\b",
            send_mail.call_args.args[1],
        ).group(1)
        state = LoginOTPState.objects.get(user=self.user)
        self.assertEqual(len(state.otp_digest), 64)
        self.assertNotEqual(state.otp_digest, code)
        self.assertEqual(len(state.challenge_digest), 64)
        remaining = state.expires_at - timezone.now()
        self.assertLessEqual(remaining, timedelta(minutes=5))
        self.assertGreater(remaining, timedelta(minutes=4, seconds=59))
        self.assertNotIn("_auth_user_id", self.client.session)

        verified_user = confirm_login_otp(challenge_id, code)

        self.assertEqual(verified_user.pk, self.user.pk)
        state.refresh_from_db()
        self.assertEqual(state.challenge_digest, "")
        self.assertEqual(state.otp_digest, "")
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_login_otp(challenge_id, code)

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_expired_login_otp_and_five_incorrect_attempts_are_rejected(
        self,
        send_mail,
    ):
        self.user.is_email_verified = True
        self.user.save(update_fields=["is_email_verified"])
        challenge_id = send_login_otp(self.user)
        code = re.search(
            r"\b([0-9]{6})\b",
            send_mail.call_args.args[1],
        ).group(1)
        state = LoginOTPState.objects.get(user=self.user)
        state.expires_at = timezone.now() - timedelta(seconds=1)
        state.save(update_fields=["expires_at"])
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_login_otp(challenge_id, code)

        state.last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["last_sent_at"])
        challenge_id = send_login_otp(self.user)
        code = re.search(
            r"\b([0-9]{6})\b",
            send_mail.call_args.args[1],
        ).group(1)
        wrong_code = "000000" if code != "000000" else "000001"
        for invalid_code in ("bad", wrong_code, wrong_code, wrong_code, wrong_code):
            with self.assertRaisesMessage(
                VerificationError,
                "invalid or expired",
            ):
                confirm_login_otp(challenge_id, invalid_code)
        state.refresh_from_db()
        self.assertEqual(state.attempts, 5)
        self.assertEqual(state.challenge_digest, "")
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_login_otp(challenge_id, code)

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_login_otp_cooldown_hourly_limit_and_resend_invalidation(
        self,
        send_mail,
    ):
        self.user.is_email_verified = True
        self.user.save(update_fields=["is_email_verified"])
        first_challenge = send_login_otp(self.user)
        first_code = re.search(
            r"\b([0-9]{6})\b",
            send_mail.call_args.args[1],
        ).group(1)
        with self.assertRaisesMessage(VerificationError, "Wait at least 60 seconds"):
            send_login_otp(self.user, enforce_cooldown=True)

        state = LoginOTPState.objects.get(user=self.user)
        state.last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["last_sent_at"])
        second_challenge = send_login_otp(
            self.user,
            enforce_cooldown=True,
        )
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_login_otp(first_challenge, first_code)
        self.assertNotEqual(first_challenge, second_challenge)

        for _ in range(4):
            state.last_sent_at = timezone.now() - timedelta(seconds=61)
            state.save(update_fields=["last_sent_at"])
            send_login_otp(self.user, enforce_cooldown=True)
            state.refresh_from_db()
        state.last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["last_sent_at"])
        with self.assertRaisesMessage(VerificationError, "hourly"):
            send_login_otp(self.user, enforce_cooldown=True)
        self.assertEqual(send_mail.call_count, 6)

    @patch(
        "apps.accounts.verification.send_mail",
        side_effect=smtplib.SMTPException("SMTP unavailable"),
    )
    def test_login_email_delivery_failure_invalidates_challenge(self, send_mail):
        from apps.accounts.verification import VerificationServiceUnavailable

        self.user.is_email_verified = True
        self.user.save(update_fields=["is_email_verified"])
        with self.assertRaises(VerificationServiceUnavailable):
            send_login_otp(self.user)
        state = LoginOTPState.objects.get(user=self.user)
        self.assertEqual(state.challenge_digest, "")
        self.assertEqual(state.otp_digest, "")
        self.assertIsNone(state.expires_at)

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_email_otp_is_hashed_single_use_and_verifies_account(self, send_mail):
        send_email_verification(self.user, self.request_factory())

        body = send_mail.call_args.args[1]
        code = re.search(r"\b([0-9]{6})\b", body).group(1)
        state = VerificationState.objects.get(user=self.user)
        self.assertEqual(len(state.email_otp_digest), 64)
        self.assertNotEqual(state.email_otp_digest, code)
        self.assertNotIn("http://", body)
        self.assertNotIn("https://", body)
        remaining = state.email_verification_expires_at - timezone.now()
        self.assertLessEqual(remaining, timedelta(minutes=5))
        self.assertGreater(remaining, timedelta(minutes=4, seconds=59))
        verified_user = confirm_email_verification(self.user, code)

        self.assertEqual(verified_user.pk, self.user.pk)
        self.user.refresh_from_db()
        state.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)
        self.assertEqual(state.email_otp_digest, "")
        with self.assertRaisesMessage(
            VerificationError,
            "invalid or expired",
        ):
            confirm_email_verification(self.user, code)
        with self.assertRaisesMessage(
            VerificationError,
            "already verified",
        ):
            send_email_verification(self.user, self.request_factory())

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_expired_email_otp_is_rejected(self, send_mail):
        send_email_verification(self.user, self.request_factory())
        body = send_mail.call_args.args[1]
        code = re.search(r"\b([0-9]{6})\b", body).group(1)
        state = VerificationState.objects.get(user=self.user)
        state.email_verification_expires_at = timezone.now() - timedelta(seconds=1)
        state.save(update_fields=["email_verification_expires_at"])

        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_email_verification(self.user, code)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_resend_invalidates_previous_otp_and_new_otp_is_single_use(
        self,
        send_mail,
    ):
        send_email_verification(self.user, self.request_factory())
        first_body = send_mail.call_args.args[1]
        first_code = re.search(r"\b([0-9]{6})\b", first_body).group(1)

        state = self.user.verification_state
        state.email_last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["email_last_sent_at"])
        self.client.force_login(self.user)
        response = self.client.post("/verification/email/send/")

        self.assertRedirects(
            response,
            "/verification/email/pending/",
            fetch_redirect_response=False,
        )
        self.assertEqual(send_mail.call_count, 2)
        new_body = send_mail.call_args.args[1]
        new_code = re.search(r"\b([0-9]{6})\b", new_body).group(1)
        self.assertNotEqual(first_code, new_code)
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_email_verification(self.user, first_code)
        verified_user = confirm_email_verification(self.user, new_code)
        self.assertEqual(verified_user.pk, self.user.pk)
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_email_verification(self.user, new_code)

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_verification_view_shows_success_and_rejects_reuse(self, send_mail):
        send_email_verification(self.user, self.request_factory())
        body = send_mail.call_args.args[1]
        code = re.search(r"\b([0-9]{6})\b", body).group(1)
        self.client.force_login(self.user)

        response = self.client.get(
            "/verification/email/pending/",
        )
        self.assertContains(response, "6-digit verification code")
        response = self.client.post(
            "/verification/email/confirm/",
            {"code": code},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your email address has been verified.")
        self.client.force_login(self.user)
        reused = self.client.post(
            "/verification/email/confirm/",
            {"code": code},
            follow=True,
        )
        self.assertContains(reused, "invalid or expired")

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_incorrect_otp_attempts_are_limited(self, send_mail):
        send_email_verification(self.user, self.request_factory())
        code = re.search(
            r"\b([0-9]{6})\b",
            send_mail.call_args.args[1],
        ).group(1)
        wrong_code = "000000" if code != "000000" else "000001"

        for _ in range(5):
            with self.assertRaisesMessage(
                VerificationError,
                "invalid or expired",
            ):
                confirm_email_verification(self.user, wrong_code)
        with self.assertRaisesMessage(VerificationError, "Too many incorrect"):
            confirm_email_verification(self.user, code)
        state = VerificationState.objects.get(user=self.user)
        self.assertEqual(state.email_otp_attempts, 5)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    @patch("apps.accounts.verification.send_mail", return_value=1)
    def test_send_cooldown_and_hourly_limit(self, send_mail):
        send_email_verification(self.user, self.request_factory())
        with self.assertRaisesMessage(VerificationError, "Wait at least 60 seconds"):
            send_email_verification(self.user, self.request_factory())

        state = self.user.verification_state
        for _ in range(5):
            state.email_last_sent_at = timezone.now() - timedelta(seconds=61)
            state.save(update_fields=["email_last_sent_at"])
            send_email_verification(self.user, self.request_factory())
            state.refresh_from_db()

        state.email_last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["email_last_sent_at"])
        with self.assertRaisesMessage(VerificationError, "hourly"):
            send_email_verification(self.user, self.request_factory())
        self.assertEqual(send_mail.call_count, 6)

    @patch(
        "apps.accounts.verification.send_mail",
        side_effect=smtplib.SMTPException("SMTP unavailable"),
    )
    def test_email_delivery_failure_does_not_leave_a_usable_otp(self, send_mail):
        from apps.accounts.verification import VerificationServiceUnavailable

        with self.assertRaises(VerificationServiceUnavailable):
            send_email_verification(self.user, self.request_factory())
        state = self.user.verification_state
        self.assertEqual(state.email_otp_digest, "")
        self.assertIsNone(state.email_verification_expires_at)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_email_verified)

    def test_phone_number_remains_contact_information_without_verification_state(self):
        self.assertEqual(self.user.phone, "9876543210")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountPasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="reset-customer",
            email="reset-customer@example.com",
            password="OriginalPassword!2026",
            is_email_verified=True,
        )

    def request_reset(self, user=None, client=None):
        user = user or self.user
        client = client or self.client
        response = client.post(
            reverse("accounts:password_reset_request"),
            {"email": user.email},
        )
        self.assertRedirects(
            response,
            reverse("accounts:password_reset_otp"),
            fetch_redirect_response=False,
        )
        code = re.search(
            r"\b([0-9]{6})\b",
            mail.outbox[-1].body,
        ).group(1) if mail.outbox else None
        return client.session.get("password_reset_challenge"), code

    def verify_reset_code(self, challenge_id, code, client=None):
        client = client or self.client
        response = client.post(
            reverse("accounts:password_reset_otp"),
            {"code": code},
        )
        self.assertRedirects(
            response,
            reverse("accounts:password_reset_new"),
            fetch_redirect_response=False,
        )
        return response

    def test_existing_and_unknown_emails_receive_the_same_reset_response(self):
        responses = []
        for email in (self.user.email, "not-registered@example.com"):
            client = Client()
            response = client.post(
                reverse("accounts:password_reset_request"),
                {"email": email},
                follow=True,
            )
            self.assertEqual(response.status_code, 200)
            self.assertTemplateUsed(
                response,
                "accounts/password_reset_otp.html",
            )
            self.assertContains(
                response,
                "If an account exists",
            )
            responses.append(response.status_code)

        self.assertEqual(responses, [200, 200])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])

    def test_password_reset_code_verification_consumes_code_and_sets_password(self):
        challenge_id, code = self.request_reset()
        state = VerificationState.objects.get(user=self.user)
        self.assertEqual(len(state.password_reset_otp_digest), 64)
        self.assertNotEqual(state.password_reset_otp_digest, code)
        self.assertNotIn(code, str(state.password_reset_otp_digest))

        self.verify_reset_code(challenge_id, code)
        self.assertNotIn("_auth_user_id", self.client.session)
        state.refresh_from_db()
        self.assertEqual(state.password_reset_otp_digest, "")
        self.assertEqual(state.password_reset_challenge_digest, "")
        self.assertEqual(len(state.password_reset_session_digest), 64)
        self.assertNotEqual(
            state.password_reset_session_digest,
            self.client.session["password_reset_session_token"],
        )

        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_password_reset_otp(challenge_id, code)

        mismatch = self.client.post(
            reverse("accounts:password_reset_new"),
            {
                "new_password1": "ChangedPassword!2026",
                "new_password2": "DifferentPassword!2026",
            },
        )
        self.assertEqual(mismatch.status_code, 200)
        self.assertIn("new_password2", mismatch.context["form"].errors)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("OriginalPassword!2026"))

        replacement = "ReplacementPassword!2026"
        reset = self.client.post(
            reverse("accounts:password_reset_new"),
            {
                "new_password1": replacement,
                "new_password2": replacement,
            },
        )
        self.assertRedirects(
            reset,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(replacement))
        self.assertFalse(self.user.check_password("OriginalPassword!2026"))
        self.assertNotIn("_auth_user_id", self.client.session)
        state.refresh_from_db()
        self.assertEqual(state.password_reset_session_digest, "")
        self.assertIsNone(state.password_reset_session_expires_at)

        old_login = self.client.post(
            reverse("accounts:login"),
            {
                "email": self.user.email,
                "password": "OriginalPassword!2026",
            },
        )
        self.assertContains(old_login, "Invalid email or password.")
        new_login = self.client.post(
            reverse("accounts:login"),
            {"email": self.user.email, "password": replacement},
        )
        self.assertRedirects(
            new_login,
            reverse("accounts:login_otp"),
            fetch_redirect_response=False,
        )

    def test_expired_password_reset_code_is_rejected(self):
        challenge_id, code = self.request_reset()
        state = VerificationState.objects.get(user=self.user)
        state.password_reset_expires_at = timezone.now() - timedelta(seconds=1)
        state.save(update_fields=["password_reset_expires_at"])

        response = self.client.post(
            reverse("accounts:password_reset_otp"),
            {"code": code},
            follow=True,
        )

        self.assertContains(response, "incorrect or expired")
        self.assertNotIn("password_reset_session_token", self.client.session)
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_password_reset_otp(challenge_id, code)

    def test_incorrect_password_reset_codes_are_limited_to_five_attempts(self):
        challenge_id, code = self.request_reset()
        wrong_code = "000000" if code != "000000" else "000001"

        for _ in range(5):
            self.client.post(
                reverse("accounts:password_reset_otp"),
                {"code": wrong_code},
            )
        state = VerificationState.objects.get(user=self.user)
        self.assertEqual(state.password_reset_attempts, 5)
        self.assertEqual(state.password_reset_otp_digest, "")
        self.assertEqual(state.password_reset_challenge_digest, "")
        self.assertNotIn("password_reset_session_token", self.client.session)

        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_password_reset_otp(challenge_id, code)

    @patch(
        "apps.accounts.verification.secrets.randbelow",
        side_effect=[123456, 234567],
    )
    def test_password_reset_resend_cooldown_replaces_previous_code(
        self,
        randbelow,
    ):
        challenge_id, first_code = self.request_reset()
        self.client.post(reverse("accounts:password_reset_resend"))
        self.assertEqual(len(mail.outbox), 1)

        state = VerificationState.objects.get(user=self.user)
        state.password_reset_last_sent_at = timezone.now() - timedelta(seconds=61)
        state.save(update_fields=["password_reset_last_sent_at"])
        session = self.client.session
        session["password_reset_last_request_at"] = int(
            timezone.now().timestamp()
        ) - 61
        session.save()

        resent = self.client.post(reverse("accounts:password_reset_resend"))
        self.assertRedirects(
            resent,
            reverse("accounts:password_reset_otp"),
            fetch_redirect_response=False,
        )
        self.assertEqual(len(mail.outbox), 2)
        second_code = re.search(
            r"\b([0-9]{6})\b",
            mail.outbox[-1].body,
        ).group(1)
        self.assertNotEqual(first_code, second_code)
        with self.assertRaisesMessage(VerificationError, "invalid or expired"):
            confirm_password_reset_otp(challenge_id, first_code)

        self.verify_reset_code(challenge_id, second_code)

    def test_password_reset_invalidates_api_tokens_and_pending_login_codes(self):
        token = Token.objects.create(user=self.user)
        LoginOTPState.objects.create(
            user=self.user,
            challenge_digest="a" * 64,
            otp_digest="b" * 64,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        challenge_id, code = self.request_reset()
        self.verify_reset_code(challenge_id, code)
        replacement = "ReplacementPassword!2026"
        self.client.post(
            reverse("accounts:password_reset_new"),
            {
                "new_password1": replacement,
                "new_password2": replacement,
            },
        )

        self.assertFalse(Token.objects.filter(pk=token.pk).exists())
        login_state = LoginOTPState.objects.get(user=self.user)
        self.assertEqual(login_state.challenge_digest, "")
        self.assertEqual(login_state.otp_digest, "")
        self.assertIsNone(login_state.expires_at)

    def test_password_reset_works_for_customer_owner_and_admin_accounts(self):
        owner = User.objects.create_user(
            username="reset-owner",
            email="reset-owner@example.com",
            password="OriginalPassword!2026",
            role=User.Role.OWNER,
            is_email_verified=True,
        )
        admin = User.objects.create_superuser(
            username="reset-admin",
            email="reset-admin@example.com",
            password="OriginalPassword!2026",
            role=User.Role.ADMIN,
        )

        for user in (self.user, owner, admin):
            with self.subTest(role=user.role):
                client = Client()
                challenge_id, code = self.request_reset(user, client)
                self.verify_reset_code(challenge_id, code, client)
                replacement = f"Updated!2026{user.pk}Strong"
                response = client.post(
                    reverse("accounts:password_reset_new"),
                    {
                        "new_password1": replacement,
                        "new_password2": replacement,
                    },
                )
                self.assertRedirects(
                    response,
                    reverse("accounts:login"),
                    fetch_redirect_response=False,
                )
                user.refresh_from_db()
                self.assertTrue(user.check_password(replacement))

    def test_reset_request_form_is_csrf_protected(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse("accounts:password_reset_request"),
            {"email": self.user.email},
        )
        self.assertEqual(response.status_code, 403)
