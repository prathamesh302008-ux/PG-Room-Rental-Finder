from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.properties.models import PropertyImage


class Command(BaseCommand):
    help = "Copy active and legacy property images to Cloudinary without deleting local originals."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report available files without uploading or changing records.",
        )

    def handle(self, *args, **options):
        if not settings.USE_CLOUDINARY_STORAGE:
            raise CommandError(
                "Enable USE_CLOUDINARY_STORAGE before changing image references."
            )
        if not all(
            (
                settings.CLOUDINARY_CLOUD_NAME,
                settings.CLOUDINARY_API_KEY,
                settings.CLOUDINARY_API_SECRET,
            )
        ):
            raise CommandError("Configure all Cloudinary credentials first.")

        from cloudinary_storage.storage import MediaCloudinaryStorage

        local_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
        cloud_storage = MediaCloudinaryStorage()
        active_files = list(
            PropertyImage.objects.exclude(image="").values_list(
                "pk",
                "image",
            )
        )
        legacy_files = []
        if "properties_propertyimage" in connection.introspection.table_names():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id, image FROM properties_propertyimage "
                    "WHERE image IS NOT NULL AND image <> '' ORDER BY id"
                )
                legacy_files = cursor.fetchall()

        records = [
            ("active", row_id, name) for row_id, name in active_files
        ] + [
            ("legacy", row_id, name) for row_id, name in legacy_files
        ]
        missing = [name for _, _, name in records if not local_storage.exists(name)]
        if missing:
            raise CommandError(
                "Local media files are missing; no database references were changed: "
                + ", ".join(sorted(set(missing)))
            )
        if options["dry_run"]:
            self.stdout.write(
                f"Dry run: {len(records)} property image record(s) reference local media."
            )
            return

        moved = 0
        with transaction.atomic():
            for kind, row_id, name in records:
                if cloud_storage.exists(name):
                    cloud_name = name
                else:
                    with local_storage.open(name, "rb") as source:
                        cloud_name = cloud_storage.save(name, source)
                if kind == "active":
                    image = PropertyImage.objects.select_for_update().get(
                        pk=row_id
                    )
                    image.image.name = cloud_name
                    image.save(update_fields=["image"])
                else:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "UPDATE properties_propertyimage SET image = %s "
                            "WHERE id = %s",
                            [cloud_name, row_id],
                        )
                moved += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Updated {moved} image reference(s). Local source files were retained."
            )
        )
