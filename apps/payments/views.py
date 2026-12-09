import hashlib
import hmac
import json
import logging
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.decorators import user_passes_test
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.bookings.models import Booking, BookingExtension
from apps.rent.models import RentInvoice
from apps.subscriptions.models import OwnerSubscription

from .gateway import PaymentGatewayError, create_order, fetch_payment
from .forms import AdminRefundForm
from .models import Payment, Refund, WebhookEvent
from .services import (
    WebhookProcessingError,
    apply_captured_payment,
    apply_payment_failure,
    create_refund_request,
    process_webhook_payload,
    submit_refund,
    verify_webhook_signature,
)


logger = logging.getLogger(__name__)


def _payment_destination(payment):
    if payment.rent_invoice_id:
        return "rent:customer", {}
    if payment.booking_id:
        return "bookings:detail", {"pk": payment.booking_id}
    return "subscriptions:my_subscription", {}


def _render_checkout(request, payment):
    gateway_enabled = bool(
        settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET
    )
    checkout_configuration = None
    if gateway_enabled:
        try:
            if not payment.gateway_order_id:
                order = create_order(payment)
                payment.gateway_name = "Razorpay"
                payment.gateway_order_id = order["id"]
                payment.save(
                    update_fields=[
                        "gateway_name",
                        "gateway_order_id",
                        "updated_at",
                    ]
                )
            checkout_configuration = {
                "key": settings.RAZORPAY_KEY_ID,
                "amount": int(payment.amount * 100),
                "currency": "INR",
                "order_id": payment.gateway_order_id,
                "name": "PG Room Rental Finder",
                "description": f"Payment for record #{payment.pk}",
            }
        except PaymentGatewayError:
            logger.exception("Could not initialize Razorpay payment order.")
            messages.error(
                request,
                "The payment gateway is temporarily unavailable. "
                "No payment has been processed; please try again.",
            )
            destination, kwargs = _payment_destination(payment)
            return redirect(destination, **kwargs)

    return render(
        request,
        "payments/payment_checkout.html",
        {
            "booking": payment.booking,
            "payment": payment,
            "gateway_enabled": gateway_enabled,
            "checkout_configuration": checkout_configuration,
            "verification_url": reverse(
                "payments:verify",
                kwargs={"payment_id": payment.pk},
            ),
            "failure_url": reverse(
                "payments:failure",
                kwargs={"payment_id": payment.pk},
            ),
        },
    )


@login_required
def payment_detail(request, booking_id):
    booking = get_object_or_404(
        Booking,
        pk=booking_id,
        tenant=request.user,
    )
    payments = Payment.objects.filter(
        booking=booking,
        user=request.user,
    ).prefetch_related("refunds")
    refunds = booking.refunds.select_related("original_payment")
    return render(
        request,
        "payments/payment_detail.html",
        {
            "booking": booking,
            "payments": payments,
            "refunds": refunds,
        },
    )


@login_required
def payment_history(request):
    payments = Payment.objects.filter(
        user=request.user
    ).select_related(
        "booking",
        "booking__property",
        "extension__booking__property",
        "subscription__plan",
        "rent_invoice",
    ).prefetch_related("refunds")
    return render(
        request,
        "payments/payment_history.html",
        {"payments": payments},
    )


@user_passes_test(lambda user: user.is_staff)
def request_booking_refund(request, booking_id):
    booking = get_object_or_404(
        Booking.objects.select_related("tenant"),
        pk=booking_id,
    )
    if request.method == "POST":
        form = AdminRefundForm(request.POST)
        if form.is_valid():
            try:
                refund, created = create_refund_request(
                    booking,
                    form.cleaned_data["amount"],
                    form.cleaned_data["reason"],
                    f"admin-{booking.pk}-{form.cleaned_data['request_token']}",
                )
            except ValueError as error:
                form.add_error("amount", str(error))
            else:
                if created or refund.status == "FAILED":
                    refund = submit_refund(refund.pk)
                messages.info(
                    request,
                    f"Refund request is {refund.get_status_display().lower()}.",
                )
                return redirect("bookings:detail", pk=booking.pk)
    else:
        form = AdminRefundForm(initial={"request_token": uuid.uuid4()})
    return render(
        request,
        "payments/refund_request.html",
        {"booking": booking, "form": form},
    )


