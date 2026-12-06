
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
    path('logout/', views.logout_view, name='logout'),
    path(
        "verification/email/send/",
        views.resend_email_verification,
        name="resend_email_verification",
    ),
    path(
        "verification/email/confirm/",
        views.verify_email,
        name="verify_email",
    ),
    path(
        "verification/phone/send/",
        views.send_phone_code,
        name="send_phone_code",
    ),
    path(
        "verification/phone/confirm/",
        views.verify_phone_code,
        name="verify_phone_code",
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
