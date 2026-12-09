import calendar
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.properties.models import Property
from apps.payments.services import create_refund_request, submit_refund
from apps.notifications.models import Notification
from apps.rent.models import RentInvoice

from .models import Booking, BookingExtension


class BookingOperationError(Exception):
    pass


def create_booking(customer, property_id, move_in_date, rental_months):
    if customer.role != "TENANT":
        raise BookingOperationError("Only customers can book properties.")
    if rental_months < 1:
        raise BookingOperationError("Bookings must be for at least one month.")

    with transaction.atomic():
        property_obj = Property.objects.select_for_update().filter(
            pk=property_id,
            approval_status="APPROVED",
            is_available=True,
        ).first()
        if property_obj is None or property_obj.available_beds < 1:
            raise BookingOperationError("This property has no available beds.")
        if property_obj.owner_id == customer.pk:
            raise BookingOperationError("You cannot book your own property.")

        token_amount = settings.BOOKING_TOKEN_AMOUNT or property_obj.token_amount
        booking = Booking.objects.create(
            tenant=customer,
            property=property_obj,
            move_in_date=move_in_date,
            rental_months=rental_months,
            monthly_rent=property_obj.monthly_rent,
            token_amount=token_amount,
            status="TOKEN_PENDING",
            payment_status="PENDING",
        )
        property_obj.available_beds -= 1
        if property_obj.available_beds == 0:
            property_obj.is_available = False
        property_obj.save(
            update_fields=[
                "available_beds",
                "is_available",
                "updated_at",
            ]
        )
    return booking


def cancel_booking(booking_id, customer, reason):
    refund_id = None
    with transaction.atomic():
        booking = Booking.objects.select_for_update().select_related(
            "property"
        ).filter(pk=booking_id, tenant=customer).first()
        if booking is None:
            raise BookingOperationError("Booking not found.")
        if booking.status in {
            "CANCELLED",
            "COMPLETED",
            "REJECTED",
            "EXPIRED",
        }:
            raise BookingOperationError("This booking cannot be cancelled.")

        booking.cancellation_reason = reason
        booking.cancelled_at = timezone.now()
        booking.refund_amount = booking.cancellation_refund_amount(
            booking.cancelled_at
        )
        if booking.payment_status != "TOKEN_PAID":
            booking.refund_amount = 0
            booking.refund_status = "NOT_APPLICABLE"
        elif booking.refund_amount == 0:
            booking.refund_status = "FORFEITED"
        else:
            booking.refund_status = "PENDING"
        booking.status = "CANCELLED"
        booking.save(
            update_fields=[
                "cancellation_reason",
                "cancelled_at",
                "refund_amount",
                "refund_status",
                "status",
                "updated_at",
            ]
        )
        RentInvoice.objects.filter(
            booking=booking,
            status=RentInvoice.Status.UNPAID,
            period_start__gte=timezone.localdate(),
        ).update(
            status=RentInvoice.Status.VOID,
            updated_at=timezone.now(),
        )

        if booking.payment_status == "TOKEN_PAID" and booking.refund_amount > 0:
            refund, _ = create_refund_request(
                booking,
                booking.refund_amount,
                reason or "Customer cancellation",
                f"booking-cancellation-{booking.pk}",
            )
            refund_id = refund.pk

        property_obj = Property.objects.select_for_update().get(
            pk=booking.property_id
        )
        property_obj.available_beds = min(
            property_obj.available_beds + 1,
            property_obj.total_beds,
        )
        if property_obj.available_beds > 0:
            property_obj.is_available = True
        property_obj.save(
            update_fields=[
                "available_beds",
                "is_available",
                "updated_at",
            ]
        )

    if refund_id is not None:
        submit_refund(refund_id)
        booking.refresh_from_db()
    return booking


