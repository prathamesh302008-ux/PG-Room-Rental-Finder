
from django.contrib import admin
from .models import Favorite, Property, PropertyImage


class PropertyImageInline(admin.TabularInline):
    model = PropertyImage
    extra = 1


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "owner",
        "property_type",
        "monthly_rent",
        "city",
        "approval_status",
        "is_available",
    )

    list_filter = (
        "approval_status",
        "property_type",
        "city",
        "is_available",
    )

    search_fields = (
        "title",
        "owner__username",
        "city",
        "address",
    )

    list_editable = ("is_available",)
    inlines = [PropertyImageInline]
    readonly_fields = ("created_at", "updated_at")


@admin.register(PropertyImage)
class PropertyImageAdmin(admin.ModelAdmin):
    list_display = ("property", "caption", "is_primary", "uploaded_at")
    list_filter = ("is_primary",)
    search_fields = ("property__title", "caption")


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ("user", "property", "created_at")
    search_fields = ("user__username", "property__title")
    readonly_fields = ("created_at",)
