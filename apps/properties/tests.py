from io import BytesIO
import tempfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from PIL import Image

from apps.properties.models import Favorite, Property, PropertyImage
from apps.owners.models import OwnerProfile


User = get_user_model()


class PublicPropertyTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="propertyowner",
            email="propertyowner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
        )
        self.approved = Property.objects.create(
            owner=self.owner,
            title="Approved Pune PG",
            slug="approved-pune-pg",
            description="An approved listing.",
            property_type="DOUBLE",
            monthly_rent=Decimal("9000.00"),
            token_amount=Decimal("500.00"),
            address="FC Road",
            city="Pune",
            pincode="411004",
            total_beds=4,
            available_beds=2,
            approval_status="APPROVED",
            has_food=True,
            has_wifi=True,
        )
        Property.objects.create(
            owner=self.owner,
            title="Pending Pune PG",
            slug="pending-pune-pg",
            description="A pending listing.",
            property_type="SINGLE",
            monthly_rent=Decimal("7000.00"),
            token_amount=Decimal("500.00"),
            address="Baner Road",
            city="Pune",
            pincode="411045",
            approval_status="PENDING",
        )

    def test_search_filters_public_listings_and_rent(self):
        response = self.client.get(
            "/properties/",
            {"location": "FC Road", "min_rent": "8000", "food": "yes"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["properties"]),
            [self.approved],
        )

    def test_search_filters_by_selected_facility(self):
        response = self.client.get(
            "/properties/",
            {"facility": ["wifi"]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["properties"]),
            [self.approved],
        )

    def test_non_finite_rent_filters_are_rejected_without_failing_search(self):
        for value in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value):
                response = self.client.get(
                    "/properties/",
                    {"min_rent": value},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    list(response.context["properties"]),
                    [self.approved],
                )
                self.assertContains(response, "must be a valid")

    def test_public_detail_shows_approved_property_only(self):
        response = self.client.get(
            f"/properties/{self.approved.slug}/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Approved Pune PG")

        pending = self.client.get("/properties/pending-pune-pg/")
        self.assertEqual(pending.status_code, 404)

    def test_customer_can_save_and_remove_a_property(self):
        customer = User.objects.create_user(
            username="savedcustomer",
            email="savedcustomer@example.com",
            password="StrongPassword123!",
        )
        self.client.force_login(customer)

        response = self.client.post(
            f"/properties/favorites/{self.approved.pk}/toggle/"
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Favorite.objects.filter(user=customer, property=self.approved).exists()
        )

        saved = self.client.get("/properties/favorites/")
        self.assertEqual(saved.status_code, 200)
        self.assertContains(saved, "Approved Pune PG")

        self.client.post(f"/properties/favorites/{self.approved.pk}/toggle/")
        self.assertFalse(
            Favorite.objects.filter(user=customer, property=self.approved).exists()
        )

    def test_unverified_owner_cannot_add_a_property(self):
        OwnerProfile.objects.create(
            user=self.owner,
            verification_status="PENDING",
            is_verified=False,
        )
        self.client.force_login(self.owner)

        response = self.client.get("/properties/add/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/owners/dashboard/")

    def test_owner_image_upload_preserves_order_and_promotes_primary_on_delete(self):
        media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        media_settings = override_settings(MEDIA_ROOT=media_dir.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        self.client.force_login(self.owner)

        def image_file(name):
            output = BytesIO()
            Image.new("RGB", (2, 2), color="red").save(output, format="PNG")
            return SimpleUploadedFile(
                name,
                output.getvalue(),
                content_type="image/png",
            )

        first_response = self.client.post(
            f"/properties/{self.approved.pk}/upload-image/",
            {
                "image": image_file("first.png"),
                "caption": "Front view",
                "is_primary": "on",
            },
        )
        self.assertEqual(first_response.status_code, 302)
        first = PropertyImage.objects.get(property=self.approved)
        self.assertTrue(first.is_primary)
        first_image_name = first.image.name
        image_storage = first.image.storage

        second_response = self.client.post(
            f"/properties/{self.approved.pk}/upload-image/",
            {
                "image": image_file("second.png"),
                "caption": "Room view",
            },
        )
        self.assertEqual(second_response.status_code, 302)
        second = PropertyImage.objects.get(caption="Room view")
        self.assertEqual(second.position, 1)

        self.client.post(
            f"/properties/{self.approved.pk}/images/{first.pk}/delete/"
        )

        second.refresh_from_db()
        self.assertTrue(second.is_primary)
        self.assertFalse(image_storage.exists(first_image_name))
