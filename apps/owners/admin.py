
from django.contrib import admin
from .models import OwnerProfile


@admin.register(OwnerProfile)
class OwnerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "business_name",
        "city",
        "verification_status",
        "is_verified",
        "created_at",
    )

    list_filter = (
        "verification_status",
        "is_verified",
        "state",
    )

    search_fields = (
        "user__username",
        "user__email",
        "business_name",
        "city",
    )

    readonly_fields = ("created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        obj.is_verified = obj.verification_status == "APPROVED"
        super().save_model(request, obj, form, change)
