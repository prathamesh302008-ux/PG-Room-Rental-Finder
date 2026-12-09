import calendar
import logging
import smtplib
from datetime import date, timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.notifications.models import Notification

from .models import RentInvoice, RentReminder


logger = logging.getLogger(__name__)


class RentOperationError(Exception):
    pass


def _month_offset(anchor, months):
    month_index = anchor.month - 1 + months
    year = anchor.year + month_index // 12
    month = month_index % 12 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def ensure_booking_rent_invoices(booking, first_period=0, period_count=None):
    if booking.status != "CONFIRMED" or booking.payment_status != "TOKEN_PAID":
        raise RentOperationError(
            "Rent invoices can only be generated for a confirmed, token-paid booking."
        )
    if first_period < 0:
        raise RentOperationError("The rental period index cannot be negative.")
    if period_count is None:
        period_count = booking.rental_months - first_period
    if period_count < 1 or first_period + period_count > booking.rental_months:
        raise RentOperationError("The requested rental periods are invalid.")

    invoices = []
    with transaction.atomic():
        for period_index in range(first_period, first_period + period_count):
            period_start = _month_offset(booking.move_in_date, period_index)
            period_end = _month_offset(booking.move_in_date, period_index + 1)
            invoice, created = RentInvoice.objects.get_or_create(
                booking=booking,
                period_start=period_start,
                defaults={
                    "period_end": period_end,
                    "due_date": period_start,
                    "amount": booking.monthly_rent,
                },
            )
            invoices.append(invoice)
            if created:
                Notification.objects.create(
                    recipient=booking.tenant,
                    title="Monthly rent invoice is ready",
                    message=(
                        f"Rent of ₹{invoice.amount} for "
                        f"{invoice.period_start:%d %b} to "
                        f"{invoice.period_end:%d %b %Y} is due "
                        f"{invoice.due_date:%d %b %Y}."
                    ),
                    notification_type="PAYMENT",
                )
    return invoices


def confirm_offline_rent_payment(invoice_id, owner, reference="", notes=""):
    if owner.role != "OWNER":
        raise RentOperationError("Only the property's Owner can confirm rent.")
    with transaction.atomic():
        invoice = RentInvoice.objects.select_for_update().select_related(
            "booking",
            "booking__tenant",
            "booking__property",
        ).filter(
            pk=invoice_id,
            booking__property__owner=owner,
        ).first()
        if invoice is None:
            raise RentOperationError("Rent invoice not found.")
        if invoice.status != RentInvoice.Status.UNPAID:
            raise RentOperationError("This rent invoice is no longer unpaid.")

        invoice.status = RentInvoice.Status.PAID
        invoice.paid_at = timezone.now()
        invoice.payment_method = RentInvoice.PaymentMethod.OFFLINE
        invoice.offline_reference = reference.strip()
        invoice.offline_notes = notes.strip()
        invoice.offline_confirmed_by = owner
        invoice.offline_confirmed_at = timezone.now()
        invoice.save(
            update_fields=[
                "status",
                "paid_at",
                "payment_method",
                "offline_reference",
                "offline_notes",
                "offline_confirmed_by",
                "offline_confirmed_at",
                "updated_at",
            ]
        )
        Notification.objects.create(
            recipient=invoice.booking.tenant,
            title="Offline rent payment confirmed",
            message=(
                f"The Owner confirmed your ₹{invoice.amount} rent payment "
                f"for {invoice.period_start:%b %Y}."
            ),
            notification_type="PAYMENT",
        )
    return invoice


def send_due_rent_reminders(window_days=3, today=None):
    if window_days < 0:
        raise ValueError("The reminder window cannot be negative.")
    today = today or timezone.localdate()
    latest_due_date = today + timedelta(days=window_days)
    invoices = RentInvoice.objects.filter(
        status=RentInvoice.Status.UNPAID,
        due_date__lte=latest_due_date,
    ).select_related(
        "booking__tenant",
        "booking__property",
    )
    result = {"sent": 0, "failed": 0, "skipped": 0}
    for invoice in invoices.iterator():
        customer = invoice.booking.tenant
        if customer.is_email_verified and customer.email:
            outcome = _deliver_reminder(invoice, today)
            result[outcome] += 1
        else:
            result["skipped"] += 1
    return result


def _deliver_reminder(invoice, reminder_date):
    try:
        reminder, _ = RentReminder.objects.get_or_create(
            invoice=invoice,
            channel=RentReminder.Channel.EMAIL,
            reminder_date=reminder_date,
            defaults={"status": RentReminder.Status.FAILED},
        )
    except IntegrityError:
        reminder = RentReminder.objects.get(
            invoice=invoice,
            channel=RentReminder.Channel.EMAIL,
            reminder_date=reminder_date,
        )

    if reminder.status == RentReminder.Status.SENT:
        return "skipped"

    due_text = (
        "is overdue"
        if invoice.due_date < reminder_date
        else f"is due on {invoice.due_date:%d %b %Y}"
    )
    body = (
        f"Monthly rent of ₹{invoice.amount} for "
        f"{invoice.booking.property.title} {due_text}. "
        "Sign in to view the invoice and payment options."
    )
    reminder.attempt_count += 1
    reminder.error_message = ""
    try:
        delivered = send_mail(
            "Monthly rent reminder",
            body,
            settings.DEFAULT_FROM_EMAIL,
            [invoice.booking.tenant.email],
            fail_silently=False,
        )
        if delivered != 1:
            raise OSError("The configured email backend did not accept the message.")
    except (
        OSError,
        smtplib.SMTPException,
    ) as error:
        reminder.status = RentReminder.Status.FAILED
        reminder.error_message = str(error)[:300]
        reminder.save(
            update_fields=["status", "attempt_count", "error_message"]
        )
        logger.warning(
            "Rent reminder delivery failed for invoice %s via %s: %s",
            invoice.pk,
            RentReminder.Channel.EMAIL,
            error,
        )
        return "failed"

    reminder.status = RentReminder.Status.SENT
    reminder.sent_at = timezone.now()
    reminder.save(
        update_fields=["status", "attempt_count", "sent_at", "error_message"]
    )
    return "sent"
