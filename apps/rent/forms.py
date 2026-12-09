from django import forms


class OfflineRentConfirmationForm(forms.Form):
    reference = forms.CharField(
        max_length=100,
        required=False,
        label="Receipt or transaction reference",
    )
    notes = forms.CharField(
        max_length=500,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