@user_passes_test(lambda user: user.is_staff)
def request_payment_refund(request, payment_id):
    payment = get_object_or_404(
        Payment.objects.select_related("booking", "rent_invoice"),
        pk=payment_id,
        status__in=["SUCCESS", "REFUNDED"],
    )
    if not payment.booking_id or not payment.gateway_payment_id:
        messages.error(
            request,
            "A verified captured booking payment is required for a refund.",
        )
        return redirect("rent:admin")

    if request.method == "POST":
        form = AdminRefundForm(request.POST)
        if form.is_valid():
            try:
                refund, created = create_refund_request(
                    payment.booking,
                    form.cleaned_data["amount"],
                    form.cleaned_data["reason"],
                    f"admin-payment-{payment.pk}-{form.cleaned_data['request_token']}",
                    original_payment=payment,
                )
            except ValueError as error:
                form.add_error("amount", str(error))
            else:
                if created or refund.status == "FAILED":
                    refund = submit_refund(refund.pk)
                messages.info(
                    request,
                    f"Refund request is {refund.get_status_display().lower()}.",
                )
                if payment.rent_invoice_id:
                    return redirect("rent:admin")
                return redirect("bookings:detail", pk=payment.booking_id)
    else:
        form = AdminRefundForm(
            initial={
                "amount": payment.amount,
                "request_token": uuid.uuid4(),
            }
        )
    return render(
        request,
        "payments/refund_request.html",
        {
            "booking": payment.booking,
            "payment": payment,
            "form": form,
        },
    )


@user_passes_test(lambda user: user.is_staff)
@require_POST
def retry_refund(request, refund_id):
    refund = get_object_or_404(Refund, pk=refund_id)
    if refund.status != "FAILED":
        messages.error(
            request,
            "Only a confirmed failed refund can be safely retried.",
        )
    else:
        refund = submit_refund(refund.pk)
        messages.info(request, f"Refund status: {refund.get_status_display()}.")
    return redirect("bookings:detail", pk=refund.booking_id)


@login_required
@require_POST
def initiate_payment(request, booking_id):
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update(),
            pk=booking_id,
            tenant=request.user,
        )
        if booking.status not in {"PENDING", "TOKEN_PENDING"}:
            messages.error(request, "This booking is not awaiting token payment.")
            return redirect("bookings:my_bookings")
        if booking.payment_status == "TOKEN_PAID":
            messages.info(request, "Booking token is already paid.")
            return redirect("bookings:my_bookings")
        if booking.token_amount <= 0:
            messages.error(
                request,
                "A positive booking token must be configured before payment.",
            )
            return redirect("bookings:detail", pk=booking.pk)

        payment, _ = Payment.objects.get_or_create(
            booking=booking,
            payment_type="BOOKING_TOKEN",
            status="PENDING",
            defaults={
                "user": request.user,
                "amount": booking.token_amount,
            },
        )
        return _render_checkout(request, payment)


@login_required
@require_POST
def initiate_extension_payment(request, extension_id):
    with transaction.atomic():
        extension = get_object_or_404(
            BookingExtension.objects.select_for_update().select_related(
                "booking"
            ),
            pk=extension_id,
            booking__tenant=request.user,
            status="PENDING",
        )
        if extension.amount <= 0:
            messages.error(request, "The extension amount must be positive.")
            return redirect("bookings:detail", pk=extension.booking_id)
        payment, _ = Payment.objects.get_or_create(
            extension=extension,
            status="PENDING",
            defaults={
                "booking": extension.booking,
                "user": request.user,
                "payment_type": "BOOKING_EXTENSION",
                "amount": extension.amount,
            },
        )
        return _render_checkout(request, payment)


@login_required
@require_POST
def initiate_rent_payment(request, invoice_id):
    if request.user.role != "TENANT":
        messages.error(request, "Only Customers can pay monthly rent.")
        return redirect("accounts:dashboard")
    get_object_or_404(
        RentInvoice,
        pk=invoice_id,
        booking__tenant=request.user,
        status="UNPAID",
    )
    messages.info(
        request,
        "Monthly rent must be paid offline to the Owner at the property.",
    )
    return redirect("rent:customer")


@login_required
@require_POST
def initiate_subscription_payment(request, subscription_id):
    with transaction.atomic():
        subscription = get_object_or_404(
            OwnerSubscription.objects.select_for_update().select_related("plan"),
            pk=subscription_id,
            owner=request.user,
            status="PENDING",
        )
        if subscription.plan.price <= 0:
            messages.error(
                request,
                "This plan does not require an online payment.",
            )
            return redirect("subscriptions:my_subscription")
        payment, _ = Payment.objects.get_or_create(
            subscription=subscription,
            status="PENDING",
            defaults={
                "user": request.user,
                "payment_type": "PREMIUM_SUBSCRIPTION",
                "amount": subscription.plan.price,
            },
        )
        return _render_checkout(request, payment)


