
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):

    list_display = (
        "username",
        "email",
        "phone",
        "role",
        "is_active",
        "is_staff",
        "created_at",
    )

    list_filter = (
        "role",
        "is_active",
        "is_staff",
        "is_phone_verified",
        "is_email_verified",
    )

    search_fields = (
        "username",
        "email",
        "phone",
        "first_name",
        "last_name",
    )

    ordering = ("-created_at",)

    fieldsets = UserAdmin.fieldsets + (
        ("PG Room Rental Information", {
            "fields": (
                "role",
                "phone",
                "profile_photo",
                "is_phone_verified",
                "is_email_verified",
                "created_at",
                "updated_at",
            )
        }),
    )

    readonly_fields = (
        "role",
        "created_at",
        "updated_at",
    )

    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Additional Information", {
            "fields": (
                "email",
                "phone",
            )
        }),
    )
