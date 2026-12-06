
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import OwnerProfile
from .forms import OwnerProfileForm
from apps.accounts.forms import OwnerRegistrationForm
from apps.accounts.models import User
from apps.accounts.verification import VerificationError, send_email_verification


@require_http_methods(["GET", "POST"])
def register(request):
    if User.objects.filter(role=User.Role.OWNER).exists():
        messages.info(request, "Owner registration is currently closed.")
        return redirect("accounts:register")
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    form = OwnerRegistrationForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                if User.objects.select_for_update().filter(
                    role=User.Role.OWNER
                ).exists():
                    messages.error(request, "Owner registration is currently closed.")
                    return redirect("accounts:register")

                user = User(
                    username=form.cleaned_data["username"],
                    first_name=form.cleaned_data["first_name"],
                    last_name=form.cleaned_data["last_name"],
                    email=form.cleaned_data["email"],
                    phone=form.cleaned_data["phone"],
                    role=User.Role.OWNER,
                )
                user.set_password(form.cleaned_data["password1"])
                user.save()
                OwnerProfile.objects.create(
                    user=user,
                    business_name=form.cleaned_data["business_name"],
                    address=form.cleaned_data["address"],
                    city=form.cleaned_data["city"],
                    pincode=form.cleaned_data["pincode"],
                    identity_document=form.cleaned_data["identity_document"],
                )
            messages.success(
                request,
                "Your Owner application was submitted for verification. "
                "Listing privileges remain disabled until Admin approval.",
            )
            try:
                send_email_verification(user, request)
            except VerificationError:
                messages.warning(
                    request,
                    "The application was received, but the verification email "
                    "could not be sent. Try again after logging in.",
                )
            return redirect("accounts:login")
        except IntegrityError:
            if User.objects.filter(role=User.Role.OWNER).exists():
                messages.error(request, "Owner registration is currently closed.")
                return redirect("accounts:register")
            form.add_error(
                None,
                "This username, email address, or mobile number is already in use.",
            )

    return render(request, "accounts/register.html", {"form": form, "is_owner_registration": True})


@login_required
def dashboard(request):
    if request.user.role != "OWNER":
        return redirect("accounts:dashboard")

    profile, created = OwnerProfile.objects.get_or_create(
        user=request.user
    )

    from apps.properties.models import Property
    from apps.bookings.models import Booking
    from apps.subscriptions.models import OwnerSubscription

    active_subscription = OwnerSubscription.objects.filter(
        owner=request.user,
        status="ACTIVE",
        start_date__lte=timezone.now(),
        end_date__gt=timezone.now(),
    ).select_related("plan").order_by("-end_date").first()

    return render(
        request,
        "owners/dashboard.html",
        {
            "profile": profile,
            "properties": Property.objects.filter(owner=request.user),
            "booking_count": Booking.objects.filter(property__owner=request.user).count(),
            "active_subscription": active_subscription,
        }
    )


@login_required
def profile_view(request):
    if request.user.role != "OWNER":
        return redirect("accounts:dashboard")

    profile, created = OwnerProfile.objects.get_or_create(
        user=request.user
    )

    if request.method == "POST":
        form = OwnerProfileForm(
            request.POST,
            request.FILES,
            instance=profile
        )

        if form.is_valid():
            form.save()
            messages.success(
                request,
                "Owner profile submitted successfully."
            )
            return redirect("owners:profile")
    else:
        form = OwnerProfileForm(instance=profile)

    return render(
        request,
        "owners/profile.html",
        {"form": form, "profile": profile}
    )