@login_required
@require_POST
def record_payment_failure(request, payment_id):
    order_id = request.POST.get("razorpay_order_id", "")
    payment_id_from_gateway = request.POST.get("razorpay_payment_id", "")
    payment = get_object_or_404(
        Payment,
        pk=payment_id,
        gateway_order_id=order_id,
        user=request.user,
    )
    if not payment_id_from_gateway:
        return HttpResponseBadRequest("Payment ID is required.")
    try:
        gateway_payment = fetch_payment(payment_id_from_gateway)
        apply_payment_failure(payment.pk, gateway_payment)
    except PaymentGatewayError:
        logger.exception("Could not verify failed Razorpay payment %s.", payment.pk)
        messages.error(
            request,
            "We could not verify the payment failure with Razorpay. "
            "Its status remains pending.",
        )
    except WebhookProcessingError as error:
        messages.error(request, str(error))
    destination, kwargs = _payment_destination(payment)
    return redirect(destination, **kwargs)


@login_required
@require_POST
def verify_payment(request, payment_id):
    order_id = request.POST.get("razorpay_order_id", "")
    gateway_payment_id = request.POST.get("razorpay_payment_id", "")
    signature = request.POST.get("razorpay_signature", "")
    payment = get_object_or_404(
        Payment,
        pk=payment_id,
        gateway_order_id=order_id,
        user=request.user,
    )
    expected_signature = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
        f"{order_id}|{gateway_payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not gateway_payment_id or not hmac.compare_digest(
        expected_signature,
        signature,
    ):
        messages.error(
            request,
            "Payment verification failed. The payment was not applied.",
        )
        destination, kwargs = _payment_destination(payment)
        return redirect(destination, **kwargs)
    try:
        gateway_payment = fetch_payment(gateway_payment_id)
        apply_captured_payment(payment.pk, gateway_payment, signature)
    except PaymentGatewayError:
        logger.exception("Could not verify Razorpay payment %s.", payment.pk)
        messages.error(
            request,
            "We could not verify this payment with Razorpay. "
            "It remains unconfirmed; please contact support.",
        )
    except WebhookProcessingError as error:
        messages.error(request, str(error))
    destination, kwargs = _payment_destination(payment)
    return redirect(destination, **kwargs)


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not verify_webhook_signature(request.body, signature):
        return HttpResponseForbidden("Invalid webhook signature.")
    event_id = request.headers.get("X-Razorpay-Event-Id", "").strip()
    if not event_id:
        return HttpResponseBadRequest("Missing Razorpay event ID.")
    try:
        payload = json.loads(request.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponseBadRequest("Invalid JSON payload.")
    if not isinstance(payload, dict) or not payload.get("event"):
        return HttpResponseBadRequest("Missing event type.")

    event_type = payload["event"]
    stored_payload = _sanitize_webhook_payload(payload, event_type)
    event, _ = WebhookEvent.objects.get_or_create(
        event_id=event_id,
        defaults={
            "event_type": event_type,
            "payload": stored_payload,
        },
    )
    if event.event_type != event_type:
        return HttpResponseBadRequest("Event ID is already associated with another type.")

    with transaction.atomic():
        event = WebhookEvent.objects.select_for_update().get(pk=event.pk)
        if event.status == "PROCESSED":
            return HttpResponse(status=200)
        event.status = "PROCESSING"
        event.payload = stored_payload
        event.attempts += 1
        event.error_message = ""
        event.save(
            update_fields=[
                "status",
                "payload",
                "attempts",
                "error_message",
            ]
        )
        try:
            process_webhook_payload(event_type, payload)
        except WebhookProcessingError as error:
            event.status = "FAILED"
            event.error_message = str(error)[:500]
            event.save(update_fields=["status", "error_message"])
            return HttpResponse(status=500)
        event.status = "PROCESSED"
        event.processed_at = timezone.now()
        event.save(
            update_fields=["status", "processed_at", "error_message"]
        )
    return HttpResponse(status=200)


def _sanitize_webhook_payload(payload, event_type):
    if event_type in {"payment.captured", "payment.failed"}:
        entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
        safe_entity = {
            key: entity[key]
            for key in ("id", "order_id", "amount", "currency", "status")
            if key in entity
        }
        return {
            "event": event_type,
            "payload": {"payment": {"entity": safe_entity}},
        }
    if event_type in {"refund.processed", "refund.failed"}:
        entity = payload.get("payload", {}).get("refund", {}).get("entity", {})
        notes = entity.get("notes") or {}
        safe_entity = {
            key: entity[key]
            for key in ("id", "payment_id", "amount", "status")
            if key in entity
        }
        if "refund_request_id" in notes:
            safe_entity["notes"] = {
                "refund_request_id": notes["refund_request_id"]
            }
        if "error_description" in entity:
            safe_entity["error_description"] = str(
                entity["error_description"]
            )[:500]
        return {
            "event": event_type,
            "payload": {"refund": {"entity": safe_entity}},
        }
    return {"event": event_type}
