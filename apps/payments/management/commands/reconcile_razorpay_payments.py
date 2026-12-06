from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.payments.gateway import (
    PaymentGatewayError,
    fetch_order_payments,
    fetch_payment_refunds,
)
from apps.payments.models import Payment, Refund
from apps.payments.services import (
    WebhookProcessingError,
    apply_captured_payment,
    apply_payment_failure,
    reconcile_refund,
)


class Command(BaseCommand):
    help = "Reconcile stale pending payments against Razorpay order records."

    def add_arguments(self, parser):
        parser.add_argument("--older-than-minutes", type=int, default=10)
        parser.add_argument("--batch-size", type=int, default=100)

    def handle(self, *args, **options):
        if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
            raise CommandError("Configure Razorpay key ID and secret first.")
        if options["older_than_minutes"] < 0:
            raise CommandError("--older-than-minutes cannot be negative.")
        if options["batch_size"] < 1:
            raise CommandError("--batch-size must be positive.")

        cutoff = timezone.now() - timedelta(
            minutes=options["older_than_minutes"]
        )
        payments = Payment.objects.filter(
            status="PENDING",
            gateway_order_id__gt="",
            created_at__lte=cutoff,
        ).order_by("created_at")[:options["batch_size"]]

        checked = captured_count = failed_count = unchanged = errors = 0
        for payment in payments:
            checked += 1
            try:
                gateway_payments = fetch_order_payments(
                    payment.gateway_order_id
                )
                captured = [
                    item
                    for item in gateway_payments
                    if item.get("status") == "captured"
                ]
                failed = [
                    item
                    for item in gateway_payments
                    if item.get("status") == "failed"
                ]
                if len(captured) > 1:
                    raise WebhookProcessingError(
                        "Multiple captured payments exist for one order."
                    )
                if captured:
                    apply_captured_payment(payment.pk, captured[0])
                    captured_count += 1
                elif failed:
                    latest_failure = max(
                        failed,
                        key=lambda item: item.get("created_at", 0),
                    )
                    apply_payment_failure(payment.pk, latest_failure)
                    failed_count += 1
                else:
                    unchanged += 1
            except (PaymentGatewayError, WebhookProcessingError) as error:
                errors += 1
                self.stderr.write(
                    f"Payment {payment.pk} needs reconciliation: {error}"
                )

        refunds_checked = refunds_resolved = 0
        refunds = Refund.objects.filter(
            status__in=["PROCESSING", "RECONCILIATION"]
        ).select_related("original_payment")
        refund_lists = {}
        for refund in refunds:
            refunds_checked += 1
            try:
                payment_id = refund.original_payment.gateway_payment_id
                if not payment_id:
                    raise WebhookProcessingError(
                        "The original gateway payment ID is missing."
                    )
                if payment_id not in refund_lists:
                    refund_lists[payment_id] = fetch_payment_refunds(payment_id)
                candidates = [
                    item
                    for item in refund_lists[payment_id]
                    if (
                        (
                            refund.gateway_refund_id
                            and item.get("id") == refund.gateway_refund_id
                        )
                        or (item.get("notes") or {}).get(
                            "refund_request_id"
                        ) == refund.idempotency_key
                    )
                ]
                if len(candidates) != 1:
                    raise WebhookProcessingError(
                        "Could not uniquely match the remote refund."
                    )
                reconcile_refund(refund.pk, candidates[0])
                refunds_resolved += 1
            except (PaymentGatewayError, WebhookProcessingError) as error:
                errors += 1
                self.stderr.write(
                    f"Refund {refund.pk} needs reconciliation: {error}"
                )

        self.stdout.write(
            f"Checked {checked} pending payment(s): "
            f"{captured_count} captured, {failed_count} failed, "
            f"{unchanged} unchanged; reconciled {refunds_resolved} of "
            f"{refunds_checked} refund(s); {errors} require review."
        )
        if errors:
            raise CommandError(
                f"{errors} payment(s) could not be reconciled automatically."
            )
