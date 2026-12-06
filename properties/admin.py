from django.contrib import admin
from django.utils import timezone
from .models import District, City, Amenity, Property, PropertyImage, Favorite, Inquiry, Review, VisitRequest, VerifiedStay, Notification, ContactSubmission
from .notifications import notify_user


class PropertyImageInline(admin.TabularInline):
    model = PropertyImage
    extra = 1


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ('name', 'state')
    search_fields = ('name',)


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ('name', 'district', 'is_active')
    list_filter = ('district', 'is_active')
    search_fields = ('name', 'district__name')


@admin.register(Amenity)
class AmenityAdmin(admin.ModelAdmin):
    list_display = ('name', 'icon_code')
    search_fields = ('name',)


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner', 'city', 'monthly_rent', 'property_type', 'room_type', 'gender', 'status', 'is_approved', 'created_at')
    list_filter = ('status', 'is_approved', 'property_type', 'room_type', 'gender', 'city', 'furnished', 'ac', 'wifi')
    search_fields = ('name', 'area', 'city__name', 'owner__username', 'owner__email')
    inlines = [PropertyImageInline]
    actions = ['approve_properties', 'reject_properties']

    def approve_properties(self, request, queryset):
        rows_updated = queryset.update(status='approved', is_approved=True)
        for property_obj in queryset.select_related('owner'):
            notify_user(user=property_obj.owner, title='Listing approved', message=f'{property_obj.name} is now publicly visible.')
        self.message_user(request, f"{rows_updated} property/properties successfully approved.")
    approve_properties.short_description = "Approve selected properties"

    def reject_properties(self, request, queryset):
        rows_updated = queryset.update(status='rejected', is_approved=False, rejection_reason='Rejected by administrator. Please review the listing and resubmit.')
        for property_obj in queryset.select_related('owner'):
            notify_user(user=property_obj.owner, title='Listing rejected', message=f'{property_obj.name} was rejected. Please review the admin feedback.')
        self.message_user(request, f"{rows_updated} property/properties marked as rejected.")
    reject_properties.short_description = "Reject selected properties"


@admin.register(PropertyImage)
class PropertyImageAdmin(admin.ModelAdmin):
    list_display = ('property', 'is_primary', 'uploaded_at')


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ('user', 'property', 'created_at')


@admin.register(Inquiry)
class InquiryAdmin(admin.ModelAdmin):
    list_display = ('name', 'phone', 'property', 'owner', 'status', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('name', 'phone', 'message', 'property__name')


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('property', 'user', 'rating', 'is_approved', 'created_at')
    list_filter = ('rating', 'is_approved')
    search_fields = ('property__name', 'user__username', 'body')


@admin.register(VerifiedStay)
class VerifiedStayAdmin(admin.ModelAdmin):
    list_display = ('property', 'guest', 'check_in', 'check_out', 'status', 'verified_by', 'verified_at')
    list_filter = ('status', 'check_in', 'check_out')
    search_fields = ('property__name', 'guest__username', 'evidence_reference')
    actions = ['verify_stays', 'reject_stays']

    @admin.action(description='Verify selected stays')
    def verify_stays(self, request, queryset):
        for stay in queryset.select_related('guest', 'property'):
            if not stay.evidence_reference.strip() or not stay.check_out:
                self.message_user(request, f'Stay #{stay.pk} needs evidence reference and check-out date before verification.', level='error')
                continue
            if stay.visit_request_id and stay.visit_request.status != 'completed':
                self.message_user(request, f'Stay #{stay.pk} is linked to a visit that is not completed.', level='error')
                continue
            stay.status = 'verified'
            stay.verified_by = request.user
            stay.verified_at = timezone.now()
            stay.save()
            notify_user(user=stay.guest, title='Stay verification completed', message=f'Your stay at {stay.property.name} was verified. You may now submit a verified-stay review.')
        self.message_user(request, 'Selected stays were verified.')

    @admin.action(description='Reject selected stays')
    def reject_stays(self, request, queryset):
        rows_updated = queryset.update(status='rejected', verified_by=request.user, verified_at=None)
        self.message_user(request, f'{rows_updated} stay record(s) rejected.')


@admin.register(VisitRequest)
class VisitRequestAdmin(admin.ModelAdmin):
    list_display = ('property', 'seeker', 'requested_for', 'status', 'created_at')
    list_filter = ('status', 'requested_for')
    search_fields = ('property__name', 'seeker__username')


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('user', 'title', 'is_read', 'created_at')
    list_filter = ('is_read', 'created_at')
    search_fields = ('user__username', 'title', 'message')


@admin.register(ContactSubmission)
class ContactSubmissionAdmin(admin.ModelAdmin):
    list_display = ('name', 'email', 'subject', 'is_resolved', 'created_at')
    list_filter = ('is_resolved', 'created_at')
    search_fields = ('name', 'email', 'subject', 'message')
