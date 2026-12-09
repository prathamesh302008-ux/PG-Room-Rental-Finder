
from django.urls import path
from . import views

app_name = "payments"

urlpatterns = [
    path("history/", views.payment_history, name="history"),
    path(
        "staff/refunds/<int:booking_id>/",
        views.request_booking_refund,
        name="request_refund",
    ),
    path(
        "staff/payments/<int:payment_id>/refund/",
        views.request_payment_refund,
        name="request_payment_refund",
    ),
    path(
        "staff/refunds/<int:refund_id>/retry/",
        views.retry_refund,
        name="retry_refund",
    ),
    path("booking/<int:booking_id>/", views.payment_detail, name="detail"),
    path(
        "booking/<int:booking_id>/pay/",
        views.initiate_payment,
        name="initiate"
    ),
    path(
        "extension/<int:extension_id>/pay/",
        views.initiate_extension_payment,
        name="extension_initiate",
    ),
    path(
        "rent/<int:invoice_id>/pay/",
        views.initiate_rent_payment,
        name="rent_initiate",
    ),
    path(
        "subscription/<int:subscription_id>/pay/",
        views.initiate_subscription_payment,
        name="subscription_initiate",
    ),
    path(
        "verify/<int:payment_id>/",
        views.verify_payment,
        name="verify",
    ),
    path(
        "failure/<int:payment_id>/",
        views.record_payment_failure,
        name="failure",
    ),
    path(
        "webhooks/razorpay/",
        views.razorpay_webhook,
        name="razorpay_webhook",
    ),
]
