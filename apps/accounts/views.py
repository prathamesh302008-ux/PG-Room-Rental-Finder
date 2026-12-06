
import logging

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST
from apps.properties.models import Property

from .forms import RegistrationForm, LoginForm, PhoneVerificationCodeForm
from .models import User
from .verification import (
    VerificationError,
    confirm_email_verification,
    confirm_phone_verification,
    send_email_verification,
    send_phone_verification_code,
)


logger = logging.getLogger(__name__)


def home(request):
    available = Property.objects.filter(
        approval_status="APPROVED",
        is_available=True,
        available_beds__gt=0,
    ).prefetch_related("images")
    return render(
        request,
        "home.html",
        {
            "featured_properties": available.filter(is_featured=True)[:6],
            "recent_properties": available.order_by("-created_at")[:6],
            "popular_locations": (
                available.order_by()
                .values_list("city", flat=True)
                .distinct()[:8]
            ),
            "property_categories": Property.PROPERTY_TYPES,
        },
    )


def register_view(request):

    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    if request.method == "POST":

        form = RegistrationForm(request.POST)

        if form.is_valid():

            try:
                with transaction.atomic():

                    user = form.save(commit=False)
                    user.email = user.email.lower()
                    user.role = User.Role.CUSTOMER
                    user.save()

                login(
                    request,
                    user,
                    backend="django.contrib.auth.backends.ModelBackend"
                )

                messages.success(
                    request,
                    "Your account has been created successfully."
                )
                try:
                    send_email_verification(user, request)
                except VerificationError:
                    logger.exception(
                        "Could not send verification email for user %s.",
                        user.pk,
                    )
                    messages.warning(
                        request,
                        "Your account is ready, but the verification email "
                        "could not be sent. You can request another from your dashboard.",
                    )
                else:
                    messages.info(
                        request,
                        "Check your email for a verification link.",
                    )

                return redirect("accounts:dashboard")

            except IntegrityError:
                messages.error(
                    request,
                    "This username, email address, or mobile number is already in use."
                )

    else:
        form = RegistrationForm()

    return render(
        request,
        "accounts/register.html",
        {"form": form}
    )


def login_view(request):

    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    if request.method == "POST":

        form = LoginForm(request.POST)

        if form.is_valid():

            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]

            user = authenticate(
                request,
                username=username,
                password=password
            )

            if user is not None:

                login(request, user)

                messages.success(
                    request,
                    "Login successful."
                )

                return redirect("accounts:dashboard")

            messages.error(
                request,
                "Invalid username or password."
            )

    else:
        form = LoginForm()

    return render(
        request,
        "accounts/login.html",
        {"form": form}
    )


@login_required
def dashboard(request):

    if request.user.is_superuser or request.user.is_staff:
        return redirect("/admin/")

    if request.user.role == "OWNER":
        return redirect("owners:dashboard")

    return redirect("customers:dashboard")


@login_required
def logout_view(request):

    if request.method == "POST":

        logout(request)

        messages.success(
            request,
            "You have logged out successfully."
        )

        return redirect("accounts:home")

    return render(
        request,
        "accounts/logout.html"
    )


@require_POST
@login_required
def resend_email_verification(request):
    try:
        send_email_verification(request.user, request)
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            "A new email verification link has been sent.",
        )
    return redirect("accounts:dashboard")


def verify_email(request):
    token = request.GET.get("token", "")
    try:
        if not token:
            raise VerificationError("The email verification link is incomplete.")
        confirm_email_verification(token)
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Your email address has been verified.")
    return redirect("accounts:home")


@require_POST
@login_required
def send_phone_code(request):
    try:
        send_phone_verification_code(request.user)
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            "A verification code has been sent to your mobile number.",
        )
    return redirect("accounts:dashboard")


@require_POST
@login_required
def verify_phone_code(request):
    form = PhoneVerificationCodeForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter the six-digit verification code.")
        return redirect("accounts:dashboard")
    try:
        confirm_phone_verification(
            request.user,
            form.cleaned_data["code"],
        )
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Your mobile number has been verified.")
    return redirect("accounts:dashboard")
