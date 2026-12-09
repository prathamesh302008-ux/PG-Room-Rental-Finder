
from django.contrib import admin
from .models import Payment, Refund, WebhookEvent


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "booking",
        "rent_invoice",
        "payment_type",
        "amount",
        "status",
        "gateway_name",
        "created_at",
    )

    list_filter = (
        "status",
        "payment_type",
        "gateway_name",
    )

    search_fields = (
        "user__username",
        "gateway_order_id",
        "gateway_payment_id",
        "rent_invoice__id",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "gateway_signature",
    )


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "booking",
        "original_payment",
        "amount",
        "status",
        "gateway_refund_id",
        "requested_at",
        "processed_at",
    )
    list_filter = ("status", "requested_at")
    search_fields = ("booking__id", "gateway_refund_id", "idempotency_key")
    readonly_fields = (
        "original_payment",
        "booking",
        "amount",
        "reason",
        "idempotency_key",
        "gateway_refund_id",
        "status",
        "requested_at",
        "processed_at",
        "updated_at",
        "error_message",
    )


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = (
        "event_id",
        "event_type",
        "status",
        "attempts",
        "received_at",
        "processed_at",
    )
    list_filter = ("status", "event_type")
    search_fields = ("event_id",)
    readonly_fields = tuple(field.name for field in WebhookEvent._meta.fields)
