from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve


_VERIFICATION_SAFE_VIEWS = {
    "accounts:home",
    "accounts:login",
    "accounts:login_otp",
    "accounts:resend_login_otp",
    "accounts:password_reset_request",
    "accounts:password_reset_otp",
    "accounts:password_reset_resend",
    "accounts:password_reset_new",
    "accounts:register",
    "accounts:logout",
    "accounts:verification_pending",
    "accounts:resend_email_verification",
    "accounts:verify_email",
    "accounts:password_change",
    "accounts:password_change_done",
    "about",
    "contact",
    "privacy",
    "cancellation_policy",
    "terms",
    "customers:profile",
    "customers:request_email_change",
    "customers:resend_email_change_verification",
    "owners:profile",
    "owners:create",
    "properties:list",
    "properties:detail",
    "api:register",
    "api:login",
    "api:login-otp-confirm",
    "api:login-otp-resend",
    "api:logout",
    "api:profile",
    "api:email-verification",
    "api:email-verification-confirm",
    "api:property-categories",
    "api:api-properties-list",
    "api:api-properties-detail",
    "api:schema",
    "api:docs",
}


class EmailVerificationRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if (
            not user.is_authenticated
            or user.is_admin
            or user.is_email_verified
            or request.path.startswith("/static/")
            or request.path.startswith("/media/")
        ):
            return self.get_response(request)

        try:
            view_name = resolve(request.path_info).view_name
        except Resolver404:
            return self.get_response(request)

        if view_name in _VERIFICATION_SAFE_VIEWS:
            return self.get_response(request)
        if view_name in {
            "properties:list",
            "properties:detail",
            "api:api-properties-list",
            "api:api-properties-detail",
            "api:property-categories",
        } and request.method in {"GET", "HEAD", "OPTIONS"}:
            return self.get_response(request)

        if request.path_info.startswith("/api/"):
            return JsonResponse(
                {"detail": "Please verify your email address."},
                status=403,
            )

        messages.info(request, "Please verify your email address.")
        return redirect("accounts:verification_pending")
