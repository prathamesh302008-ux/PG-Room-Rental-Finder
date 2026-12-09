
import hashlib
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib import admin
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils.text import slugify
from django import forms
from django.forms.models import BaseInlineFormSet
from django.utils.html import format_html
from PIL import Image, UnidentifiedImageError

from .forms import MAX_PROPERTY_IMAGES, PropertyImageForm
from .models import Favorite, Property, PropertyImage, PropertyOwnerTransfer


class ExistingMediaAssignmentForm(forms.Form):
    property = forms.ModelChoiceField(
        queryset=Property.objects.all(),
        label="Property",
    )
    media_files = forms.MultipleChoiceField(
        choices=(),
        label="Photos to assign",
        widget=forms.CheckboxSelectMultiple,
    )
    cover_image = forms.ChoiceField(
        choices=(("", "Keep the current cover"),),
        required=False,
        label="Set cover photo",
    )

    def __init__(self, *args, media_items, **kwargs):
        super().__init__(*args, **kwargs)
        choices = [
            (
                item["path"],
                f'{item["name"]} ({item["width"]}x{item["height"]}, '
                f'{item["size"]:,} bytes)',
            )
            for item in media_items
        ]
        self.fields["media_files"].choices = choices
        self.fields["cover_image"].choices = [
            ("", "Keep the current cover"),
            *[(item["path"], item["name"]) for item in media_items],
        ]

    def clean(self):
        cleaned_data = super().clean()
        selected = cleaned_data.get("media_files", [])
        cover = cleaned_data.get("cover_image")
        property_obj = cleaned_data.get("property")
        if cover and cover not in selected:
            self.add_error(
                "cover_image",
                "Choose the cover photo from the photos being assigned.",
            )
        if property_obj and selected:
            existing_count = property_obj.images.count()
            if existing_count + len(selected) > MAX_PROPERTY_IMAGES:
                self.add_error(
                    "media_files",
                    f"A property can have no more than "
                    f"{MAX_PROPERTY_IMAGES} photos.",
                )
        return cleaned_data


def _available_existing_media():
    media_root = Path(settings.MEDIA_ROOT).resolve()
    source_root = media_root / "properties"
    if not source_root.is_dir():
        return []

    assigned_paths = set(
        PropertyImage.objects.exclude(source_media_path="")
        .values_list("source_media_path", flat=True)
    )
    assigned_hashes = set(
        PropertyImage.objects.exclude(source_media_sha256="")
        .values_list("source_media_sha256", flat=True)
    )
    allowed_formats = {
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".png": "PNG",
        ".webp": "WEBP",
    }
    results = []
    seen_hashes = set(assigned_hashes)
    for source in sorted(source_root.rglob("*")):
        if not source.is_file():
            continue
        resolved_source = source.resolve()
        if media_root not in resolved_source.parents:
            continue
        relative_path = source.relative_to(media_root).as_posix()
        expected_format = allowed_formats.get(source.suffix.lower())
        if not expected_format or relative_path in assigned_paths:
            continue
        try:
            size = resolved_source.stat().st_size
            if size > 5 * 1024 * 1024:
                continue
            content = resolved_source.read_bytes()
        except OSError:
            continue
        content_hash = hashlib.sha256(content).hexdigest()
        if content_hash in seen_hashes:
            continue
        try:
            with Image.open(BytesIO(content)) as image:
                image_format = image.format
                width, height = image.size
                image.verify()
        except (
            Image.DecompressionBombError,
            UnidentifiedImageError,
            OSError,
            ValueError,
        ):
            continue
        size = len(content)
        if (
            image_format != expected_format
            or size > 5 * 1024 * 1024
            or width * height > 40_000_000
        ):
            continue
        results.append(
            {
                "path": relative_path,
                "name": source.name,
                "width": width,
                "height": height,
                "size": size,
                "sha256": content_hash,
                "preview_url": (
                    settings.MEDIA_URL.rstrip("/")
                    + "/"
                    + quote(relative_path, safe="/")
                ),
            }
        )
        seen_hashes.add(content_hash)
    return results


class PropertyImageInlineFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return

        active_forms = [
            form
            for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE", False)
            and (form.instance.pk or form.cleaned_data.get("image"))
        ]
        if len(active_forms) > MAX_PROPERTY_IMAGES:
            raise ValidationError(
                f"A property can have no more than {MAX_PROPERTY_IMAGES} photos."
            )
        if sum(
            bool(form.cleaned_data.get("is_primary"))
            for form in active_forms
        ) > 1:
            raise ValidationError("Choose only one main cover photo.")

        if active_forms and not any(
            form.cleaned_data.get("is_primary")
            for form in active_forms
        ):
            active_forms[0].cleaned_data["is_primary"] = True
            active_forms[0].instance.is_primary = True

    def save_existing_objects(self, commit=True):
        if commit and self.instance.pk:
            primary_form = next(
                (
                    form
                    for form in self.forms
                    if form.cleaned_data
                    and not form.cleaned_data.get("DELETE", False)
                    and form.cleaned_data.get("is_primary")
                ),
                None,
            )
            current_primary_id = PropertyImage.objects.filter(
                property=self.instance,
                is_primary=True,
            ).values_list("pk", flat=True).first()
            if (
                current_primary_id
                and (
                    primary_form is None
                    or primary_form.instance.pk != current_primary_id
                )
            ):
                PropertyImage.objects.filter(
                    pk=current_primary_id
                ).update(is_primary=False)
        return super().save_existing_objects(commit=commit)


class PropertyImageInline(admin.TabularInline):
    model = PropertyImage
    form = PropertyImageForm
    formset = PropertyImageInlineFormSet
    fields = (
        "image",
        "photo_preview",
        "caption",
        "source_media_path",
        "source_media_sha256",
        "is_primary",
        "position",
    )
    readonly_fields = (
        "photo_preview",
        "source_media_path",
        "source_media_sha256",
    )
    extra = 0
    max_num = MAX_PROPERTY_IMAGES
    validate_max = True
    validate_min = True

    def get_min_num(self, request, obj=None):
        if obj is None or obj.images.exists():
            return 1
        return 0

    @admin.display(description="Current photo")
    def photo_preview(self, obj):
        if not obj or not obj.image:
            return "No photo uploaded"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">'
            '<img src="{}" alt="{}" style="width: 160px; height: 100px; '
            'object-fit: cover; border-radius: 6px;" loading="lazy"></a>',
            obj.image.url,
            obj.image.url,
            obj.caption or obj.property.title,
        )


