
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import OwnerProfile
from .forms import AdminOwnerCreationForm, OwnerProfileForm
from apps.accounts.models import User
from apps.accounts.verification import VerificationError, send_email_verification


@login_required
@require_http_methods(["GET", "POST"])
def create_owner(request):
    if not request.user.is_staff:
        return HttpResponseForbidden(
            "Only Admin can create an Owner account."
        )
    if User.objects.filter(role=User.Role.OWNER).exists():
        messages.info(
            request,
            "An Owner account already exists; public and additional Owner "
            "account creation is disabled.",
        )
        return redirect("admin_dashboard")

    form = AdminOwnerCreationForm(
        request.POST or None,
        request.FILES or None,
    )
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                if User.objects.select_for_update().filter(
                    role=User.Role.OWNER
                ).exists():
                    raise IntegrityError("The single Owner account already exists.")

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
        except IntegrityError:
            form.add_error(
                None,
                "The Owner account could not be created. Check for duplicate "
                "accounts or an existing Owner.",
            )
        else:
            try:
                send_email_verification(user, request)
            except VerificationError:
                messages.error(
                    request,
                    "The Owner account was created, but the verification "
                    "code could not be emailed. Check SMTP configuration and "
                    "ask the Owner to resend the code after logging in.",
                )
            messages.success(
                request,
                "Owner account created. Share the login credentials securely. "
                "Listing privileges remain disabled until Admin verification.",
            )
            return redirect("admin_dashboard")

    return render(request, "owners/admin_create_owner.html", {"form": form})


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
            "properties": Property.objects.filter(
                owner=request.user
            ).prefetch_related("images"),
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
