
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.core.validators import RegexValidator
from django.utils.text import slugify

from .models import User


class RegistrationForm(UserCreationForm):
    username = None
    email = forms.EmailField(required=True)
    phone = forms.CharField(
        label="Phone Number (optional)",
        max_length=15,
        required=False,
        validators=[
            RegexValidator(
                regex=r"^(?:\+91[\s-]?)?[6-9]\d{9}$",
                message="Enter a valid Indian mobile number.",
            )
        ],
    )
    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)

    class Meta:
        model = User
        fields = [
            "first_name",
            "last_name",
            "email",
            "phone",
        ]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "This email is already registered."
            )

        return email

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if not phone:
            return None

        if User.objects.filter(phone=phone).exists():
            raise forms.ValidationError(
                "This phone number is already registered."
            )

        return phone

    def save(self, commit=True):
        user = super().save(commit=False)
        local_part = self.cleaned_data["email"].split("@", 1)[0]
        base_username = slugify(local_part)[:140] or "customer"
        username = base_username
        suffix = 1
        while User.objects.filter(username__iexact=username).exists():
            username = f"{base_username[:140]}-{suffix}"
            suffix += 1

        user.username = username
        user.email = self.cleaned_data["email"].lower()
        user.phone = self.cleaned_data.get("phone") or None
        if commit:
            user.save()
            self.save_m2m()
        return user


class LoginForm(forms.Form):
    email = forms.EmailField(max_length=254)
    password = forms.CharField(widget=forms.PasswordInput)


class PasswordResetRequestForm(forms.Form):
    email = forms.EmailField(max_length=254)

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class EmailOTPForm(forms.Form):
    code = forms.RegexField(
        regex=r"^[0-9]{6}$",
        error_messages={"invalid": "Enter the 6-digit verification code."},
        widget=forms.TextInput(
            attrs={
                "autocomplete": "one-time-code",
                "inputmode": "numeric",
                "pattern": "[0-9]{6}",
                "maxlength": "6",
                "aria-label": "6-digit email verification code",
            }
        ),
    )
