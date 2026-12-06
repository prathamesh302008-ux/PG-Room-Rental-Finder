
from django.contrib import admin
from .models import Booking


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "tenant",
        "property",
        "move_in_date",
        "rental_months",
        "monthly_rent",
        "token_amount",
        "status",
        "payment_status",
    )

    list_filter = (
        "status",
        "payment_status",
        "move_in_date",
    )

    search_fields = (
        "tenant__username",
        "property__title",
    )

    readonly_fields = ("created_at", "updated_at")
