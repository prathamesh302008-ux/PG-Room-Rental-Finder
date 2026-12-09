
from django import forms

from .forms import MAX_PROPERTY_IMAGES


class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleImageInput

    def clean(self, data, initial=None):
        if not data:
            return []

        if isinstance(data, (list, tuple)):
            return [
                super(MultipleImageField, self).clean(image, initial)
                for image in data
            ]

        return [
            super(MultipleImageField, self).clean(data, initial)
        ]


class PropertyImagesForm(forms.Form):
    images = MultipleImageField(
        required=False,
        label="Upload Property Photos"
    )

    def clean_images(self):
        images = self.cleaned_data.get("images", [])

        if len(images) > MAX_PROPERTY_IMAGES:
            raise forms.ValidationError(
                f"You can upload maximum {MAX_PROPERTY_IMAGES} photos."
            )

        for image in images:
            if image.size > 5 * 1024 * 1024:
                raise forms.ValidationError(
                    f"{image.name} exceeds the 5 MB limit."
                )

        return images
