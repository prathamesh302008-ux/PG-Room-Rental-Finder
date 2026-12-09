
from django.urls import path
from . import views

app_name = "customers"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("profile/", views.profile_view, name="profile"),
    path(
        "profile/email/change/",
        views.request_email_change,
        name="request_email_change",
    ),
    path(
        "profile/email/resend/",
        views.resend_email_change_verification,
        name="resend_email_change_verification",
    ),
]