def complete_booking_for_owner(booking_id, owner):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().filter(
            pk=booking_id,
            property__owner=owner,
        ).select_related("property", "tenant").first()
        if booking is None or owner.role != "OWNER":
            raise BookingOperationError("Booking not found.")
        if booking.status != "CONFIRMED":
            raise BookingOperationError(
                "Only confirmed bookings can be marked complete."
            )
        if booking.end_date > timezone.localdate():
            raise BookingOperationError(
                "A booking can be completed only after its stay ends."
            )

        booking.status = "COMPLETED"
        booking.save(update_fields=["status", "updated_at"])

        property_obj = Property.objects.select_for_update().get(
            pk=booking.property_id
        )
        property_obj.available_beds = min(
            property_obj.available_beds + 1,
            property_obj.total_beds,
        )
        if property_obj.available_beds:
            property_obj.is_available = True
        property_obj.save(
            update_fields=[
                "available_beds",
                "is_available",
                "updated_at",
            ]
        )
        Notification.objects.create(
            recipient=booking.tenant,
            title="Booking completed",
            message=(
                f"Your stay at {booking.property.title} is marked complete. "
                "You can now leave a property review."
            ),
            notification_type="BOOKING",
        )
    return booking


def cancel_extension(extension_id, customer):
    if customer.role != "TENANT":
        raise BookingOperationError("Only customers can cancel extensions.")
    with transaction.atomic():
        extension = BookingExtension.objects.select_for_update().filter(
            pk=extension_id,
            booking__tenant=customer,
        ).first()
        if extension is None:
            raise BookingOperationError("Extension not found.")
        if extension.status != "PENDING":
            raise BookingOperationError(
                "Only unpaid pending extensions can be cancelled."
            )
        extension.status = "CANCELLED"
        extension.save(update_fields=["status"])
    return extension


def create_extension(booking_id, customer, duration_months):
    if duration_months < 1:
        raise BookingOperationError("An extension must be at least one month.")
    with transaction.atomic():
        booking = Booking.objects.select_for_update().filter(
            pk=booking_id,
            tenant=customer,
            status="CONFIRMED",
            payment_status="TOKEN_PAID",
        ).first()
        if booking is None:
            raise BookingOperationError(
                "Only a confirmed, paid booking can be extended."
            )
        if booking.end_date < timezone.localdate():
            raise BookingOperationError(
                "The booking has expired and can no longer be extended."
            )
        pending = BookingExtension.objects.filter(
            booking=booking,
            status="PENDING",
        ).exists()
        if pending:
            raise BookingOperationError(
                "Complete or cancel the pending extension first."
            )
        property_obj = Property.objects.select_for_update().get(
            pk=booking.property_id
        )
        proposed_end = _end_date_after_months(
            booking.move_in_date,
            booking.rental_months + duration_months,
        )
        other_bookings = Booking.objects.filter(
            property_id=booking.property_id,
            status__in=["PENDING", "TOKEN_PENDING", "CONFIRMED"],
            move_in_date__lt=proposed_end,
        ).exclude(pk=booking.pk)
        occupancy_events = []
        for other in other_bookings:
            other_end = other.end_date
            if other_end > booking.end_date:
                occupancy_events.append(
                    (max(other.move_in_date, booking.end_date), 1)
                )
                occupancy_events.append((min(other_end, proposed_end), -1))
        occupancy = 0
        max_other_occupancy = 0
        for _, change in sorted(occupancy_events, key=lambda event: (event[0], event[1])):
            occupancy += change
            max_other_occupancy = max(max_other_occupancy, occupancy)
        if max_other_occupancy >= property_obj.total_beds:
            raise BookingOperationError(
                "The extension period overlaps fully allocated property dates."
            )
        return BookingExtension.objects.create(
            booking=booking,
            start_date=booking.end_date,
            duration_months=duration_months,
            amount=booking.monthly_rent * duration_months,
            status="PENDING",
        )


def _end_date_after_months(start_date, months):
    month_index = start_date.month - 1 + months
    year = start_date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start_date.day, calendar.monthrange(year, month)[1])
    return start_date.replace(year=year, month=month, day=day)
