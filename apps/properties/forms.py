
from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError

from .models import Property, PropertyImage


MAX_PROPERTY_IMAGES = 10
MAX_PROPERTY_IMAGE_SIZE = 5 * 1024 * 1024
ALLOWED_PROPERTY_IMAGE_FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
}


def validate_property_image(upload):
    if upload.size > MAX_PROPERTY_IMAGE_SIZE:
        raise ValidationError(
            f"{upload.name} exceeds the 5 MB photo limit."
        )

    extension = Path(upload.name).suffix.lower()
    expected_format = ALLOWED_PROPERTY_IMAGE_FORMATS.get(extension)
    if expected_format is None:
        raise ValidationError("Use a JPG, JPEG, PNG, or WEBP photo.")

    actual_format = getattr(getattr(upload, "image", None), "format", None)
    if actual_format != expected_format:
        raise ValidationError(
            f"{upload.name} does not contain a valid {extension[1:].upper()} image."
        )

    width, height = upload.image.size
    if width * height > 40_000_000:
        raise ValidationError(
            f"{upload.name} has too many pixels to upload safely."
        )
    return upload


class PropertyForm(forms.ModelForm):
    class Meta:
        model = Property
        exclude = [
            "owner",
            "slug",
            "approval_status",
            "rejection_reason",
            "is_featured",
            "created_at",
            "updated_at",
        ]

        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "address": forms.Textarea(attrs={"rows": 3}),
        }


class PropertyImageForm(forms.ModelForm):
    image = forms.ImageField(
        required=False,
        widget=forms.ClearableFileInput(
            attrs={"accept": "image/jpeg,image/png,image/webp"}
        ),
    )

    class Meta:
        model = PropertyImage
        fields = ["image", "caption", "is_primary"]

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if image:
            validate_property_image(image)
        return image

    def clean(self):
        cleaned_data = super().clean()
        if not self.instance.pk and not cleaned_data.get("image"):
            self.add_error("image", "Choose a valid property photo.")
        elif self.instance.pk and not cleaned_data.get("image"):
            self.add_error(
                "image",
                "Upload a replacement photo or use the remove-photo control.",
            )
        return cleaned_data

    def save(self, commit=True):
        image = super().save(commit=False)
        if self.instance.pk and "image" in self.changed_data:
            image.source_media_path = ""
            image.source_media_sha256 = ""
        if commit:
            image.save()
            self.save_m2m()
        return image


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if not data:
            return []
        if not isinstance(data, (list, tuple)):
            data = [data]
        return [super().clean(upload, initial) for upload in data]


class PropertyImagesForm(forms.Form):
    images = MultipleImageField(
        required=False,
        label="Upload property photos",
        widget=MultipleFileInput(
            attrs={
                "accept": "image/jpeg,image/png,image/webp",
                "data-property-photo-input": "true",
            }
        ),
    )

    def clean_images(self):
        images = self.cleaned_data.get("images", [])
        if len(images) > MAX_PROPERTY_IMAGES:
            raise ValidationError(
                f"You can upload at most {MAX_PROPERTY_IMAGES} photos at once."
            )
        for image in images:
            validate_property_image(image)
        return images
