from django.test import TestCase
from django.urls import reverse

from apps.bookings.models import Booking
from apps.payments.models import Payment, Refund
from apps.properties.models import Property
from django.contrib.auth import get_user_model
from core.models import ContactSubmission


User = get_user_model()


class ContactPageTests(TestCase):
    def test_contact_submission_is_stored(self):
        response = self.client.post(
            reverse("contact"),
            {
                "name": "A User",
                "email": "user@example.com",
                "subject": "Help",
                "message": "Please help.",
                "website": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            ContactSubmission.objects.filter(email="user@example.com").exists()
        )

    def test_contact_honeypot_rejects_spam(self):
        response = self.client.post(
            reverse("contact"),
            {
                "name": "Bot",
                "email": "bot@example.com",
                "subject": "Spam",
                "message": "Spam",
                "website": "filled",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(ContactSubmission.objects.exists())


class AdminDashboardTests(TestCase):
    def test_staff_dashboard_counts_refund_records_and_links_to_queues(self):
        admin = User.objects.create_user(
            username="dashboard-admin",
            email="dashboard-admin@example.com",
            password="StrongPassword123!",
            is_staff=True,
        )
        customer = User.objects.create_user(
            username="dashboard-customer",
            email="dashboard-customer@example.com",
            password="StrongPassword123!",
        )
        owner = User.objects.create_user(
            username="dashboard-owner",
            email="dashboard-owner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
        )
        property_obj = Property.objects.create(
            owner=owner,
            title="Admin Dashboard PG",
            slug="admin-dashboard-pg",
            description="Admin dashboard fixture.",
            property_type="SINGLE",
            monthly_rent="10000.00",
            token_amount="500.00",
            address="Main Road",
            city="Pune",
            pincode="411001",
            approval_status="APPROVED",
        )
        booking = Booking.objects.create(
            tenant=customer,
            property=property_obj,
            move_in_date="2027-01-01",
            rental_months=1,
            monthly_rent="10000.00",
            token_amount="500.00",
        )
        payment = Payment.objects.create(
            booking=booking,
            user=customer,
            payment_type="BOOKING_TOKEN",
            amount="500.00",
            status="SUCCESS",
            gateway_payment_id="pay_dashboard",
        )
        Refund.objects.create(
            original_payment=payment,
            booking=booking,
            amount="100.00",
            reason="Admin dashboard test",
            idempotency_key="admin-dashboard-refund",
        )
        self.client.force_login(admin)

        response = self.client.get(reverse("admin_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["booking_counts"]["total"], 1)
        self.assertEqual(response.context["refund_count"], 1)
        self.assertContains(
            response,
            reverse("admin:payments_refund_changelist"),
        )
        self.assertContains(
            response,
            reverse("admin:properties_property_changelist"),
        )
        for admin_url in (
            "admin:properties_propertyimage_changelist",
            "admin:properties_propertyownertransfer_changelist",
            "admin:rent_rentinvoice_changelist",
            "admin:rent_rentreminder_changelist",
            "admin:core_contactsubmission_changelist",
        ):
            with self.subTest(admin_url=admin_url):
                self.assertContains(response, reverse(admin_url))
