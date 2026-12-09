
from django.urls import path
from . import views

app_name = "owners"

urlpatterns = [
    path("admin/create/", views.create_owner, name="create"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("profile/", views.profile_view, name="profile"),
]
