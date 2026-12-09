
from django.urls import path
from django.contrib.auth import views as auth_views
from django.urls import reverse_lazy
from . import views

app_name = 'accounts'

urlpatterns = [
    path('', views.home, name='home'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path("login/verify/", views.login_otp_view, name="login_otp"),
    path(
        "login/verify/resend/",
        views.resend_login_otp_view,
        name="resend_login_otp",
    ),
    path(
        "password/reset/",
        views.password_reset_request_view,
        name="password_reset_request",
    ),
    path(
        "password/reset/verify/",
        views.password_reset_otp_view,
        name="password_reset_otp",
    ),
    path(
        "password/reset/verify/resend/",
        views.password_reset_resend_view,
        name="password_reset_resend",
    ),
    path(
        "password/reset/new/",
        views.password_reset_new_view,
        name="password_reset_new",
    ),
    path('logout/', views.logout_view, name='logout'),
    path(
        "verification/email/send/",
        views.resend_email_verification,
        name="resend_email_verification",
    ),
    path(
        "verification/email/pending/",
        views.verification_pending,
        name="verification_pending",
    ),
    path(
        "verification/email/confirm/",
        views.verify_email,
        name="verify_email",
    ),
    path(
        "password/change/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/password_change.html",
            success_url=reverse_lazy("accounts:password_change_done"),
        ),
        name="password_change",
    ),
    path(
        "password/change/done/",
        auth_views.PasswordChangeDoneView.as_view(
            template_name="accounts/password_change_done.html",
        ),
        name="password_change_done",
    ),
]
