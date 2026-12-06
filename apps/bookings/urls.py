
from django.urls import path
from . import views

app_name = "bookings"

urlpatterns = [
    path("", views.my_bookings, name="my_bookings"),
    path("create/<int:property_id>/", views.create_booking, name="create"),
    path("<int:pk>/", views.booking_detail, name="detail"),
    path("<int:pk>/cancel/", views.cancel_booking, name="cancel"),
    path("<int:pk>/complete/", views.complete_booking, name="complete"),
    path("<int:pk>/extend/", views.extend_booking, name="extend"),
    path(
        "extensions/<int:extension_id>/cancel/",
        views.cancel_extension,
        name="cancel_extension",
    ),
]
