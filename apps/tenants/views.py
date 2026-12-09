
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST

from apps.accounts.models import VerificationState
from apps.accounts.verification import (
    VerificationError,
    send_email_change_verification,
)
from apps.accounts.forms import EmailOTPForm
from .models import TenantProfile
from .forms import EmailChangeForm, TenantProfileForm


@login_required
def dashboard(request):
    if request.user.role != "TENANT":
        return redirect("accounts:dashboard")

    profile, created = TenantProfile.objects.get_or_create(
        user=request.user
    )
    from apps.bookings.models import Booking

    recent_bookings = Booking.objects.filter(
        tenant=request.user,
    ).select_related("property").prefetch_related(
        "property__images"
    )[:3]

    return render(
        request,
        "tenants/dashboard.html",
        {
            "profile": profile,
            "recent_bookings": recent_bookings,
        }
    )


@login_required
def profile_view(request):
    if request.user.role != "TENANT":
        return redirect("accounts:dashboard")

    profile, _ = TenantProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        form = TenantProfileForm(request.POST, instance=profile)

        if form.is_valid():
            form.save()
            messages.success(request, "Profile updated successfully.")
            return redirect("customers:profile")
    else:
        form = TenantProfileForm(instance=profile)

    return _render_profile(request, profile, form)


@login_required
@require_POST
def request_email_change(request):
    if request.user.role != "TENANT":
        return HttpResponseForbidden()

    profile, _ = TenantProfile.objects.get_or_create(user=request.user)
    form = EmailChangeForm(request.POST, user=request.user)
    if not form.is_valid():
        return _render_profile(
            request,
            profile,
            TenantProfileForm(instance=profile),
            form,
            status=400,
        )

    try:
        send_email_change_verification(
            request.user,
            form.cleaned_data["new_email"],
            request,
        )
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            (
                "A 6-digit verification code was sent to the new email address. "
                "Your current login email remains active until you confirm it."
            ),
        )
    return redirect("customers:profile")


@login_required
@require_POST
def resend_email_change_verification(request):
    if request.user.role != "TENANT":
        return HttpResponseForbidden()

    state = VerificationState.objects.filter(user=request.user).first()
    if state is None or not state.pending_email_change:
        messages.error(request, "There is no pending email change to verify.")
        return redirect("customers:profile")

    try:
        send_email_change_verification(
            request.user,
            state.pending_email_change,
            request,
        )
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            f"A new verification code was sent to {state.pending_email_change}.",
        )
    return redirect("customers:profile")


def _render_profile(
    request,
    profile,
    form,
    email_change_form=None,
    status=200,
):
    state = VerificationState.objects.filter(user=request.user).first()
    return render(
        request,
        "tenants/profile.html",
        {
            "form": form,
            "profile": profile,
            "email_change_form": (
                email_change_form
                if email_change_form is not None
                else EmailChangeForm(user=request.user)
            ),
            "pending_email_change": state.pending_email_change if state else "",
            "email_otp_form": EmailOTPForm(),
        },
        status=status,
    )
