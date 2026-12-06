
from django import forms
from .models import TenantProfile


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
