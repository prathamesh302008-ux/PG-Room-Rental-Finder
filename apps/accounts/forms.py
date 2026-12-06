
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.core.validators import RegexValidator
from django.contrib.auth.password_validation import validate_password
from .models import User


class RegistrationForm(UserCreationForm):

    email = forms.EmailField(required=True)
    phone = forms.CharField(
        max_length=15,
        required=True,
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
            "username",
            "first_name",
            "last_name",
            "email",
            "phone",
            "password1",
            "password2",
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

        if User.objects.filter(phone=phone).exists():
            raise forms.ValidationError(
                "This phone number is already registered."
            )

        return phone


class OwnerRegistrationForm(forms.Form):
    username = forms.CharField(max_length=150)
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(
        max_length=15,
        validators=[
            RegexValidator(
                regex=r"^(?:\+91[\s-]?)?[6-9]\d{9}$",
                message="Enter a valid Indian mobile number.",
            )
        ],
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput,
        validators=[validate_password],
    )
    password2 = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput,
    )
    business_name = forms.CharField(max_length=200)
    address = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}))
    city = forms.CharField(max_length=100)
    pincode = forms.CharField(max_length=10)
    identity_document = forms.FileField()

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already in use.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email is already registered.")
        return email

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if User.objects.filter(phone=phone).exists():
            raise forms.ValidationError("This phone number is already registered.")
        return phone

    def clean_identity_document(self):
        document = self.cleaned_data["identity_document"]
        allowed_extensions = (".pdf", ".jpg", ".jpeg", ".png")
        if not document.name.lower().endswith(allowed_extensions):
            raise forms.ValidationError(
                "Upload an identity document in PDF, JPG, or PNG format."
            )
        if document.size > 5 * 1024 * 1024:
            raise forms.ValidationError(
                "The identity document must be no larger than 5 MB."
            )
        return document

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "The passwords do not match.")
        return cleaned_data


class LoginForm(forms.Form):

    username = forms.CharField(max_length=150)

    password = forms.CharField(
        widget=forms.PasswordInput
    )


class PhoneVerificationCodeForm(forms.Form):
    code = forms.CharField(
        min_length=6,
        max_length=6,
        validators=[
            RegexValidator(
                regex=r"^[0-9]{6}$",
                message="Enter the six-digit verification code.",
            )
        ],
    )
