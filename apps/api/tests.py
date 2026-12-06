from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.bookings.models import Booking
from apps.properties.models import Property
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
        )
        self.owner = User.objects.create_user(
            username="api-owner",
            email="api-owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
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

    def test_login_and_logout_issue_and_revoke_token(self):
        response = self.client.post(
            "/api/auth/login/",
            {
                "username": self.customer.username,
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        token = response.data["token"]
        self.assertTrue(Token.objects.filter(key=token).exists())

        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        response = self.client.post("/api/auth/logout/", {}, format="json")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Token.objects.filter(key=token).exists())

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