class PropertyOwnerTransferInline(admin.TabularInline):
    model = PropertyOwnerTransfer
    fields = (
        "previous_owner_username",
        "previous_owner_email",
        "new_owner_username",
        "new_owner_email",
        "changed_by",
        "reason",
        "transferred_at",
    )
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = (
        "cover_preview",
        "title",
        "owner",
        "property_type",
        "monthly_rent",
        "city",
        "approval_status",
        "is_available",
    )

    list_filter = (
        "approval_status",
        "property_type",
        "city",
        "is_available",
    )

    search_fields = (
        "title",
        "owner__username",
        "city",
        "address",
    )

    list_editable = ("is_available",)
    inlines = [PropertyImageInline, PropertyOwnerTransferInline]
    readonly_fields = ("created_at", "updated_at")

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("images")

    def save_model(self, request, obj, form, change):
        if not obj.slug:
            base_slug = slugify(obj.title)[:240] or "property"
            obj.slug = base_slug
            while Property.objects.filter(slug=obj.slug).exclude(
                pk=obj.pk
            ).exists():
                obj.slug = f"{base_slug}-{uuid4().hex[:8]}"
        super().save_model(request, obj, form, change)

    def get_urls(self):
        custom_urls = [
            path(
                "assign-existing-media/",
                self.admin_site.admin_view(self.assign_existing_media_view),
                name="properties_property_assign_existing_media",
            ),
        ]
        return custom_urls + super().get_urls()

    def assign_existing_media_view(self, request):
        if not self.has_change_permission(request):
            raise PermissionDenied

        media_items = _available_existing_media()
        if request.method == "POST":
            form = ExistingMediaAssignmentForm(
                request.POST,
                media_items=media_items,
            )
            if form.is_valid():
                property_obj = form.cleaned_data["property"]
                selected_paths = form.cleaned_data["media_files"]
                media_hash_by_path = {
                    item["path"]: item["sha256"] for item in media_items
                }
                cover_path = form.cleaned_data["cover_image"]
                media_root = Path(settings.MEDIA_ROOT).resolve()
                selected_content = {}
                for relative_path in selected_paths:
                    source = (media_root / relative_path).resolve()
                    if media_root not in source.parents:
                        form.add_error(
                            "media_files",
                            "The selected source photo is outside "
                            "the media directory.",
                        )
                        break
                    try:
                        content = source.read_bytes()
                    except OSError:
                        form.add_error(
                            "media_files",
                            f"The source photo {source.name} is "
                            "no longer available.",
                        )
                        break
                    if (
                        hashlib.sha256(content).hexdigest()
                        != media_hash_by_path[relative_path]
                    ):
                        form.add_error(
                            "media_files",
                            f"The source photo {source.name} changed. "
                            "Refresh and choose again.",
                        )
                        break
                    selected_content[relative_path] = content

                if not form.errors:
                    try:
                        with transaction.atomic():
                            property_obj = Property.objects.select_for_update().get(
                                pk=property_obj.pk
                            )
                            if PropertyImage.objects.filter(
                                source_media_path__in=selected_paths
                            ).exists():
                                form.add_error(
                                    "media_files",
                                    "One or more selected photos have already "
                                    "been assigned. Refresh and choose again.",
                                )
                            else:
                                existing_cover = property_obj.images.filter(
                                    is_primary=True
                                ).exists()
                                if not cover_path and not existing_cover:
                                    cover_path = selected_paths[0]
                                if cover_path:
                                    property_obj.images.filter(
                                        is_primary=True
                                    ).update(is_primary=False)

                                next_position = (
                                    property_obj.images.order_by("-position")
                                    .values_list("position", flat=True)
                                    .first()
                                )
                                next_position = (
                                    next_position + 1
                                    if next_position is not None
                                    else 0
                                )
                                for offset, relative_path in enumerate(
                                    selected_paths
                                ):
                                    image = PropertyImage(
                                        property=property_obj,
                                        caption=Path(relative_path).stem,
                                        source_media_path=relative_path,
                                        source_media_sha256=media_hash_by_path[
                                            relative_path
                                        ],
                                        is_primary=relative_path == cover_path,
                                        position=next_position + offset,
                                    )
                                    image.image.save(
                                        Path(relative_path).name,
                                        ContentFile(
                                            selected_content[relative_path]
                                        ),
                                        save=False,
                                    )
                                    image.save()

                                if not form.errors:
                                    messages.success(
                                        request,
                                        f"Assigned {len(selected_paths)} "
                                        f"existing photo(s) to "
                                        f"{property_obj.title}. Original media "
                                        "files were preserved.",
                                    )
                                    return redirect(
                                        "admin:properties_property_changelist"
                                    )
                    except IntegrityError:
                        form.add_error(
                            "media_files",
                            "A selected photo was assigned by another admin. "
                            "Refresh and choose again.",
                        )
        else:
            form = ExistingMediaAssignmentForm(media_items=media_items)

        return render(
            request,
            "admin/properties/property/assign_existing_media.html",
            {
                **self.admin_site.each_context(request),
                "title": "Assign existing property photos",
                "form": form,
                "media_items": media_items,
                "opts": self.model._meta,
            },
        )

    @admin.display(description="Cover photo")
    def cover_preview(self, obj):
        image = obj.primary_image
        if not image:
            return "No cover photo"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">'
            '<img src="{}" alt="{}" style="width: 120px; height: 75px; '
            'object-fit: cover; border-radius: 6px;" loading="lazy"></a>',
            image.image.url,
            image.image.url,
            obj.title,
        )


@admin.register(PropertyImage)
class PropertyImageAdmin(admin.ModelAdmin):
    form = PropertyImageForm
    list_display = (
        "photo_preview",
        "property",
        "caption",
        "is_primary",
        "position",
        "uploaded_at",
    )
    list_filter = ("is_primary",)
    search_fields = ("property__title", "caption")
    readonly_fields = ("source_media_path", "source_media_sha256")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("property")

    @admin.display(description="Photo")
    def photo_preview(self, obj):
        if not obj.image:
            return "No photo uploaded"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">'
            '<img src="{}" alt="{}" style="width: 160px; height: 100px; '
            'object-fit: cover; border-radius: 6px;" loading="lazy"></a>',
            obj.image.url,
            obj.image.url,
            obj.caption or obj.property.title,
        )

    def save_model(self, request, obj, form, change):
        if obj.is_primary:
            PropertyImage.objects.filter(
                property=obj.property,
                is_primary=True,
            ).exclude(pk=obj.pk).update(is_primary=False)
        elif not PropertyImage.objects.filter(
            property=obj.property,
            is_primary=True,
        ).exclude(pk=obj.pk).exists():
            obj.is_primary = True
        super().save_model(request, obj, form, change)


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ("user", "property", "created_at")
    search_fields = ("user__username", "property__title")
    readonly_fields = ("created_at",)


@admin.register(PropertyOwnerTransfer)
class PropertyOwnerTransferAdmin(admin.ModelAdmin):
    list_display = (
        "property",
        "previous_owner_username",
        "new_owner_username",
        "changed_by",
        "transferred_at",
    )
    search_fields = (
        "property__title",
        "previous_owner_username",
        "new_owner_username",
    )
    readonly_fields = tuple(field.name for field in PropertyOwnerTransfer._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
