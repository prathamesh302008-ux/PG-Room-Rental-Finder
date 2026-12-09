
import logging
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from django.db.models import Avg, Count, Q
from apps.properties.models import Property

from .forms import (
    EmailOTPForm,
    LoginForm,
    PasswordResetRequestForm,
    RegistrationForm,
)
from .models import User, VerificationState
from .verification import (
    OTP_LIFETIME,
    OTP_RESEND_COOLDOWN,
    OTP_SEND_LIMIT,
    VerificationError,
    VerificationServiceUnavailable,
    confirm_email_verification,
    confirm_login_otp,
    confirm_password_reset_otp,
    complete_password_reset,
    get_login_otp_timing,
    password_reset_session_user,
    resend_password_reset_otp,
    send_email_verification,
    send_login_otp,
    send_password_reset_otp,
)


logger = logging.getLogger(__name__)
_LOGIN_SESSION_KEYS = (
    "pending_login_user_id",
    "pending_login_backend",
    "pending_login_next",
    "pending_login_challenge",
)
_PASSWORD_RESET_SESSION_KEYS = (
    "password_reset_challenge",
    "password_reset_email",
    "password_reset_attempts",
    "password_reset_code_sent_at",
    "password_reset_last_request_at",
    "password_reset_window_started_at",
    "password_reset_requests_in_window",
    "password_reset_user_id",
    "password_reset_session_token",
)


