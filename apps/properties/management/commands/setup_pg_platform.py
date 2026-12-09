import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone as datetime_timezone
from pathlib import Path
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, transaction
from django.utils.text import slugify
from PIL import Image, UnidentifiedImageError

from apps.owners.models import OwnerProfile
from apps.properties.forms import (
    ALLOWED_PROPERTY_IMAGE_FORMATS,
    MAX_PROPERTY_IMAGES,
    MAX_PROPERTY_IMAGE_SIZE,
)
from apps.properties.models import Property, PropertyImage


MIN_PHOTO_EDGE = 64
MAX_IMAGE_PIXELS = 40_000_000
PROPERTY_PHOTO_PATH_TOKENS = {
    "bathroom",
    "bathrooms",
    "bedroom",
    "bedrooms",
    "kitchen",
    "kitchens",
    "pg",
    "properties",
    "property",
    "room",
    "rooms",
}
GENERIC_PROPERTY_NAME_TOKENS = {
    "and",
    "at",
    "for",
    "in",
    "of",
    "pg",
    "property",
    "room",
    "the",
}


def _tokens(value):
    return set(re.findall(r"[a-z0-9]+", (value or "").casefold()))


def _is_room_photo_path(relative_path):
    path_tokens = _tokens(relative_path.replace("\\", "/"))
    return bool(path_tokens & PROPERTY_PHOTO_PATH_TOKENS)


def _inspect_media_file(path, media_root):
    expected_format = ALLOWED_PROPERTY_IMAGE_FORMATS.get(path.suffix.lower())
    if expected_format is None:
        return None

    resolved_path = path.resolve()
    if media_root not in resolved_path.parents:
        return {
            "path": path,
            "valid": False,
            "reason": "file resolves outside the media directory",
        }
    try:
        size = resolved_path.stat().st_size
        with Image.open(resolved_path) as image:
            actual_format = image.format
            width, height = image.size
            image.verify()
    except (
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ) as error:
        return {"path": path, "valid": False, "reason": type(error).__name__}

    if actual_format != expected_format:
        return {
            "path": path,
            "valid": False,
            "reason": f"extension expects {expected_format}; content is {actual_format}",
        }

    relative_path = path.relative_to(media_root).as_posix()
    return {
        "path": path,
        "relative_path": relative_path,
        "valid": True,
        "size": size,
        "sha256": _sha256_file(resolved_path),
        "width": width,
        "height": height,
        "is_room_photo": (
            _is_room_photo_path(relative_path)
            and min(width, height) >= MIN_PHOTO_EDGE
            and width * height <= MAX_IMAGE_PIXELS
            and size <= MAX_PROPERTY_IMAGE_SIZE
        ),
    }


