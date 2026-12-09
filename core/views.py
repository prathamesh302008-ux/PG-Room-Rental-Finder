from django.shortcuts import redirect, render
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from .forms import ContactForm


def about_view(request):
    return render(request, 'core/about.html')


def privacy_view(request):
    return render(request, "core/privacy.html")


def cancellation_policy_view(request):
    return render(request, "core/cancellation_policy.html")


@login_required
def admin_dashboard(request):
    if not request.user.is_staff:
        messages.error(request, "You do not have permission to access the Admin Dashboard.")
        return redirect("accounts:dashboard")

    User = get_user_model()
    from apps.bookings.models import Booking
    from apps.owners.models import OwnerProfile
    from apps.payments.models import Payment, Refund
    from apps.properties.models import Property
    from apps.reviews.models import Review
    from apps.rent.models import RentInvoice

    context = {
        "customer_count": User.objects.filter(
            role=User.Role.CUSTOMER,
            is_staff=False,
            is_superuser=False,
        ).count(),
        "owner_count": User.objects.filter(role=User.Role.OWNER).count(),
        "pending_owner_count": OwnerProfile.objects.filter(
            verification_status="PENDING"
        ).count(),
        "property_counts": {
            "pending": Property.objects.filter(approval_status="PENDING").count(),
            "approved": Property.objects.filter(approval_status="APPROVED").count(),
            "rejected": Property.objects.filter(
                approval_status__in=["REJECTED", "SUSPENDED"]
            ).count(),
        },
        "booking_counts": {
            "total": Booking.objects.count(),
            "confirmed": Booking.objects.filter(status="CONFIRMED").count(),
            "cancelled": Booking.objects.filter(status="CANCELLED").count(),
        },
        "payment_count": Payment.objects.count(),
        "refund_count": Refund.objects.count(),
        "rent_counts": {
            "unpaid": RentInvoice.objects.filter(status="UNPAID").count(),
            "overdue": RentInvoice.objects.filter(
                status="UNPAID",
                due_date__lt=timezone.localdate(),
            ).count(),
        },
        "review_count": Review.objects.count(),
        "admin_links": [
            ("Manage customers and accounts", reverse("admin:accounts_user_changelist")),
            ("Manage customer profiles", reverse("admin:tenants_tenantprofile_changelist")),
            ("Create Owner account", reverse("owners:create")),
            ("Review Owner applications", reverse("admin:owners_ownerprofile_changelist")),
            ("Approve property listings", reverse("admin:properties_property_changelist")),
            ("Manage property photos", reverse("admin:properties_propertyimage_changelist")),
            ("Ownership transfer history", reverse("admin:properties_propertyownertransfer_changelist")),
            ("Manage bookings", reverse("admin:bookings_booking_changelist")),
            ("Review payments", reverse("admin:payments_payment_changelist")),
            ("Review refunds", reverse("admin:payments_refund_changelist")),
            ("Moderate customer reviews", reverse("admin:reviews_review_changelist")),
            ("Manage monthly rent invoices", reverse("admin:rent_rentinvoice_changelist")),
            ("Review rent reminders", reverse("admin:rent_rentreminder_changelist")),
            ("Manage contact submissions", reverse("admin:core_contactsubmission_changelist")),
            ("Manage notifications", reverse("admin:notifications_notification_changelist")),
            ("Manage conversations", reverse("admin:chat_conversation_changelist")),
            ("Manage messages", reverse("admin:chat_message_changelist")),
            ("Manage saved properties", reverse("admin:properties_favorite_changelist")),
            ("Manage premium plans", reverse("admin:subscriptions_subscriptionplan_changelist")),
        ],
    }
    return render(request, "core/admin_dashboard.html", context)


def contact_view(request):
    if request.method == 'POST':
        form = ContactForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Your message has been received. Our team will get back to you shortly.")
            return redirect('contact')
        messages.error(request, 'Please correct the errors below.')
    else:
        form = ContactForm()
    return render(request, 'core/contact.html', {'form': form})


def custom_404(request, exception=None):
    return render(request, '404.html', status=404)


def custom_500(request):
    return render(request, '500.html', status=500)
