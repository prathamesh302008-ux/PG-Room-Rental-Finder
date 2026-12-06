
from django import forms
from .models import OwnerProfile


class OwnerProfileForm(forms.ModelForm):
    class Meta:
        model = OwnerProfile
        fields = [
            "business_name",
            "address",
            "city",
            "state",
            "pincode",
        ]

        widgets = {
            "address": forms.Textarea(attrs={"rows": 3}),
        }
