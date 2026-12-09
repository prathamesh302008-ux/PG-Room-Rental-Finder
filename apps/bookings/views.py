
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.conf import settings
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.properties.models import Property
from .models import Booking, BookingExtension
from .services import (
    BookingOperationError,
    cancel_booking as cancel_booking_operation,
    cancel_extension as cancel_extension_operation,
    complete_booking_for_owner,
    create_booking as reserve_booking,
    create_extension,
)
from .forms import BookingForm, BookingCancellationForm


@login_required
def create_booking(request, property_id):

    if request.user.role != "TENANT":
        messages.error(
            request,
            "Only registered customers can book properties."
        )
        return redirect("properties:list")

    if request.method == "POST":

        form = BookingForm(request.POST)

        if form.is_valid():
            try:
                booking = reserve_booking(
                    request.user,
                    property_id,
                    form.cleaned_data["move_in_date"],
                    form.cleaned_data["rental_months"],
                )
                messages.success(
                    request,
                    "Your booking has been created and one bed is reserved. "
                    "Please complete your booking token payment."
                )

                return redirect(
                    "bookings:detail",
                    pk=booking.pk
                )

            except BookingOperationError as error:
                messages.error(request, str(error))
                return redirect("properties:list")

    else:
        form = BookingForm()

    property_obj = get_object_or_404(
        Property,
        pk=property_id,
        approval_status="APPROVED",
        is_available=True,
        available_beds__gt=0
    )

    return render(
        request,
        "bookings/create_booking.html",
        {
            "form": form,
            "property": property_obj,
            "token_amount": (
                settings.BOOKING_TOKEN_AMOUNT
                or property_obj.token_amount
            ),
        }
    )


@login_required
def my_bookings(request):

    if request.user.is_staff:
        bookings = Booking.objects.all().select_related(
            "tenant",
            "property"
        ).prefetch_related("property__images")

    elif request.user.role == "TENANT":
        bookings = Booking.objects.filter(
            tenant=request.user
        ).select_related("property").prefetch_related("property__images")

    elif request.user.role == "OWNER":
        bookings = Booking.objects.filter(
            property__owner=request.user
        ).select_related(
            "tenant",
            "property",
        ).prefetch_related("property__images")

    else:
        messages.error(request, "Access denied.")
        return redirect("accounts:dashboard")

    return render(
        request,
        "bookings/my_bookings.html",
        {"bookings": bookings}
    )


@login_required
def booking_detail(request, pk):

    booking = get_object_or_404(
        Booking.objects.select_related(
            "tenant",
            "property",
            "property__owner"
        ).prefetch_related("property__images"),
        pk=pk
    )

    is_tenant = booking.tenant_id == request.user.id
    is_owner = booking.property.owner_id == request.user.id

    if not (is_tenant or is_owner or request.user.is_staff):
        messages.error(
            request,
            "You are not allowed to view this booking."
        )
        return redirect("bookings:my_bookings")

    return render(
        request,
        "bookings/booking_detail.html",
        {
            "booking": booking,
            "can_complete_booking": (
                is_owner
                and booking.status == "CONFIRMED"
                and booking.end_date <= timezone.localdate()
            ),
        }
    )


@login_required
@require_POST
def complete_booking(request, pk):
    try:
        complete_booking_for_owner(pk, request.user)
    except BookingOperationError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            "The completed stay is recorded and the bed is available again.",
        )
    return redirect("bookings:detail", pk=pk)


@login_required
def cancel_booking(request, pk):
    if request.user.role != "TENANT":
        messages.error(
            request,
            "Only customers can cancel their bookings."
        )
        return redirect("bookings:my_bookings")

    booking = get_object_or_404(
        Booking.objects.select_related("property"),
        pk=pk,
        tenant=request.user
    )

    if request.method == "POST":
        form = BookingCancellationForm(request.POST)
        if form.is_valid():
            try:
                booking = cancel_booking_operation(
                    pk,
                    request.user,
                    form.cleaned_data["cancellation_reason"],
                )
            except BookingOperationError as error:
                messages.error(request, str(error))
                return redirect("bookings:my_bookings")
            messages.success(
                request,
                "Booking cancelled and reserved bed released. "
                f"Calculated refund: ₹{booking.refund_amount}. "
                f"Refund status: {booking.get_refund_status_display()}."
            )
            return redirect("bookings:my_bookings")
    else:
        form = BookingCancellationForm()

    return render(
        request,
        "bookings/cancel_booking.html",
        {
            "booking": booking,
            "form": form,
            "refund_amount": booking.cancellation_refund_amount(),
        }
    )


@login_required
def extend_booking(request, pk):
    if request.user.role != "TENANT":
        messages.error(request, "Only customers can extend bookings.")
        return redirect("bookings:my_bookings")
    booking = get_object_or_404(Booking, pk=pk, tenant=request.user)
    if request.method == "POST":
        try:
            create_extension(
                pk,
                request.user,
                int(request.POST.get("duration_months", "1")),
            )
        except (BookingOperationError, ValueError) as error:
            messages.error(request, str(error))
            return redirect("bookings:detail", pk=pk)
        messages.info(
            request,
            "Extension created. Pay the next-period rent to confirm it.",
        )
        return redirect("bookings:extend", pk=booking.pk)
    extensions = BookingExtension.objects.filter(booking=booking)
    return render(
        request,
        "bookings/extend_booking.html",
        {"booking": booking, "extensions": extensions},
    )


@login_required
@require_POST
def cancel_extension(request, extension_id):
    try:
        extension = cancel_extension_operation(
            extension_id,
            request.user,
        )
    except BookingOperationError as error:
        messages.error(request, str(error))
        return redirect("bookings:my_bookings")
    messages.success(request, "The unpaid extension was cancelled.")
    return redirect("bookings:extend", pk=extension.booking_id)
