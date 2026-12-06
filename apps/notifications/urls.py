
from django.urls import path
from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.notification_list, name="list"),
    path("read/<int:pk>/", views.mark_as_read, name="read"),
    path("read-all/", views.mark_all_as_read, name="read_all"),
    path("delete/<int:pk>/", views.delete_notification, name="delete"),
]
