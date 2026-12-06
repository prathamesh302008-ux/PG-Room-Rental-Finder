
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect

from .models import TenantProfile
from .forms import TenantProfileForm


@login_required
def dashboard(request):
    if request.user.role != "TENANT":
        return redirect("accounts:dashboard")

    profile, created = TenantProfile.objects.get_or_create(
        user=request.user
    )

    return render(
        request,
        "tenants/dashboard.html",
        {"profile": profile}
    )


@login_required
def profile_view(request):
    if request.user.role != "TENANT":
        return redirect("accounts:dashboard")

    profile, created = TenantProfile.objects.get_or_create(
        user=request.user
    )

    if request.method == "POST":
        form = TenantProfileForm(request.POST, instance=profile)

        if form.is_valid():
            form.save()
            messages.success(request, "Profile updated successfully.")
            return redirect("customers:profile")
    else:
        form = TenantProfileForm(instance=profile)

    return render(
        request,
        "tenants/profile.html",
        {"form": form, "profile": profile}
    )
