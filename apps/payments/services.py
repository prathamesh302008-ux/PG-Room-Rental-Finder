import hashlib
import hmac
import logging
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.bookings.models import Booking, BookingExtension
from apps.notifications.models import Notification

from .gateway import PaymentGatewayError, create_refund
from .models import Payment, Refund


logger = logging.getLogger(__name__)


class WebhookProcessingError(Exception):
    pass


def create_refund_request(
    booking,
    amount,
    reason,
    idempotency_key,
    original_payment=None,
):
    amount = Decimal(amount)
    if amount <= 0:
        raise ValueError("Refund amount must be positive.")

    with transaction.atomic():
        if original_payment is not None:
            payment = Payment.objects.select_for_update().filter(
                pk=original_payment.pk,
                booking=booking,
                status__in=["SUCCESS", "REFUNDED"],
            ).exclude(gateway_payment_id="").first()
        else:
            payment = (
                Payment.objects.select_for_update()
                .filter(
                    booking=booking,
                    payment_type="BOOKING_TOKEN",
                    status__in=["SUCCESS", "REFUNDED"],
                )
                .exclude(gateway_payment_id="")
                .order_by("-created_at")
                .first()
            )
        if payment is None:
            raise ValueError("A verified Razorpay payment is required to refund.")

        existing = Refund.objects.filter(
            idempotency_key=idempotency_key
        ).first()
        if existing:
            if (
                existing.original_payment_id != payment.pk
                or existing.amount != amount
            ):
                raise ValueError("The refund idempotency key was already used.")
            return existing, False

        allocated = (
            Refund.objects.filter(original_payment=payment)
            .exclude(status="FAILED")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        if allocated + amount > payment.amount:
            raise ValueError("Refunds cannot exceed the captured payment amount.")

        refund = Refund.objects.create(
            original_payment=payment,
            booking=booking,
            amount=amount,
            reason=reason,
            idempotency_key=idempotency_key,
        )
        return refund, True


def submit_refund(refund_id):
    with transaction.atomic():
        refund = Refund.objects.select_for_update().select_related(
            "original_payment"
        ).get(pk=refund_id)
        if refund.status not in {"PENDING", "FAILED"}:
            return refund
        refund.status = "PROCESSING"
        refund.error_message = ""
        refund.save(update_fields=["status", "error_message", "updated_at"])

    try:
        result = create_refund(refund.original_payment, refund)
    except PaymentGatewayError as error:
        with transaction.atomic():
            refund = Refund.objects.select_for_update().get(pk=refund_id)
            refund.status = (
                "RECONCILIATION" if error.uncertain else "FAILED"
            )
            refund.error_message = str(error)[:500]
            refund.save(
                update_fields=["status", "error_message", "updated_at"]
            )
            _sync_refund_status(refund)
        logger.exception("Razorpay refund request failed for refund %s.", refund_id)
        return refund

    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        refund.gateway_refund_id = result["id"]
        if result.get("status") == "processed":
            refund.status = "PROCESSED"
            refund.processed_at = timezone.now()
        elif result.get("status") == "failed":
            refund.status = "FAILED"
            refund.error_message = "Razorpay reported that the refund failed."
        else:
            refund.status = "PROCESSING"
        refund.save(
            update_fields=[
                "gateway_refund_id",
                "status",
                "processed_at",
                "error_message",
                "updated_at",
            ]
        )
        _sync_refund_status(refund)
    return refund


def _sync_refund_status(refund):
    payment = refund.original_payment
    if payment.payment_type != "BOOKING_TOKEN":
        payment_refunded = (
            Refund.objects.filter(
                original_payment=payment,
                status="PROCESSED",
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        if payment_refunded >= payment.amount:
            Payment.objects.filter(pk=payment.pk).update(
                status="REFUNDED",
                updated_at=timezone.now(),
            )
        return

    booking = Booking.objects.select_for_update().get(pk=refund.booking_id)
    if refund.status == "FAILED":
        booking.refund_status = "FAILED"
    elif refund.status == "RECONCILIATION":
        booking.refund_status = "PENDING"
    elif refund.status == "PROCESSED":
        refunded = (
            Refund.objects.filter(
                booking=booking,
                status="PROCESSED",
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        booking.refund_status = (
            "PROCESSED"
            if refunded >= booking.refund_amount
            else "PENDING"
        )
        payment_refunded = (
            Refund.objects.filter(
                original_payment=refund.original_payment,
                status="PROCESSED",
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        if payment_refunded >= refund.original_payment.amount:
            Payment.objects.filter(pk=refund.original_payment_id).update(
                status="REFUNDED",
                updated_at=timezone.now(),
            )
    booking.save(update_fields=["refund_status", "updated_at"])


def apply_captured_payment(payment_id, gateway_payment, signature=""):
    generated_refund_id = None
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        if (
            gateway_payment.get("order_id") != payment.gateway_order_id
            or gateway_payment.get("amount") != int(payment.amount * 100)
            or gateway_payment.get("currency") != "INR"
            or gateway_payment.get("status") != "captured"
        ):
            raise WebhookProcessingError(
                "Razorpay payment details do not match the stored order."
            )

        gateway_payment_id = gateway_payment.get("id", "")
        if not gateway_payment_id:
            raise WebhookProcessingError("Razorpay omitted the payment ID.")
        if payment.status in {"SUCCESS", "REFUNDED"}:
            if payment.gateway_payment_id == gateway_payment_id:
                return payment, False
            raise WebhookProcessingError(
                "A different gateway payment was already applied."
            )

        payment.status = "SUCCESS"
        payment.gateway_payment_id = gateway_payment_id
        if signature:
            payment.gateway_signature = signature
        payment.save(
            update_fields=[
                "status",
                "gateway_payment_id",
                "gateway_signature",
                "updated_at",
            ]
        )

        if payment.payment_type == "BOOKING_TOKEN":
            booking = Booking.objects.select_for_update().get(
                pk=payment.booking_id
            )
            booking.payment_status = "TOKEN_PAID"
            if booking.status in {"TOKEN_PENDING", "PENDING"}:
                booking.status = "CONFIRMED"
            elif booking.status == "CANCELLED":
                booking.refund_amount = booking.cancellation_refund_amount(
                    booking.cancelled_at
                )
                booking.refund_status = (
                    "PENDING" if booking.refund_amount > 0 else "FORFEITED"
                )
            else:
                booking.refund_amount = booking.token_amount
                booking.refund_status = "PENDING"
            booking.save(
                update_fields=[
                    "payment_status",
                    "status",
                    "refund_amount",
                    "refund_status",
                    "updated_at",
                ]
            )
            if booking.status == "CONFIRMED":
                from apps.rent.services import ensure_booking_rent_invoices

                ensure_booking_rent_invoices(booking)
            if booking.refund_amount > 0 and booking.status != "CONFIRMED":
                refund, _ = create_refund_request(
                    booking,
                    booking.refund_amount,
                    "Refund for a booking that was no longer confirmable.",
                    f"late-payment-booking-{booking.pk}",
                )
                generated_refund_id = refund.pk

        elif payment.payment_type == "BOOKING_EXTENSION":
            _confirm_extension(payment)

        elif payment.payment_type == "PREMIUM_SUBSCRIPTION":
            activate_subscription(payment.subscription)
        elif payment.payment_type == "MONTHLY_RENT":
            invoice = payment.rent_invoice
            if (
                invoice is None
                or invoice.booking_id != payment.booking_id
                or invoice.amount != payment.amount
            ):
                raise WebhookProcessingError(
                    "The rent invoice does not match the stored payment."
                )
            invoice = invoice.__class__.objects.select_for_update().get(
                pk=invoice.pk
            )
            if invoice.status == "UNPAID":
                invoice.status = "PAID"
                invoice.paid_at = timezone.now()
                invoice.payment_method = "RAZORPAY"
                invoice.save(
                    update_fields=[
                        "status",
                        "paid_at",
                        "payment_method",
                        "updated_at",
                    ]
                )
                Notification.objects.create(
                    recipient=invoice.booking.tenant,
                    title="Monthly rent payment received",
                    message=(
                        f"Your online payment of ₹{invoice.amount} for "
                        f"{invoice.period_start:%b %Y} was confirmed."
                    ),
                    notification_type="PAYMENT",
                )
            else:
                refund, _ = create_refund_request(
                    invoice.booking,
                    payment.amount,
                    "Rent payment arrived after the invoice was settled or voided.",
                    f"late-rent-payment-{invoice.pk}-{payment.pk}",
                    original_payment=payment,
                )
                generated_refund_id = refund.pk
        else:
            raise WebhookProcessingError(
                "The payment type cannot be activated automatically."
            )

    if generated_refund_id is not None:
        submit_refund(generated_refund_id)
    return payment, True


def _confirm_extension(payment):
    extension = BookingExtension.objects.select_for_update().get(
        pk=payment.extension_id
    )
    booking = Booking.objects.select_for_update().get(pk=payment.booking_id)
    if (
        extension.status != "PENDING"
        or booking.status != "CONFIRMED"
        or extension.start_date != booking.end_date
    ):
        extension.status = "FAILED"
        extension.save(update_fields=["status"])
        refund, _ = create_refund_request(
            booking,
            payment.amount,
            "The extension could not be applied to the active booking.",
            f"invalid-extension-payment-{extension.pk}",
            original_payment=payment,
        )
        transaction.on_commit(lambda: submit_refund(refund.pk))
        return

    extension.status = "CONFIRMED"
    extension.confirmed_at = timezone.now()
    extension.save(update_fields=["status", "confirmed_at"])
    booking.rental_months += extension.duration_months
    booking.save(update_fields=["rental_months", "updated_at"])
    Notification.objects.create(
        recipient=booking.tenant,
        title="Booking extension confirmed",
        message=f"Your stay is extended through {booking.end_date:%d %b %Y}.",
        notification_type="BOOKING",
    )


def activate_subscription(subscription):
    from apps.subscriptions.models import OwnerSubscription
    from datetime import timedelta as duration

    from apps.properties.models import Property

    subscription = OwnerSubscription.objects.select_for_update().select_related(
        "owner", "plan"
    ).get(pk=subscription.pk)
    now = timezone.now()
    current_end = (
        OwnerSubscription.objects.filter(
            owner=subscription.owner,
            status="ACTIVE",
            end_date__gt=now,
        )
        .exclude(pk=subscription.pk)
        .order_by("-end_date")
        .values_list("end_date", flat=True)
        .first()
    )
    subscription.start_date = max(now, current_end) if current_end else now
    subscription.end_date = subscription.start_date + duration(
        days=subscription.plan.duration_days
    )
    subscription.status = "ACTIVE"
    subscription.save(
        update_fields=["start_date", "end_date", "status"]
    )
    if subscription.start_date <= now and subscription.plan.is_premium:
        Property.objects.filter(owner=subscription.owner).update(
            is_featured=False
        )
        eligible_properties = Property.objects.filter(
            owner=subscription.owner,
            approval_status="APPROVED",
        )
        featured_ids = list(
            eligible_properties.order_by("-created_at").values_list(
                "pk",
                flat=True,
            )[:subscription.plan.property_limit]
        )
        Property.objects.filter(pk__in=featured_ids).update(is_featured=True)
    elif subscription.start_date <= now:
        Property.objects.filter(owner=subscription.owner).update(
            is_featured=False
        )
    Notification.objects.create(
        recipient=subscription.owner,
        title=(
            "Premium listing activated"
            if subscription.plan.is_premium
            else "Free listing plan activated"
        ),
        message=f"{subscription.plan.name} is active through {subscription.end_date:%d %b %Y}.",
        notification_type="PROPERTY",
    )


def apply_payment_failure(payment_id, gateway_payment):
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        if (
            gateway_payment.get("order_id") != payment.gateway_order_id
            or gateway_payment.get("amount") != int(payment.amount * 100)
            or gateway_payment.get("currency") != "INR"
            or gateway_payment.get("status") != "failed"
        ):
            raise WebhookProcessingError(
                "Razorpay failure details do not match the stored order."
            )
        if payment.status != "PENDING":
            return payment, False
        payment.status = "FAILED"
        payment.gateway_payment_id = gateway_payment.get("id", "")
        payment.save(
            update_fields=["status", "gateway_payment_id", "updated_at"]
        )
        if payment.extension_id:
            BookingExtension.objects.filter(
                pk=payment.extension_id,
                status="PENDING",
            ).update(status="FAILED")
    return payment, True


def verify_webhook_signature(body, signature):
    if not settings.RAZORPAY_WEBHOOK_SECRET:
        return False
    expected = hmac.new(
        settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return bool(signature) and hmac.compare_digest(expected, signature)


def process_webhook_payload(event_type, payload):
    data = payload.get("payload", {})
    if event_type in {"payment.captured", "payment.failed"}:
        entity = data.get("payment", {}).get("entity", {})
        order_id = entity.get("order_id")
        gateway_payment_id = entity.get("id")
        if not order_id or not gateway_payment_id:
            raise WebhookProcessingError("Payment event is missing identifiers.")
        payment = Payment.objects.filter(
            gateway_order_id=order_id
        ).first()
        if payment is None:
            raise WebhookProcessingError("No matching payment order exists.")
        if event_type == "payment.captured":
            apply_captured_payment(payment.pk, entity)
        else:
            apply_payment_failure(payment.pk, entity)
        return

    if event_type in {"refund.processed", "refund.failed"}:
        entity = data.get("refund", {}).get("entity", {})
        _apply_refund_event(entity, event_type)


def reconcile_refund(refund_id, entity):
    with transaction.atomic():
        refund = Refund.objects.select_for_update().select_related(
            "original_payment"
        ).get(pk=refund_id)
        if (
            entity.get("payment_id")
            != refund.original_payment.gateway_payment_id
            or entity.get("amount") != int(refund.amount * 100)
            or not entity.get("id")
        ):
            raise WebhookProcessingError(
                "Razorpay refund details do not match the stored request."
            )
        if (
            refund.gateway_refund_id
            and refund.gateway_refund_id != entity["id"]
        ):
            raise WebhookProcessingError(
                "A different Razorpay refund was already associated with this request."
            )
        gateway_status = entity.get("status")
        if gateway_status in {"processed", "failed"}:
            _apply_refund_event(
                entity,
                f"refund.{gateway_status}",
            )
        elif gateway_status in {"pending", "created"}:
            if refund.status != "PROCESSED":
                refund.gateway_refund_id = entity["id"]
                refund.status = "PROCESSING"
                refund.save(
                    update_fields=[
                        "gateway_refund_id",
                        "status",
                        "updated_at",
                    ]
                )
        else:
            raise WebhookProcessingError(
                "Razorpay returned an unsupported refund status."
            )


def _apply_refund_event(entity, event_type):
    refund_id = entity.get("id")
    payment_id = entity.get("payment_id")
    notes = entity.get("notes") or {}
    request_key = notes.get("refund_request_id")

    refunds = Refund.objects.select_for_update()
    if request_key:
        refund = refunds.filter(idempotency_key=request_key).first()
    elif refund_id:
        refund = refunds.filter(gateway_refund_id=refund_id).first()
    else:
        refund = None
    if refund is None and payment_id and entity.get("amount"):
        matching = list(
            refunds.filter(
                original_payment__gateway_payment_id=payment_id,
                amount=Decimal(entity["amount"]) / Decimal("100"),
                status__in=["PROCESSING", "RECONCILIATION"],
            )[:2]
        )
        if len(matching) == 1:
            refund = matching[0]
    if refund is None:
        raise WebhookProcessingError("No matching refund request exists.")
    refund = Refund.objects.select_related("original_payment").get(pk=refund.pk)
    if (
        entity.get("payment_id") != refund.original_payment.gateway_payment_id
        or entity.get("amount") != int(refund.amount * 100)
    ):
        raise WebhookProcessingError(
            "Razorpay refund details do not match the stored request."
        )
    if (
        refund.gateway_refund_id
        and refund_id
        and refund.gateway_refund_id != refund_id
    ):
        raise WebhookProcessingError(
            "A different Razorpay refund was already associated with this request."
        )
    if refund.status == "PROCESSED":
        return
    if refund_id:
        refund.gateway_refund_id = refund_id
    if event_type == "refund.processed":
        refund.status = "PROCESSED"
        refund.processed_at = timezone.now()
    else:
        refund.status = "FAILED"
        refund.error_message = str(
            entity.get(
                "error_description",
                "Razorpay reported that the refund failed.",
            )
        )[:500]
    refund.save()
    _sync_refund_status(refund)
