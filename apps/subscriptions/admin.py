
from django.contrib import admin
from .models import SubscriptionPlan, OwnerSubscription


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "price",
        "duration_days",
        "property_limit",
        "is_active",
        "is_premium",
    )

    list_filter = ("is_active", "is_premium", "duration_days")
    search_fields = ("name",)


@admin.register(OwnerSubscription)
class OwnerSubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        "owner",
        "plan",
        "start_date",
        "end_date",
        "status",
    )

    list_filter = ("status",)
    search_fields = ("owner__username", "plan__name")