def _sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _database_backup_path(backup_dir):
    timestamp = datetime.now(datetime_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = "sqlite3" if connection.vendor == "sqlite" else "dump"
    return backup_dir / f"pg-platform-{timestamp}-{uuid4().hex[:8]}.{suffix}"


def _create_database_backup(backup_dir):
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = _database_backup_path(backup_dir)

    if connection.vendor == "sqlite":
        connection.ensure_connection()
        destination = sqlite3.connect(str(backup_path))
        try:
            connection.connection.backup(destination)
        except (OSError, sqlite3.Error):
            destination.close()
            backup_path.unlink(missing_ok=True)
            raise
        destination.close()
        return backup_path

    if connection.vendor != "postgresql":
        raise CommandError(
            f"Automatic database backups are not supported for "
            f"{connection.vendor!r}; no platform data was changed."
        )

    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        raise CommandError(
            "pg_dump is required to back up PostgreSQL; no platform data was changed."
        )

    database = connection.settings_dict
    environment = os.environ.copy()
    if database.get("PASSWORD"):
        environment["PGPASSWORD"] = database["PASSWORD"]
    options = database.get("OPTIONS", {})
    if options.get("sslmode"):
        environment["PGSSLMODE"] = str(options["sslmode"])
    arguments = [pg_dump, "--format=custom", "--file", str(backup_path)]
    for key, option in (
        ("HOST", "--host"),
        ("PORT", "--port"),
        ("USER", "--username"),
        ("NAME", "--dbname"),
    ):
        if database.get(key):
            arguments.extend((option, str(database[key])))
    try:
        subprocess.run(
            arguments,
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        backup_path.unlink(missing_ok=True)
        detail = getattr(error, "stderr", "") or str(error)
        raise CommandError(
            f"PostgreSQL backup failed; no platform data was changed: {detail.strip()}"
        ) from error
    return backup_path


def _property_name_tokens(property_obj):
    return _tokens(property_obj.title) - GENERIC_PROPERTY_NAME_TOKENS


def _category_conflicts(name_tokens, property_obj):
    if (
        (property_obj.gender == "BOYS" and "girls" in name_tokens)
        or (property_obj.gender == "GIRLS" and "boys" in name_tokens)
    ):
        return True

    image_room_types = {
        "single": "SINGLE",
        "double": "DOUBLE",
        "triple": "TRIPLE",
        "four": "FOUR",
        "private": "PRIVATE",
    }
    return any(
        token in name_tokens and room_type != property_obj.property_type
        for token, room_type in image_room_types.items()
    )


def _candidate_matches_property(candidate, property_obj):
    title_tokens = _property_name_tokens(property_obj)
    if not title_tokens:
        return False
    name_tokens = _tokens(Path(candidate["relative_path"]).stem)
    return (
        title_tokens.issubset(name_tokens)
        and not _category_conflicts(name_tokens, property_obj)
    )


def _read_stored_image(image):
    if not image.image:
        return None
    try:
        with image.image.storage.open(image.image.name, "rb") as stored:
            content = stored.read()
        with Image.open(ContentFile(content)) as decoded:
            expected_format = ALLOWED_PROPERTY_IMAGE_FORMATS.get(
                Path(image.image.name).suffix.lower()
            )
            if (
                decoded.format != expected_format
                or decoded.width * decoded.height > MAX_IMAGE_PIXELS
            ):
                return None
            decoded.verify()
        return content
    except (
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ):
        return None


def _missing_property_details(property_obj, matched_images):
    missing = []
    required_values = (
        ("title", property_obj.title),
        ("description", property_obj.description),
        ("monthly_rent", property_obj.monthly_rent),
        ("token_amount", property_obj.token_amount),
        ("address", property_obj.address),
        ("city", property_obj.city),
        ("state", property_obj.state),
        ("pincode", property_obj.pincode),
        ("property_type", property_obj.property_type),
    )
    missing.extend(name for name, value in required_values if not value)
    if property_obj.monthly_rent is not None and property_obj.monthly_rent <= 0:
        missing.append("positive monthly_rent")
    if property_obj.token_amount is not None and property_obj.token_amount <= 0:
        missing.append("positive token_amount")
    if property_obj.total_beds < 1:
        missing.append("total_beds")
    if property_obj.available_beds > property_obj.total_beds:
        missing.append("available_beds")

    owner = property_obj.owner
    if owner.role != "OWNER":
        missing.append("owner role is not OWNER")
    profile = OwnerProfile.objects.filter(user=owner).first()
    if (
        profile is None
        or not profile.is_verified
        or profile.verification_status != "APPROVED"
    ):
        missing.append("verified Owner profile")
    if not matched_images:
        missing.append("verified property photo")
    if not property_obj.district:
        missing.append("district")
    missing.append("amenities lack a verified/unknown state")
    return missing


class Command(BaseCommand):
    help = (
        "Back up the database, safely inspect platform records and media, "
        "and apply only verifiable property-data improvements."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Inspect and report only; do not back up or change records.",
        )
        parser.add_argument(
            "--backup-dir",
            default=str(settings.BASE_DIR / "backups"),
            help="Directory for the pre-change database backup.",
        )

    def handle(self, *args, **options):
        media_root = Path(settings.MEDIA_ROOT).resolve()
        scanned_files = [
            path
            for path in media_root.rglob("*")
            if path.is_file()
        ] if media_root.is_dir() else []
        media_inventory = [
            record
            for path in scanned_files
            if (
                record := _inspect_media_file(path, media_root)
            ) is not None
        ]
        valid_records = [record for record in media_inventory if record["valid"]]
        room_photos_by_hash = {}
        for record in valid_records:
            if record["is_room_photo"]:
                room_photos_by_hash.setdefault(record["sha256"], record)
        room_photos = list(room_photos_by_hash.values())

        properties = list(
            Property.objects.select_related("owner").prefetch_related("images")
        )
        database_inventory = [
            (
                model._meta.label,
                model._base_manager.count(),
            )
            for model in apps.get_models()
            if model._meta.managed and not model._meta.proxy
        ]
        legacy_counts = {}
        existing_tables = set(connection.introspection.table_names())
        legacy_pending_count = None
        with connection.cursor() as cursor:
            for table in ("properties_property", "properties_propertyimage"):
                if table in existing_tables:
                    cursor.execute(f'SELECT COUNT(*) FROM "{table}"')
                    legacy_counts[table] = cursor.fetchone()[0]
            if "properties_property" in existing_tables:
                legacy_columns = {
                    column.name
                    for column in connection.introspection.get_table_description(
                        cursor,
                        "properties_property",
                    )
                }
                if {"status", "is_approved"}.issubset(legacy_columns):
                    cursor.execute(
                        "SELECT COUNT(*) FROM properties_property "
                        "WHERE lower(status) = 'pending' AND is_approved = 0"
                    )
                    legacy_pending_count = cursor.fetchone()[0]
        valid_attached = {}
        attached_by_hash = {}
        broken_attached = []
        for property_obj in properties:
            valid_attached[property_obj.pk] = []
            for image in property_obj.images.all():
                content = _read_stored_image(image)
                if content is None:
                    broken_attached.append((property_obj, image.image.name))
                    continue
                digest = hashlib.sha256(content).hexdigest()
                attached_by_hash.setdefault(digest, image)
                valid_attached[property_obj.pk].append((image, digest))

        plans = []
        matched_by_property = {property_obj.pk: [] for property_obj in properties}
        assigned_source_paths = set()
        for candidate in room_photos:
            try:
                relative_path = candidate["path"].relative_to(media_root).as_posix()
            except ValueError:
                continue
            if len(relative_path) > 255:
                continue
            matching_properties = [
                property_obj
                for property_obj in properties
                if _candidate_matches_property(candidate, property_obj)
            ]
            if len(matching_properties) != 1:
                continue
            property_obj = matching_properties[0]
            matched_by_property[property_obj.pk].append(candidate)
            assigned_source_paths.add(relative_path)
            if (
                candidate["sha256"] in attached_by_hash
                or PropertyImage.objects.filter(
                    source_media_path=relative_path
                ).exists()
            ):
                continue
            if property_obj.images.count() + sum(
                plan["property"].pk == property_obj.pk for plan in plans
            ) >= MAX_PROPERTY_IMAGES:
                continue
            plans.append({"property": property_obj, "candidate": candidate})

        property_image_review = []
        for property_obj in properties:
            for image, _digest in valid_attached[property_obj.pk]:
                source_name = image.source_media_path or image.image.name
                name_tokens = _tokens(Path(source_name).stem)
                if _category_conflicts(name_tokens, property_obj):
                    property_image_review.append(
                        (property_obj, source_name, "category conflicts with listing")
                    )
                elif not _candidate_matches_property(
                    {"relative_path": source_name}, property_obj
                ):
                    property_image_review.append(
                        (property_obj, source_name, "listing match is not verifiable")
                    )

        missing_by_property = {
            property_obj.pk: _missing_property_details(
                property_obj,
                matched_by_property[property_obj.pk],
            )
            for property_obj in properties
        }
        slug_updates = []
        for property_obj in properties:
            if property_obj.slug:
                continue
            base_slug = slugify(property_obj.title)[:240] or f"property-{property_obj.pk}"
            slug = base_slug
            sequence = 2
            while Property.objects.filter(slug=slug).exclude(pk=property_obj.pk).exists():
                suffix = f"-{sequence}"
                slug = f"{base_slug[:255 - len(suffix)]}{suffix}"
                sequence += 1
            slug_updates.append((property_obj, slug))

        backup_path = None
        if not options["dry_run"]:
            backup_path = _create_database_backup(Path(options["backup_dir"]))
            if legacy_counts:
                call_command("audit_legacy_properties", stdout=self.stdout)
            try:
                with transaction.atomic():
                    for property_obj, slug in slug_updates:
                        property_obj.slug = slug
                        property_obj.save(update_fields=["slug"])
                    for plan in plans:
                        property_obj = Property.objects.select_for_update().get(
                            pk=plan["property"].pk
                        )
                        candidate = plan["candidate"]
                        if property_obj.images.count() >= MAX_PROPERTY_IMAGES:
                            continue
                        primary = not property_obj.images.filter(is_primary=True).exists()
                        position = (
                            property_obj.images.order_by("-position")
                            .values_list("position", flat=True)
                            .first()
                        )
                        image = PropertyImage(
                            property=property_obj,
                            caption=Path(candidate["relative_path"]).stem[:200],
                            source_media_path=candidate["relative_path"],
                            source_media_sha256=candidate["sha256"],
                            is_primary=primary,
                            position=(position + 1 if position is not None else 0),
                        )
                        image.image.save(
                            Path(candidate["relative_path"]).name,
                            ContentFile(candidate["path"].read_bytes()),
                            save=False,
                        )
                        image.save()
            except IntegrityError as error:
                raise CommandError(
                    "Setup changes were rolled back because a concurrent "
                    "record conflicted. The pre-change backup was preserved."
                ) from error

        final_properties = list(
            Property.objects.select_related("owner").prefetch_related("images")
        )
        final_matched_count = sum(
            len(items) for items in matched_by_property.values()
        )
        final_pending_count = Property.objects.filter(
            approval_status="PENDING"
        ).count()
        approval_eligible = sum(
            not _missing_property_details(
                property_obj,
                matched_by_property.get(property_obj.pk, []),
            )
            and property_obj.approval_status == "PENDING"
            for property_obj in final_properties
        )

        self.stdout.write(f"Media files found: {len(scanned_files)}")
        self.stdout.write(
            f"Valid image files (JPEG/JPG/PNG/WEBP): {len(valid_records)}"
        )
        self.stdout.write(
            f"Distinct valid room/property photos: {len(room_photos)}"
        )
        self.stdout.write(
            f"Photos with a unique, verified property-name match: "
            f"{final_matched_count}"
        )
        self.stdout.write(
            f"New photo associations created: {len(plans) if not options['dry_run'] else 0}"
        )
        if options["dry_run"]:
            self.stdout.write(
                f"Photo associations that would be created: {len(plans)}"
            )
        self.stdout.write(
            f"Properties completed with verified required details: "
            f"{sum(not details for details in missing_by_property.values())}"
        )
        self.stdout.write(
            f"Active properties awaiting approval: {final_pending_count}"
        )
        if legacy_pending_count is not None:
            self.stdout.write(
                f"Legacy properties awaiting approval: {legacy_pending_count}"
            )
            self.stdout.write(
                "Properties awaiting approval across active and legacy records: "
                f"{final_pending_count + legacy_pending_count}"
            )
        self.stdout.write(
            f"Properties eligible for Admin approval: {approval_eligible}"
        )
        self.stdout.write(
            f"Missing or unverifiable property details: "
            f"{sum(len(details) for details in missing_by_property.values())}"
        )
        self.stdout.write(
            f"Existing image associations requiring review: "
            f"{len(property_image_review)}"
        )
        self.stdout.write(
            "Valid attached property photos: "
            f"{sum(len(items) for items in valid_attached.values())}"
        )
        if database_inventory:
            self.stdout.write(
                "Database records inspected: "
                + ", ".join(f"{label}={count}" for label, count in database_inventory)
            )
        if legacy_counts:
            self.stdout.write(
                "Preserved legacy records: "
                + ", ".join(f"{table}={count}" for table, count in legacy_counts.items())
            )
        if backup_path:
            self.stdout.write(f"Database backup: {backup_path}")
        elif options["dry_run"]:
            self.stdout.write("Dry run: no backup or database/media changes made.")
        if slug_updates:
            self.stdout.write(f"Property slugs populated: {len(slug_updates)}")
        for property_obj in final_properties:
            details = missing_by_property[property_obj.pk]
            if details:
                self.stdout.write(
                    f"Property #{property_obj.pk} ({property_obj.title}) "
                    f"needs review: {', '.join(details)}"
                )
        for property_obj, source_name, reason in property_image_review:
            self.stdout.write(
                f"Photo review: property #{property_obj.pk}, "
                f"{source_name}: {reason}; preserved."
            )
        for property_obj, image_name in broken_attached:
            self.stdout.write(
                f"Broken property photo: property #{property_obj.pk}, "
                f"{image_name}; reference preserved for repair."
            )
        assigned_paths = {
            image.source_media_path
            for image in PropertyImage.objects.exclude(source_media_path="")
        }
        for candidate in room_photos:
            relative_path = candidate["relative_path"]
            if relative_path in assigned_paths or candidate["sha256"] in attached_by_hash:
                continue
            if options["dry_run"] and any(
                plan["candidate"]["relative_path"] == relative_path
                for plan in plans
            ):
                continue
            if relative_path not in assigned_source_paths:
                self.stdout.write(
                    f"Unassigned valid room photo: {relative_path}; "
                    "no unique full property-name match, preserved."
                )
            elif not any(
                plan["candidate"]["relative_path"] == relative_path
                for plan in plans
            ):
                self.stdout.write(
                    f"Unassigned valid room photo: {relative_path}; "
                    "property has reached its 10-photo limit or a duplicate was found."
                )
        invalid_images = [
            record for record in media_inventory if not record["valid"]
        ]
        for record in invalid_images:
            relative_path = record["path"].relative_to(media_root).as_posix()
            self.stdout.write(
                f"Skipped invalid image: {relative_path} ({record['reason']})."
            )
        self.stdout.write(
            self.style.SUCCESS(
                "Setup inspection complete. Existing accounts, roles, passwords, "
                "property approval states, bookings, payments, reviews, and "
                "original media were preserved."
            )
        )