def home(request):
    available = Property.objects.filter(
        approval_status="APPROVED",
        is_available=True,
        available_beds__gt=0,
    ).annotate(
        review_average=Avg(
            "reviews__rating",
            filter=Q(reviews__is_approved=True),
        ),
        review_count=Count(
            "reviews",
            filter=Q(reviews__is_approved=True),
            distinct=True,
        ),
    ).prefetch_related("images")
    popular_properties = (
        available.annotate(
            confirmed_booking_count=Count(
                "bookings",
                filter=Q(bookings__status__in=["CONFIRMED", "COMPLETED"]),
                distinct=True,
            ),
        )
        .filter(confirmed_booking_count__gt=0)
        .order_by(
            "-confirmed_booking_count",
            "-review_average",
            "-created_at",
        )[:6]
    )
    return render(
        request,
        "home.html",
        {
            "featured_properties": available.filter(is_featured=True)[:6],
            "recent_properties": available.order_by("-created_at")[:6],
            "popular_properties": popular_properties,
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

                request.session["pending_registration_user_id"] = user.pk

                messages.success(
                    request,
                    "Your account has been created successfully."
                )
                try:
                    send_email_verification(user, request)
                except VerificationError:
                    logger.warning(
                        "Could not send verification email for user %s.",
                        user.pk,
                    )
                    messages.error(
                        request,
                        "Your account was created, but the verification code "
                        "could not be emailed. Check SMTP configuration and "
                        "resend the code.",
                    )
                else:
                    messages.info(
                        request,
                        "Please enter the verification code sent to your email.",
                    )

                return redirect("accounts:verification_pending")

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

            email = form.cleaned_data["email"]
            password = form.cleaned_data["password"]

            user = authenticate(
                request,
                email=email,
                password=password,
            )

            if user is not None:
                if not user.is_admin and not user.is_email_verified:
                    request.session["pending_registration_user_id"] = user.pk
                    state = VerificationState.objects.filter(user=user).first()
                    if not state or not state.email_otp_digest:
                        try:
                            send_email_verification(user, request)
                        except VerificationError as error:
                            messages.error(request, str(error))
                            return redirect("accounts:verification_pending")
                    messages.info(request, "Please verify your email address.")
                    return redirect("accounts:verification_pending")

                try:
                    _start_login_challenge(
                        request,
                        user,
                        request.POST.get("next") or request.GET.get("next"),
                    )
                except VerificationError as error:
                    messages.error(request, str(error))
                else:
                    return redirect("accounts:login_otp")

            else:
                messages.error(request, "Invalid email or password.")

    else:
        form = LoginForm()

    return render(
        request,
        "accounts/login.html",
        {
            "form": form,
            "next": _safe_next(
                request,
                request.POST.get("next") or request.GET.get("next"),
                reverse("accounts:dashboard"),
            ),
        }
    )


@require_http_methods(["GET", "POST"])
def admin_login_view(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect(_safe_next(
            request,
            request.GET.get("next"),
            reverse("admin:index"),
        ))

    next_url = _safe_next(
        request,
        request.POST.get("next") or request.GET.get("next"),
        reverse("admin:index"),
    )
    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = authenticate(
            request,
            email=form.cleaned_data["email"],
            password=form.cleaned_data["password"],
        )
        if user is None or not user.is_staff:
            messages.error(request, "Invalid email or password.")
        else:
            try:
                _start_login_challenge(request, user, next_url)
            except VerificationError as error:
                messages.error(request, str(error))
            else:
                return redirect("accounts:login_otp")

    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": next_url, "admin_login": True},
    )


@require_http_methods(["GET", "POST"])
def login_otp_view(request):
    user_id = request.session.get("pending_login_user_id")
    challenge_id = request.session.get("pending_login_challenge")
    backend = request.session.get("pending_login_backend")
    if not user_id or not challenge_id or backend not in settings.AUTHENTICATION_BACKENDS:
        _clear_login_challenge(request)
        messages.error(request, "Start sign-in again to request a new code.")
        return redirect("accounts:login")

    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        _clear_login_challenge(request)
        messages.error(request, "Start sign-in again to request a new code.")
        return redirect("accounts:login")

    if request.method == "POST":
        form = EmailOTPForm(request.POST)
        if not form.is_valid():
            try:
                confirm_login_otp(
                    challenge_id,
                    request.POST.get("code"),
                )
            except VerificationError as error:
                messages.error(request, str(error))
            return redirect("accounts:login_otp")
        try:
            verified_user = confirm_login_otp(
                challenge_id,
                form.cleaned_data["code"],
            )
        except VerificationError as error:
            messages.error(request, str(error))
            return redirect("accounts:login_otp")
        if verified_user.pk != user.pk:
            _clear_login_challenge(request)
            messages.error(request, "Start sign-in again to request a new code.")
            return redirect("accounts:login")
        if not verified_user.is_admin and not verified_user.is_email_verified:
            _clear_login_challenge(request)
            request.session["pending_registration_user_id"] = verified_user.pk
            messages.info(request, "Please verify your email address.")
            return redirect("accounts:verification_pending")

        next_url = _safe_next(
            request,
            request.session.get("pending_login_next"),
            reverse("accounts:dashboard"),
        )
        _clear_login_challenge(request)
        login(request, verified_user, backend=backend)
        messages.success(request, "Login successful.")
        return redirect(next_url)

    expires_at, last_sent_at = get_login_otp_timing(challenge_id)
    now = timezone.now()
    return render(
        request,
        "accounts/login_otp.html",
        {
            "email_otp_form": EmailOTPForm(),
            "verification_email": user.email,
            "otp_expires_in": (
                max(0, int((expires_at - now).total_seconds()))
                if expires_at
                else 0
            ),
            "resend_cooldown": (
                max(
                    0,
                    int(
                        (
                            last_sent_at
                            + OTP_RESEND_COOLDOWN
                            - now
                        ).total_seconds()
                    ),
                )
                if last_sent_at
                else 0
            ),
        },
    )


@require_POST
def resend_login_otp_view(request):
    user_id = request.session.get("pending_login_user_id")
    if not user_id or not request.session.get("pending_login_challenge"):
        messages.error(request, "Start sign-in again to request a new code.")
        return redirect("accounts:login")
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        _clear_login_challenge(request)
        messages.error(request, "Start sign-in again to request a new code.")
        return redirect("accounts:login")
    try:
        challenge_id = send_login_otp(user, enforce_cooldown=True)
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        request.session["pending_login_challenge"] = challenge_id
        messages.success(request, "A new login code has been sent.")
    return redirect("accounts:login_otp")


@require_http_methods(["GET", "POST"])
def password_reset_request_view(request):
    form = PasswordResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        previous_challenge = request.session.get("password_reset_challenge")
        previous_email = request.session.get("password_reset_email")
        keep_previous = (
            previous_challenge
            and previous_email == email
        )
        challenge_id = secrets.token_urlsafe(32)
        now = int(timezone.now().timestamp())
        can_send = _password_reset_request_allowed(request, now)
        user = (
            User.objects.filter(email__iexact=email).first()
            if can_send
            else None
        )

        if user is not None:
            try:
                challenge_id = send_password_reset_otp(user, challenge_id)
            except VerificationServiceUnavailable:
                logger.warning(
                    "Could not send password reset code for user %s.",
                    user.pk,
                )
                request.session["password_reset_attempts"] = 0
                request.session["password_reset_code_sent_at"] = now
            except VerificationError:
                if keep_previous:
                    challenge_id = previous_challenge
                else:
                    request.session["password_reset_attempts"] = 0
                    request.session["password_reset_code_sent_at"] = now
            else:
                request.session["password_reset_attempts"] = 0
                request.session["password_reset_code_sent_at"] = now
        elif keep_previous and not can_send:
            challenge_id = previous_challenge
        else:
            request.session["password_reset_attempts"] = 0
            request.session["password_reset_code_sent_at"] = now

        request.session["password_reset_challenge"] = challenge_id
        request.session["password_reset_email"] = email
        request.session.pop("password_reset_user_id", None)
        request.session.pop("password_reset_session_token", None)
        messages.info(
            request,
            "If an account exists for that email, a reset code will be sent.",
        )
        return redirect("accounts:password_reset_otp")

    return render(
        request,
        "accounts/password_reset_request.html",
        {"form": form},
    )


@require_http_methods(["GET", "POST"])
def password_reset_otp_view(request):
    challenge_id = request.session.get("password_reset_challenge")
    email = request.session.get("password_reset_email")
    if not challenge_id or not email:
        messages.error(request, "Start a new password reset request.")
        return redirect("accounts:password_reset_request")

    now = int(timezone.now().timestamp())
    sent_at = request.session.get("password_reset_code_sent_at", now)
    request_at = request.session.get("password_reset_last_request_at", now)
    expires_in = max(0, int(sent_at) + int(OTP_LIFETIME.total_seconds()) - now)
    resend_cooldown = max(
        0,
        int(request_at) + int(OTP_RESEND_COOLDOWN.total_seconds()) - now,
    )

    if request.method == "POST":
        if request.session.get("password_reset_attempts", 0) >= 5:
            messages.error(
                request,
                "Too many incorrect codes. Request a new reset code.",
            )
            return redirect("accounts:password_reset_otp")
        form = EmailOTPForm(request.POST)
        code = (
            form.cleaned_data["code"]
            if form.is_valid()
            else request.POST.get("code")
        )
        try:
            user, reset_token = confirm_password_reset_otp(
                challenge_id,
                code,
            )
        except VerificationError:
            attempts = request.session.get("password_reset_attempts", 0) + 1
            request.session["password_reset_attempts"] = attempts
            if attempts >= 5:
                messages.error(
                    request,
                    "Too many incorrect codes. Request a new reset code.",
                )
            else:
                messages.error(
                    request,
                    "The code is incorrect or expired. You can request another code.",
                )
            return redirect("accounts:password_reset_otp")

        request.session["password_reset_user_id"] = user.pk
        request.session["password_reset_session_token"] = reset_token
        request.session.pop("password_reset_challenge", None)
        request.session.pop("password_reset_email", None)
        request.session.pop("password_reset_attempts", None)
        request.session.pop("password_reset_code_sent_at", None)
        messages.success(
            request,
            "Email code verified. Choose a new password.",
        )
        return redirect("accounts:password_reset_new")

    return render(
        request,
        "accounts/password_reset_otp.html",
        {
            "email_otp_form": EmailOTPForm(),
            "verification_email": email,
            "otp_expires_in": expires_in,
            "resend_cooldown": resend_cooldown,
        },
    )


@require_POST
def password_reset_resend_view(request):
    email = request.session.get("password_reset_email")
    challenge_id = request.session.get("password_reset_challenge")
    if not email or not challenge_id:
        messages.error(request, "Start a new password reset request.")
        return redirect("accounts:password_reset_request")

    now = int(timezone.now().timestamp())
    if _password_reset_request_allowed(request, now):
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            request.session["password_reset_challenge"] = secrets.token_urlsafe(32)
            request.session["password_reset_attempts"] = 0
            request.session["password_reset_code_sent_at"] = now
        else:
            try:
                challenge_id = resend_password_reset_otp(user, challenge_id)
            except VerificationServiceUnavailable:
                logger.warning(
                    "Could not resend password reset code for user %s.",
                    user.pk,
                )
            except VerificationError:
                pass
            else:
                request.session["password_reset_challenge"] = challenge_id
                request.session["password_reset_attempts"] = 0
                request.session["password_reset_code_sent_at"] = now

    messages.info(
        request,
        "If an account exists for that email, a reset code will be sent when available.",
    )
    return redirect("accounts:password_reset_otp")


@require_http_methods(["GET", "POST"])
def password_reset_new_view(request):
    user_id = request.session.get("password_reset_user_id")
    reset_token = request.session.get("password_reset_session_token")
    user = password_reset_session_user(user_id, reset_token)
    if user is None:
        request.session.pop("password_reset_user_id", None)
        request.session.pop("password_reset_session_token", None)
        messages.error(
            request,
            "Your password reset session expired. Request a new code.",
        )
        return redirect("accounts:password_reset_request")

    form = SetPasswordForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            complete_password_reset(
                user.pk,
                reset_token,
                form.cleaned_data["new_password1"],
            )
        except VerificationError:
            request.session.pop("password_reset_user_id", None)
            request.session.pop("password_reset_session_token", None)
            messages.error(
                request,
                "Your password reset session expired. Request a new code.",
            )
            return redirect("accounts:password_reset_request")

        request.session.pop("password_reset_user_id", None)
        request.session.pop("password_reset_session_token", None)
        messages.success(
            request,
            "Your password has been reset. Sign in with your new password.",
        )
        return redirect("accounts:login")

    return render(
        request,
        "accounts/password_reset_new.html",
        {"form": form},
    )


@login_required
def dashboard(request):

    if request.user.is_admin:
        return redirect("admin_dashboard")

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
def resend_email_verification(request):
    user = _verification_user(request)
    if user is None:
        messages.error(request, "Start account verification again to request a code.")
        return redirect("accounts:login")
    if user.is_admin:
        return redirect("accounts:dashboard")
    try:
        send_email_verification(user, request)
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            "A new email verification code has been sent.",
        )
    return redirect("accounts:verification_pending")


def verification_pending(request):
    user = _verification_user(request)
    if user is None:
        messages.error(request, "Start account verification again to request a code.")
        return redirect("accounts:login")
    state = VerificationState.objects.filter(user=user).first()
    has_pending_email_change = bool(state and state.pending_email_change)
    if (
        user.is_admin
        or (user.is_email_verified and not has_pending_email_change)
    ):
        return redirect(
            "accounts:dashboard"
            if request.user.is_authenticated
            else "accounts:login"
        )
    now = timezone.now()
    expires_at = state.email_verification_expires_at if state else None
    last_sent_at = state.email_last_sent_at if state else None
    return render(
        request,
        "accounts/verification_pending.html",
        {
            "email_otp_form": EmailOTPForm(),
            "verification_email": (
                state.email_verification_address
                if state and state.email_verification_address
                else user.email
            ),
            "otp_expires_in": (
                max(0, int((expires_at - now).total_seconds()))
                if expires_at
                else 0
            ),
            "resend_cooldown": (
                max(
                    0,
                    int(
                        (
                            last_sent_at
                            + OTP_RESEND_COOLDOWN
                            - now
                        ).total_seconds()
                    ),
                )
                if last_sent_at
                else 0
            ),
            "is_email_change": has_pending_email_change,
            "is_registration_verification": (
                not request.user.is_authenticated
                and request.session.get("pending_registration_user_id") == user.pk
            ),
        },
    )


@require_http_methods(["GET", "POST"])
def verify_email(request):
    user = _verification_user(request)
    if user is None:
        messages.error(request, "Start account verification again to request a code.")
        return redirect("accounts:login")
    if request.method == "GET":
        messages.error(
            request,
            "Email verification links are no longer supported. Enter the code sent to your email.",
        )
        return redirect("accounts:verification_pending")

    form = EmailOTPForm(request.POST)
    if not form.is_valid():
        try:
            confirm_email_verification(user, request.POST.get("code"))
        except VerificationError as error:
            messages.error(request, str(error))
        return redirect("accounts:verification_pending")

    state = VerificationState.objects.filter(user=user).first()
    is_email_change = bool(state and state.pending_email_change)
    try:
        confirm_email_verification(user, form.cleaned_data["code"])
    except VerificationError as error:
        messages.error(request, str(error))
    else:
        if not is_email_change:
            request.session.pop("pending_registration_user_id", None)
            if request.user.is_authenticated:
                logout(request)
        messages.success(request, "Your email address has been verified.")
        if is_email_change:
            return redirect("customers:profile")
        if not request.user.is_authenticated:
            messages.info(request, "Please log in to continue.")
            return redirect("accounts:login")
        return redirect("accounts:dashboard")
    if is_email_change:
        return redirect("customers:profile")
    return redirect("accounts:verification_pending")


def _start_login_challenge(request, user, next_url):
    challenge_id = send_login_otp(user)
    request.session.pop("pending_registration_user_id", None)
    request.session["pending_login_user_id"] = user.pk
    request.session["pending_login_backend"] = user.backend
    request.session["pending_login_next"] = _safe_next(
        request,
        next_url,
        reverse("accounts:dashboard"),
    )
    request.session["pending_login_challenge"] = challenge_id
    messages.info(request, "A login code has been sent to your email.")


def _clear_login_challenge(request):
    for key in _LOGIN_SESSION_KEYS:
        request.session.pop(key, None)


def _verification_user(request):
    if request.user.is_authenticated:
        return request.user
    user_id = request.session.get("pending_registration_user_id")
    if not user_id:
        return None
    return User.objects.filter(pk=user_id, is_active=True).first()


def _safe_next(request, candidate, default):
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return default


def _password_reset_request_allowed(request, now):
    try:
        window_start = int(
            request.session.get("password_reset_window_started_at", 0)
        )
        requests_in_window = int(
            request.session.get("password_reset_requests_in_window", 0)
        )
        last_request = int(
            request.session.get("password_reset_last_request_at", 0)
        )
    except (TypeError, ValueError):
        window_start = 0
        requests_in_window = 0
        last_request = 0

    if not window_start or now - window_start >= 3600:
        window_start = now
        requests_in_window = 0
    if (
        requests_in_window >= OTP_SEND_LIMIT
        or (last_request and now - last_request < 60)
    ):
        return False

    request.session["password_reset_window_started_at"] = window_start
    request.session["password_reset_requests_in_window"] = (
        requests_in_window + 1
    )
    request.session["password_reset_last_request_at"] = now
    return True
