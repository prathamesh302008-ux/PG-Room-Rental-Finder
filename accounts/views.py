
from django.shortcuts import render, redirect
from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import UserRegisterForm, UserProfileForm
from .models import UserProfile


def get_user_role(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile.role


def get_dashboard_url(user):
    """
    Send property owners to their dashboard and normal users home.
    """
    if get_user_role(user) == "owner":
        return "owner_dashboard"
    return "home"


def register_view(request):
    if request.user.is_authenticated:
        return redirect(get_dashboard_url(request.user))

    if request.method == "POST":
        form = UserRegisterForm(request.POST)

        if form.is_valid():
            user = form.save(commit=False)

            # Password must be hashed before saving.
            user.set_password(form.cleaned_data["password"])

            # Split the full name into first and last names.
            full_name = form.cleaned_data["first_name"].strip()
            name_parts = full_name.split(maxsplit=1)

            user.first_name = name_parts[0] if name_parts else ""
            user.last_name = name_parts[1] if len(name_parts) > 1 else ""
            user.save()

            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = form.cleaned_data["role"]
            profile.phone = form.cleaned_data["phone"].strip()
            profile.save()

            login(request, user)

            messages.success(
                request,
                f"Welcome, {user.first_name or user.username}! "
                "Your account has been created successfully."
            )

            return redirect(get_dashboard_url(user))

        messages.error(
            request,
            "Please correct the errors in the registration form below."
        )
    else:
        form = UserRegisterForm()

    return render(request, "accounts/register.html", {"form": form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect(get_dashboard_url(request.user))

    if request.method == "POST":
        form = AuthenticationForm(request, data=request.POST)

        if form.is_valid():
            user = form.get_user()
            login(request, user)

            messages.success(
                request,
                f"Welcome back, {user.first_name or user.username}!"
            )

            next_url = request.POST.get("next") or request.GET.get("next")

            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)

            return redirect(get_dashboard_url(user))

        messages.error(request, "Invalid username or password.")
    else:
        form = AuthenticationForm(request)

    return render(request, "accounts/login.html", {"form": form})


def logout_view(request):
    if request.method == "POST":
        logout(request)
        messages.info(request, "You have been logged out.")
    else:
        messages.error(request, "Logout requires a POST request.")

    return redirect("home")


@login_required
def profile_view(request):
    user = request.user
    profile, _ = UserProfile.objects.get_or_create(user=user)

    if request.method == "POST":
        form = UserProfileForm(
            request.POST,
            request.FILES,
            instance=profile,
        )

        if form.is_valid():
            user.first_name = form.cleaned_data["first_name"]
            user.last_name = form.cleaned_data["last_name"]
            user.email = form.cleaned_data["email"]
            user.save()

            form.save()

            messages.success(
                request,
                "Your profile has been updated successfully."
            )
            return redirect("profile")

        messages.error(request, "Please correct the errors in your profile.")
    else:
        form = UserProfileForm(
            instance=profile,
            initial={
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "phone": profile.phone,
            },
        )

    return render(
        request,
        "accounts/profile.html",
        {
            "form": form,
            "user_profile": profile,
        },
    )
