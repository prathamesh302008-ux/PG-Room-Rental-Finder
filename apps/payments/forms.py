from decimal import Decimal

from django import forms


class AdminRefundForm(forms.Form):
    amount = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_digits=10,
        decimal_places=2,
    )
    reason = forms.CharField(
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    request_token = forms.UUIDField(widget=forms.HiddenInput)
