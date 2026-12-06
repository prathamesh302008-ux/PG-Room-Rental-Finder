
from django.urls import path
from . import views

app_name = "subscriptions"

urlpatterns = [
    path("", views.plan_list, name="plans"),
    path("my/", views.my_subscription, name="my_subscription"),
    path(
        "subscribe/<int:plan_id>/",
        views.subscribe,
        name="subscribe"
    ),
    path(
        "renew/<int:plan_id>/",
        views.subscribe,
        name="renew",
    ),
]
