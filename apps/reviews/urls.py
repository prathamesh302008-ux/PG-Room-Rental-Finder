
from django.urls import path
from . import views

app_name = "reviews"

urlpatterns = [
    path(
        "property/<int:property_id>/",
        views.property_reviews,
        name="property_reviews"
    ),
    path(
        "property/<int:property_id>/add/",
        views.add_review,
        name="add"
    ),
]
