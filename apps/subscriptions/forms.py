
from django import forms
from .models import SubscriptionPlan


class SubscriptionPlanForm(forms.ModelForm):

    class Meta:
        model = SubscriptionPlan
        fields = [
            "name",
            "description",
            "price",
            "duration_days",
            "property_limit",
            "is_active",
        ]
