from django.contrib import admin

from .models import RentInvoice, RentReminder


@admin.register(RentInvoice)
class RentInvoiceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "booking",
        "period_start",
        "due_date",
        "amount",
        "status",
        "payment_method",
        "paid_at",
    )
    list_filter = ("status", "payment_method", "due_date")
    search_fields = (
        "booking__tenant__username",
        "booking__property__title",
        "offline_reference",
    )
    readonly_fields = tuple(field.name for field in RentInvoice._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_staff

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RentReminder)
class RentReminderAdmin(admin.ModelAdmin):
    list_display = (
        "invoice",
        "channel",
        "reminder_date",
        "status",
        "attempt_count",
        "sent_at",
    )
    list_filter = ("channel", "status", "reminder_date")
    readonly_fields = tuple(field.name for field in RentReminder._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_staff

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
