
from django.contrib import admin
from .models import TenantProfile


@admin.register(TenantProfile)
class TenantProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "gender",
        "occupation",
        "city",
        "state",
        "created_at",
    )

    search_fields = (
        "user__username",
        "user__email",
        "user__phone",
        "city",
        "occupation",
    )

    list_filter = ("gender", "state", "occupation")
    readonly_fields = ("created_at", "updated_at")
