
from django.urls import path
from . import views

app_name = "properties"

urlpatterns = [
    path("", views.property_list, name="list"),
    path("favorites/", views.favorite_list, name="favorites"),
    path("favorites/<int:property_id>/toggle/", views.toggle_favorite, name="toggle_favorite"),
    path("add/", views.add_property, name="add"),
    path("<int:pk>/edit/", views.edit_property, name="edit"),
    path("<int:pk>/delete/", views.delete_property, name="delete"),
    path("<int:pk>/upload-image/", views.upload_property_image, name="upload_image"),
    path(
        "<int:pk>/images/<int:image_id>/edit/",
        views.edit_property_image,
        name="edit_image",
    ),
    path(
        "<int:pk>/images/<int:image_id>/delete/",
        views.delete_property_image,
        name="delete_image",
    ),
    path("<slug:slug>/", views.property_detail, name="detail"),
]
