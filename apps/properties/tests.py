from io import BytesIO
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch, sentinel

from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from django.contrib import admin
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.properties.models import Favorite, Property, PropertyImage
from apps.properties.admin import PropertyAdmin
from apps.owners.models import OwnerProfile
from apps.bookings.models import Booking
from apps.reviews.models import Review


User = get_user_model()


@override_settings(CLOUDINARY_STORAGE_ENABLED=False)
class PublicPropertyTests(TestCase):
    def setUp(self):
        media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        self.media_root = Path(media_dir.name)
        media_settings = override_settings(MEDIA_ROOT=media_dir.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        self.owner = User.objects.create_user(
            username="propertyowner",
            email="propertyowner@example.com",
            password="StrongPassword123!",
            role=User.Role.OWNER,
            is_email_verified=True,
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

    def make_image(self, name="photo.png", image_format="PNG", color="red"):
        output = BytesIO()
        Image.new("RGB", (2, 2), color=color).save(output, format=image_format)
        content_types = {
            "JPEG": "image/jpeg",
            "PNG": "image/png",
            "WEBP": "image/webp",
        }
        return SimpleUploadedFile(
            name,
            output.getvalue(),
            content_type=content_types[image_format],
        )

    def property_form_data(self, title="New Pune PG"):
        return {
            "title": title,
            "description": "A comfortable place to stay.",
            "property_type": "DOUBLE",
            "gender": "ANY",
            "monthly_rent": "9000",
            "token_amount": "500",
            "address": "FC Road",
            "city": "Pune",
            "state": "Maharashtra",
            "pincode": "411004",
            "total_beds": "4",
            "available_beds": "2",
        }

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

    def test_district_is_searchable_and_displayed(self):
        self.approved.district = "Pune district"
        self.approved.save(update_fields=["district"])

        response = self.client.get(
            "/properties/",
            {"location": "Pune district"},
        )
        detail = self.client.get(f"/properties/{self.approved.slug}/")

        self.assertEqual(list(response.context["properties"]), [self.approved])
        self.assertContains(response, "Pune district")
        self.assertContains(detail, "Pune district")

    def test_listing_cards_show_full_details_and_only_approved_review_ratings(self):
        customer = User.objects.create_user(
            username="ratingcustomer",
            email="ratingcustomer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        Review.objects.create(
            tenant=customer,
            property=self.approved,
            rating=4,
            comment="Approved review",
            is_approved=True,
        )
        second_customer = User.objects.create_user(
            username="pendingreviewer",
            email="pendingreviewer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        Review.objects.create(
            tenant=second_customer,
            property=self.approved,
            rating=1,
            comment="Pending review",
            is_approved=False,
        )

        response = self.client.get("/properties/")

        self.assertContains(response, self.approved.address)
        self.assertContains(response, "Double Sharing Room")
        self.assertContains(response, "Wi-Fi")
        self.assertContains(response, "Food")
        self.assertContains(response, "4.0/5")
        self.assertContains(response, "(1 review)")
        self.assertNotContains(response, "Pending review")
        self.assertNotContains(response, "1.0/5")

    def test_missing_photos_and_reviews_use_clear_fallbacks(self):
        listing = self.client.get("/properties/")
        detail = self.client.get(
            f"/properties/{self.approved.slug}/"
        )

        self.assertContains(listing, "No property photo")
        self.assertContains(listing, "No reviews yet")
        self.assertContains(detail, "No reviews yet")

    def test_admin_save_generates_public_slug_for_legacy_blank_slug(self):
        self.approved.slug = ""
        self.approved.save(update_fields=["slug"])
        property_admin = PropertyAdmin(Property, admin.site)

        property_admin.save_model(
            request=SimpleNamespace(),
            obj=self.approved,
            form=None,
            change=True,
        )

        self.approved.refresh_from_db()
        self.assertEqual(self.approved.slug, "approved-pune-pg")
        self.assertEqual(
            self.client.get(
                f"/properties/{self.approved.slug}/"
            ).status_code,
            200,
        )

    def test_homepage_features_listings_and_uses_real_booking_counts_for_popular(self):
        self.approved.is_featured = True
        self.approved.save(update_fields=["is_featured"])
        customer = User.objects.create_user(
            username="popularcustomer",
            email="popularcustomer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        Booking.objects.create(
            tenant=customer,
            property=self.approved,
            move_in_date=date.today() + timedelta(days=7),
            monthly_rent=self.approved.monthly_rent,
            token_amount=self.approved.token_amount,
            status="CONFIRMED",
        )

        response = self.client.get("/")

        self.assertContains(response, "Featured PGs")
        self.assertContains(response, "Popular PGs")
        self.assertContains(response, self.approved.title)
        self.assertContains(response, "View All Rooms")
        self.assertContains(response, "No reviews yet")

    def test_homepage_does_not_invent_popular_listings(self):
        response = self.client.get("/")

        self.assertContains(response, "Popular PGs")
        self.assertContains(response, "No popular listings yet.")

    def test_customer_listing_card_offers_booking_for_available_property(self):
        customer = User.objects.create_user(
            username="bookcustomer",
            email="bookcustomer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.client.force_login(customer)

        response = self.client.get("/properties/")

        self.assertContains(response, "Book Now")
        self.assertContains(
            response,
            reverse("bookings:create", args=[self.approved.pk]),
        )

    def test_admin_can_assign_an_existing_photo_without_moving_original(self):
        source_dir = self.media_root / "properties"
        source_dir.mkdir()
        original = self.make_image("existing-room.png").read()
        source = source_dir / "existing-room.png"
        source.write_bytes(original)
        (source_dir / "z-duplicate-room.png").write_bytes(original)
        administrator = User.objects.create_superuser(
            username="mediaadmin",
            email="mediaadmin@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.client.force_login(administrator)
        assignment_url = reverse(
            "admin:properties_property_assign_existing_media"
        )

        page = self.client.get(assignment_url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "existing-room.png")
        self.assertNotContains(page, "z-duplicate-room.png")

        response = self.client.post(
            assignment_url,
            {
                "property": self.approved.pk,
                "media_files": ["properties/existing-room.png"],
                "cover_image": "properties/existing-room.png",
            },
        )

        self.assertRedirects(
            response,
            reverse("admin:properties_property_changelist"),
        )
        assigned = PropertyImage.objects.get(property=self.approved)
        self.assertTrue(assigned.is_primary)
        self.assertEqual(
            assigned.source_media_path,
            "properties/existing-room.png",
        )
        self.assertEqual(len(assigned.source_media_sha256), 64)
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue(assigned.image.storage.exists(assigned.image.name))
        self.assertNotContains(
            self.client.get(assignment_url),
            "existing-room.png",
        )

    def test_admin_can_assign_ten_photos_visible_in_search_and_detail_gallery(self):
        source_dir = self.media_root / "properties"
        source_dir.mkdir()
        colors = [
            "red",
            "blue",
            "green",
            "yellow",
            "purple",
            "orange",
            "black",
            "white",
            "cyan",
            "magenta",
        ]
        source_paths = []
        original_files = {}
        for index, color in enumerate(colors):
            name = f"room-{index}.png"
            relative_path = f"properties/{name}"
            content = self.make_image(name, color=color).read()
            (source_dir / name).write_bytes(content)
            source_paths.append(relative_path)
            original_files[relative_path] = content

        administrator = User.objects.create_superuser(
            username="galleryadmin",
            email="galleryadmin@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.client.force_login(administrator)
        assignment_url = reverse(
            "admin:properties_property_assign_existing_media"
        )
        response = self.client.post(
            assignment_url,
            {
                "property": self.approved.pk,
                "media_files": source_paths,
                "cover_image": source_paths[0],
            },
        )

        self.assertRedirects(
            response,
            reverse("admin:properties_property_changelist"),
        )
        images = list(
            PropertyImage.objects.filter(property=self.approved).order_by(
                "position"
            )
        )
        self.assertEqual(len(images), 10)
        self.assertEqual(sum(image.is_primary for image in images), 1)
        self.assertTrue(images[0].is_primary)
        self.assertEqual(
            {image.source_media_path for image in images},
            set(source_paths),
        )
        for relative_path, original in original_files.items():
            self.assertEqual(
                (self.media_root / relative_path).read_bytes(),
                original,
            )

        search_results = self.client.get("/properties/")
        detail = self.client.get(
            f"/properties/{self.approved.slug}/"
        )
        self.assertContains(search_results, "10 property photos")
        for image in images:
            with self.subTest(image=image.source_media_path):
                self.assertContains(search_results, image.image.url)
                self.assertContains(detail, image.image.url)

    def test_unavailable_or_sold_out_properties_are_not_publicly_visible(self):
        unavailable = Property.objects.create(
            owner=self.owner,
            title="Unavailable Pune PG",
            slug="unavailable-pune-pg",
            description="Not currently available.",
            property_type="SINGLE",
            monthly_rent=Decimal("7000.00"),
            token_amount=Decimal("500.00"),
            address="Aundh Road",
            city="Pune",
            pincode="411007",
            total_beds=1,
            available_beds=1,
            approval_status="APPROVED",
            is_available=False,
        )
        sold_out = Property.objects.create(
            owner=self.owner,
            title="Sold Out Pune PG",
            slug="sold-out-pune-pg",
            description="No beds remain.",
            property_type="SINGLE",
            monthly_rent=Decimal("7000.00"),
            token_amount=Decimal("500.00"),
            address="Kothrud Road",
            city="Pune",
            pincode="411038",
            total_beds=1,
            available_beds=0,
            approval_status="APPROVED",
        )

        listing = self.client.get("/properties/")
        self.assertNotContains(listing, unavailable.title)
        self.assertNotContains(listing, sold_out.title)
        self.assertEqual(
            self.client.get(f"/properties/{unavailable.slug}/").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/properties/{sold_out.slug}/").status_code,
            404,
        )

    def test_map_location_parameters_are_ignored_and_search_remains_available(self):
        response = self.client.get(
            "/properties/",
            {
                "near_lat": "19.7515",
                "near_lng": "75.7139",
                "radius_km": "10",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["properties"]), [self.approved])
        self.assertNotContains(response, "Search around map location")
        self.assertNotContains(response, 'name="near_lat"')
        self.assertNotContains(response, 'name="near_lng"')
        self.assertNotContains(response, 'name="radius_km"')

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
            is_email_verified=True,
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

        first_response = self.client.post(
            f"/properties/{self.approved.pk}/upload-image/",
            {
                "image": self.make_image("first.png"),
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
                "image": self.make_image("second.png"),
                "caption": "Room view",
            },
        )
        self.assertEqual(second_response.status_code, 302)
        second = PropertyImage.objects.get(caption="Room view")
        self.assertEqual(second.position, 1)

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                f"/properties/{self.approved.pk}/images/{first.pk}/delete/"
            )

        second.refresh_from_db()
        self.assertTrue(second.is_primary)
        self.assertFalse(image_storage.exists(first_image_name))

    def test_owner_can_create_listing_with_multiple_images_and_selected_cover(self):
        OwnerProfile.objects.create(
            user=self.owner,
            verification_status="APPROVED",
            is_verified=True,
        )
        self.client.force_login(self.owner)

        response = self.client.post(
            "/properties/add/",
            {
                **self.property_form_data(),
                "images": [
                    self.make_image("front.jpg", "JPEG"),
                    self.make_image("room.webp", "WEBP", color="blue"),
                ],
                "primary_image": "new-1",
            },
        )

        self.assertRedirects(response, "/owners/dashboard/")
        property_obj = Property.objects.get(title="New Pune PG")
        images = list(property_obj.images.order_by("position"))
        self.assertEqual(len(images), 2)
        self.assertEqual(images[0].position, 0)
        self.assertEqual(images[1].position, 1)
        self.assertFalse(images[0].is_primary)
        self.assertTrue(images[1].is_primary)
        self.assertEqual(property_obj.approval_status, "PENDING")

    def test_owner_must_provide_a_cover_photo_when_creating_listing(self):
        OwnerProfile.objects.create(
            user=self.owner,
            verification_status="APPROVED",
            is_verified=True,
        )
        self.client.force_login(self.owner)

        response = self.client.post(
            "/properties/add/",
            self.property_form_data("Listing without photos"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Upload a main cover photo")
        self.assertIn("images", response.context["image_form"].errors)
        self.assertFalse(Property.objects.filter(title="Listing without photos").exists())

    def test_photo_upload_rejects_invalid_content_extension_and_oversized_file(self):
        self.client.force_login(self.owner)
        valid_png = self.make_image("wrong-format.jpg").read()
        oversized_png = self.make_image("oversized.png").read()
        oversized_png += b"x" * (5 * 1024 * 1024 + 1 - len(oversized_png))
        uploads = (
            ("invalid.jpg", b"not an image"),
            ("wrong-format.jpg", valid_png),
            ("oversized.png", oversized_png),
        )

        for name, content in uploads:
            with self.subTest(name=name):
                response = self.client.post(
                    f"/properties/{self.approved.pk}/upload-image/",
                    {
                        "image": SimpleUploadedFile(
                            name,
                            content,
                            content_type="image/png",
                        ),
                        "caption": "",
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn("image", response.context["form"].errors)
                self.assertFalse(
                    PropertyImage.objects.filter(property=self.approved).exists()
                )

    def test_photo_count_limit_and_storage_backend_selection(self):
        storage = PropertyImage._meta.get_field("image").storage
        self.assertIs(storage._backend(), default_storage)
        cloudinary_storage = Mock(return_value=sentinel.cloudinary_storage)
        fake_cloudinary_module = SimpleNamespace(
            MediaCloudinaryStorage=cloudinary_storage,
        )
        with override_settings(CLOUDINARY_STORAGE_ENABLED=True):
            with patch.dict(
                "sys.modules",
                {"cloudinary_storage.storage": fake_cloudinary_module},
            ):
                self.assertIs(
                    storage._backend(),
                    sentinel.cloudinary_storage,
                )
            cloudinary_storage.assert_called_once_with()

        for position in range(10):
            PropertyImage.objects.create(
                property=self.approved,
                image=self.make_image(f"photo-{position}.png"),
                is_primary=(position == 0),
                position=position,
            )
        self.client.force_login(self.owner)
        response = self.client.post(
            f"/properties/{self.approved.pk}/upload-image/",
            {"image": self.make_image("eleventh-photo.png")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("image", response.context["form"].errors)
        self.assertEqual(PropertyImage.objects.filter(property=self.approved).count(), 10)

    def test_owner_can_replace_existing_photo(self):
        media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        media_settings = override_settings(MEDIA_ROOT=media_dir.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        image = PropertyImage.objects.create(
            property=self.approved,
            image=self.make_image("original.png"),
            is_primary=True,
            source_media_path="properties/original.png",
            source_media_sha256="a" * 64,
        )
        old_name = image.image.name
        storage = image.image.storage
        self.client.force_login(self.owner)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                f"/properties/{self.approved.pk}/images/{image.pk}/edit/",
                {
                    "image": self.make_image("replacement.jpeg", "JPEG"),
                    "caption": "Updated cover",
                    "is_primary": "on",
                },
            )

        self.assertRedirects(
            response,
            f"/properties/{self.approved.pk}/edit/",
        )
        image.refresh_from_db()
        self.assertTrue(image.is_primary)
        self.assertEqual(image.caption, "Updated cover")
        self.assertTrue(image.image.name.endswith(".jpeg"))
        self.assertEqual(image.source_media_path, "")
        self.assertEqual(image.source_media_sha256, "")
        self.assertFalse(storage.exists(old_name))
        self.approved.refresh_from_db()
        self.assertEqual(self.approved.approval_status, "PENDING")

    def test_property_edit_can_replace_remove_reorder_and_change_cover(self):
        media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        media_settings = override_settings(MEDIA_ROOT=media_dir.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        first = PropertyImage.objects.create(
            property=self.approved,
            image=self.make_image("old-front.png"),
            is_primary=True,
            position=0,
        )
        second = PropertyImage.objects.create(
            property=self.approved,
            image=self.make_image("old-room.png", color="blue"),
            position=1,
        )
        first_name = first.image.name
        image_storage = first.image.storage
        self.client.force_login(self.owner)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                f"/properties/{self.approved.pk}/edit/",
                {
                    **self.property_form_data("Updated Pune PG"),
                    "images": [self.make_image("replacement.webp", "WEBP")],
                    "remove_image": [str(first.pk)],
                    f"position_{second.pk}": "0",
                    "primary_image": "new-0",
                },
            )

        self.assertRedirects(response, "/owners/dashboard/")
        self.assertFalse(PropertyImage.objects.filter(pk=first.pk).exists())
        second.refresh_from_db()
        self.assertEqual(second.position, 0)
        self.assertFalse(second.is_primary)
        replacement = PropertyImage.objects.get(
            property=self.approved,
            image__endswith=".webp",
        )
        self.assertEqual(replacement.position, 1)
        self.assertTrue(replacement.is_primary)
        self.approved.refresh_from_db()
        self.assertEqual(self.approved.approval_status, "PENDING")
        self.assertFalse(image_storage.exists(first_name))

    def test_last_cover_cannot_be_deleted_and_other_users_cannot_manage_photos(self):
        image = PropertyImage.objects.create(
            property=self.approved,
            image=self.make_image("cover.png"),
            is_primary=True,
        )
        other_owner = User.objects.create_user(
            username="otherowner",
            email="otherowner@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        self.client.force_login(other_owner)

        denied_upload = self.client.post(
            f"/properties/{self.approved.pk}/upload-image/",
            {"image": self.make_image("unauthorized.png")},
        )
        denied_delete = self.client.post(
            f"/properties/{self.approved.pk}/images/{image.pk}/delete/"
        )
        self.assertEqual(denied_upload.status_code, 404)
        self.assertEqual(denied_delete.status_code, 404)
        self.assertTrue(PropertyImage.objects.filter(pk=image.pk).exists())

        self.client.force_login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                f"/properties/{self.approved.pk}/images/{image.pk}/delete/"
            )
        self.assertRedirects(response, f"/properties/{self.approved.pk}/edit/")
        self.assertTrue(PropertyImage.objects.filter(pk=image.pk).exists())

    def test_approved_public_pages_and_admin_show_uploaded_photos(self):
        image = PropertyImage.objects.create(
            property=self.approved,
            image=self.make_image("approved-cover.png"),
            is_primary=True,
        )
        secondary = PropertyImage.objects.create(
            property=self.approved,
            image=self.make_image("approved-room.png", color="blue"),
            position=1,
        )

        for url in ("/", "/properties/", f"/properties/{self.approved.slug}/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, image.image.url)
                self.assertContains(response, secondary.image.url)
        detail = self.client.get(f"/properties/{self.approved.slug}/")
        self.assertContains(detail, secondary.image.url)
        self.assertEqual(
            self.client.get("/properties/pending-pune-pg/").status_code,
            404,
        )

        self.client.force_login(self.owner)
        owner_dashboard = self.client.get(reverse("owners:dashboard"))
        self.assertEqual(owner_dashboard.status_code, 200)
        self.assertContains(owner_dashboard, image.image.url)

        customer = User.objects.create_user(
            username="dashboard-customer",
            email="dashboard-customer@example.com",
            password="StrongPassword123!",
            is_email_verified=True,
        )
        booking = Booking.objects.create(
            tenant=customer,
            property=self.approved,
            move_in_date=date.today() + timedelta(days=30),
            monthly_rent=self.approved.monthly_rent,
            token_amount=self.approved.token_amount,
        )
        self.client.force_login(customer)
        customer_dashboard = self.client.get(reverse("customers:dashboard"))
        self.assertEqual(customer_dashboard.status_code, 200)
        self.assertContains(customer_dashboard, image.image.url)
        self.approved.is_available = False
        self.approved.save(update_fields=["is_available"])
        booking_list = self.client.get(reverse("bookings:my_bookings"))
        booking_detail = self.client.get(
            reverse("bookings:detail", args=[booking.pk])
        )
        self.assertContains(booking_list, image.image.url)
        self.assertContains(booking_detail, image.image.url)

        admin_user = User.objects.create_superuser(
            username="photo-admin",
            email="photo-admin@example.com",
            password="StrongPassword123!",
        )
        self.client.force_login(admin_user)
        admin_response = self.client.get(
            reverse("admin:properties_property_changelist")
        )
        self.assertEqual(admin_response.status_code, 200)
        self.assertContains(admin_response, image.image.url)
        self.assertContains(admin_response, 'target="_blank"')
        pending = Property.objects.get(slug="pending-pune-pg")
        pending_photo = PropertyImage.objects.create(
            property=pending,
            image=self.make_image("pending-review.png"),
            is_primary=True,
        )
        pending_review = self.client.get(
            reverse("admin:properties_property_change", args=[pending.pk])
        )
        self.assertContains(pending_review, pending_photo.image.url)
