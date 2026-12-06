
from django import forms
from .models import Property, PropertyImage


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
    class Meta:
        model = PropertyImage
        fields = ["image", "caption", "is_primary"]


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.FileField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if not data:
            return []

        if not isinstance(data, (list, tuple)):
            data = [data]

        cleaned_files = []

        for file in data:
            cleaned_files.append(
                super().clean(file, initial)
            )

        return cleaned_files


class PropertyImagesForm(forms.Form):
    images = MultipleImageField(
        required=False,
        label="Upload Property Photos"
    )

    def clean_images(self):
        images = self.cleaned_data.get("images", [])

        if len(images) > 8:
            raise forms.ValidationError(
                "Maximum 8 photos are allowed."
            )

        for image in images:
            if image.size > 5 * 1024 * 1024:
                raise forms.ValidationError(
                    f"{image.name} is larger than 5 MB."
                )

        return images
