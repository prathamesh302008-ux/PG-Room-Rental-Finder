from django.urls import path

from . import views


app_name = "rent"

urlpatterns = [
    path("", views.customer_invoices, name="customer"),
    path("owner/", views.owner_invoices, name="owner"),
    path("admin/", views.admin_invoices, name="admin"),
    path(
        "<int:invoice_id>/confirm-offline/",
        views.confirm_offline_payment,
        name="confirm_offline",
    ),
]
