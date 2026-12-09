from io import BytesIO, StringIO
from pathlib import Path
import tempfile

from django.core.management import call_command
from django.test import TransactionTestCase, override_settings
from PIL import Image

from apps.accounts.models import User
from apps.owners.models import OwnerProfile
from apps.properties.models import Property, PropertyImage


@override_settings(CLOUDINARY_STORAGE_ENABLED=False)
class SetupPlatformCommandTests(TransactionTestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.backup_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.addCleanup(self.backup_directory.cleanup)
        self.media_root = Path(self.media_directory.name)
        self.owner = User.objects.create_user(
            username="setupowner",
            email="setupowner@example.com",
            password="SecurePassword123!",
            role=User.Role.OWNER,
        )
        OwnerProfile.objects.create(
            user=self.owner,
            is_verified=True,
            verification_status="APPROVED",
        )
        self.property = Property.objects.create(
            owner=self.owner,
            title="Boys PG",
            slug="boys-pg",
            description="A listing with verified source details.",
            property_type="SINGLE",
            gender="BOYS",
            monthly_rent="9000.00",
            token_amount="500.00",
            address="Verified road",
            city="Pune",
            state="Maharashtra",
            pincode="411004",
        )

    def make_photo(self, relative_path, image_format="JPEG", color="blue"):
        output = BytesIO()
        Image.new("RGB", (160, 120), color=color).save(
            output,
            format=image_format,
        )
        path = self.media_root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(output.getvalue())
        return path.read_bytes()

    def run_setup(self, *arguments):
        output = StringIO()
        call_command(
            "setup_pg_platform",
            "--backup-dir",
            self.backup_directory.name,
            *arguments,
            stdout=output,
        )
        return output.getvalue()

    def test_exact_property_match_is_backed_up_assigned_once_and_preserves_source(self):
        with override_settings(MEDIA_ROOT=str(self.media_root)):
            original = self.make_photo("properties/boys-pg-bedroom.jpeg")
            first_run = self.run_setup()
            self.assertIn("New photo associations created: 1", first_run)
            self.assertIn("Database backup:", first_run)
            self.assertEqual(len(list(Path(self.backup_directory.name).iterdir())), 1)

            image = PropertyImage.objects.get(property=self.property)
            self.assertTrue(image.is_primary)
            self.assertEqual(
                image.source_media_path,
                "properties/boys-pg-bedroom.jpeg",
            )
            self.assertEqual(
                (self.media_root / "properties" / "boys-pg-bedroom.jpeg").read_bytes(),
                original,
            )

            second_run = self.run_setup()
            self.assertIn("New photo associations created: 0", second_run)
            self.assertEqual(PropertyImage.objects.filter(property=self.property).count(), 1)
            self.assertEqual(len(list(Path(self.backup_directory.name).iterdir())), 2)

    def test_ambiguous_or_mismatched_images_are_not_assigned(self):
        with override_settings(MEDIA_ROOT=str(self.media_root)):
            self.make_photo("properties/girls-pg-room.png", image_format="PNG")
            self.make_photo("properties/boys-pg-double-room.jpeg")

            output = self.run_setup()

            self.assertIn("Distinct valid room/property photos: 2", output)
            self.assertIn("New photo associations created: 0", output)
            self.assertIn("no unique full property-name match", output)
            self.assertIn(
                "does not match the legacy schema",
                output,
            )
            self.assertFalse(PropertyImage.objects.filter(property=self.property).exists())
            self.assertEqual(Property.objects.count(), 1)
            self.assertEqual(User.objects.count(), 1)

    def test_photo_match_is_skipped_when_multiple_properties_share_the_name(self):
        Property.objects.create(
            owner=self.owner,
            title=self.property.title,
            slug="boys-pg-duplicate-listing",
            description="A second listing with the same name.",
            property_type="SINGLE",
            gender="BOYS",
            monthly_rent="10000.00",
            token_amount="500.00",
            address="Another verified road",
            city="Pune",
            pincode="411004",
        )
        with override_settings(MEDIA_ROOT=str(self.media_root)):
            self.make_photo("properties/boys-pg-bedroom.jpeg")

            output = self.run_setup()

            self.assertIn("New photo associations created: 0", output)
            self.assertFalse(PropertyImage.objects.exists())

    def test_dry_run_does_not_create_backup_or_associations(self):
        with override_settings(MEDIA_ROOT=str(self.media_root)):
            self.make_photo("properties/boys-pg-room.jpeg")

            output = self.run_setup("--dry-run")

            self.assertIn("Dry run: no backup or database/media changes made.", output)
            self.assertFalse(list(Path(self.backup_directory.name).iterdir()))
            self.assertFalse(PropertyImage.objects.filter(property=self.property).exists())

    def test_jpeg_and_jpg_extensions_are_valid_room_photo_formats(self):
        with override_settings(MEDIA_ROOT=str(self.media_root)):
            self.make_photo("properties/boys-pg-bedroom.jpg")
            self.make_photo("properties/boys-pg-kitchen.jpeg", color="green")

            output = self.run_setup("--dry-run")

            self.assertIn("Valid image files (JPEG/JPG/PNG/WEBP): 2", output)
            self.assertIn("Distinct valid room/property photos: 2", output)
