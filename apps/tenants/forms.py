
from django import forms
from django.contrib.auth import get_user_model
from .models import TenantProfile


class EmailChangeForm(forms.Form):
    new_email = forms.EmailField(label="New email address", max_length=254)
    confirm_email = forms.EmailField(
        label="Confirm new email address",
        max_length=254,
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        new_email = cleaned_data.get("new_email")
        confirm_email = cleaned_data.get("confirm_email")
        if not new_email or not confirm_email:
            return cleaned_data

        new_email = new_email.strip().lower()
        confirm_email = confirm_email.strip().lower()
        if new_email != confirm_email:
            self.add_error("confirm_email", "The email addresses do not match.")
            return cleaned_data
        if new_email == self.user.email.lower():
            self.add_error(
                "new_email",
                "Enter a different email address from your current one.",
            )
            return cleaned_data
        User = get_user_model()
        if User.objects.filter(email__iexact=new_email).exclude(
            pk=self.user.pk
        ).exists():
            self.add_error(
                "new_email",
                "That email address is already registered to another account.",
            )
            return cleaned_data

        cleaned_data["new_email"] = new_email
        cleaned_data["confirm_email"] = confirm_email
        return cleaned_data


class TenantProfileForm(forms.ModelForm):
    class Meta:
        model = TenantProfile
        fields = [
            "date_of_birth",
            "gender",
            "occupation",
            "college_company",
            "city",
            "state",
            "address",
            "emergency_contact",
        ]

        widgets = {
            "date_of_birth": forms.DateInput(attrs={"type": "date"}),
            "address": forms.Textarea(attrs={"rows": 3}),
        }
