
from django import forms
from django.utils import timezone

from .models import Booking


class BookingForm(forms.ModelForm):

    class Meta:
        model = Booking
        fields = ["move_in_date", "rental_months"]

        widgets = {
            "move_in_date": forms.DateInput(
                attrs={"type": "date"}
            ),
            "rental_months": forms.NumberInput(
                attrs={"min": 1, "value": 1}
            ),
        }

    def clean_move_in_date(self):
        move_in_date = self.cleaned_data["move_in_date"]

        if move_in_date < timezone.localdate():
            raise forms.ValidationError(
                "Move-in date cannot be in the past."
            )

        return move_in_date

    def clean_rental_months(self):
        months = self.cleaned_data["rental_months"]

        if months < 1:
            raise forms.ValidationError(
                "Minimum rental period is one month."
            )

        return months


class BookingCancellationForm(forms.Form):
    cancellation_reason = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}),
        required=True
    )
