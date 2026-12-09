import base64
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from django.conf import settings


RAZORPAY_API_URL = "https://api.razorpay.com/v1"


class PaymentGatewayError(Exception):
    def __init__(self, message, uncertain=False):
        super().__init__(message)
        self.uncertain = uncertain


def _request(endpoint, method="GET", payload=None):
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise PaymentGatewayError("Razorpay credentials are not configured.")
    if (
        settings.RAZORPAY_KEY_ID.startswith("rzp_live_")
        and not settings.RAZORPAY_LIVE_PAYMENTS_ENABLED
    ):
        raise PaymentGatewayError(
            "Live Razorpay payments are disabled until explicitly enabled."
        )

    credentials = f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}"
    authorization = base64.b64encode(credentials.encode("utf-8")).decode("ascii")
    data = None
    headers = {
        "Authorization": f"Basic {authorization}",
        "Accept": "application/json",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(
        f"{RAZORPAY_API_URL}/{endpoint}",
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise PaymentGatewayError(
            f"Razorpay returned HTTP {error.code}.",
            uncertain=error.code >= 500,
        ) from error
    except (URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PaymentGatewayError(
            "Razorpay could not be reached or returned invalid data.",
            uncertain=True,
        ) from error

    if not isinstance(result, dict):
        raise PaymentGatewayError("Razorpay returned an invalid response.")
    return result


def create_order(payment, booking=None):
    amount_in_paise = int(payment.amount * 100)
    if amount_in_paise <= 0 or payment.amount * 100 != amount_in_paise:
        raise PaymentGatewayError("The booking token amount is invalid.")

    notes = {"payment_id": str(payment.pk)}
    if payment.booking_id:
        notes["booking_id"] = str(payment.booking_id)
    if payment.subscription_id:
        notes["subscription_id"] = str(payment.subscription_id)
    if payment.extension_id:
        notes["extension_id"] = str(payment.extension_id)
    if payment.rent_invoice_id:
        notes["rent_invoice_id"] = str(payment.rent_invoice_id)
    order = _request(
        "orders",
        method="POST",
        payload={
            "amount": amount_in_paise,
            "currency": "INR",
            "receipt": f"payment-{payment.pk}",
            "notes": notes,
        },
    )
    if not order.get("id") or order.get("amount") != amount_in_paise:
        raise PaymentGatewayError("Razorpay did not create a valid order.")
    return order


def fetch_payment(payment_id):
    return _request(f"payments/{quote(payment_id, safe='')}")


def fetch_order_payments(order_id):
    result = _request(f"orders/{quote(order_id, safe='')}/payments")
    items = result.get("items")
    if not isinstance(items, list):
        raise PaymentGatewayError(
            "Razorpay returned an invalid order payment list."
        )
    return items


def fetch_payment_refunds(payment_id):
    result = _request(
        f"payments/{quote(payment_id, safe='')}/refunds"
    )
    items = result.get("items")
    if not isinstance(items, list):
        raise PaymentGatewayError(
            "Razorpay returned an invalid payment refund list."
        )
    return items


def create_refund(payment, refund):
    amount_in_paise = int(refund.amount * 100)
    if amount_in_paise <= 0 or refund.amount * 100 != amount_in_paise:
        raise PaymentGatewayError("The refund amount is invalid.")
    if not payment.gateway_payment_id:
        raise PaymentGatewayError("The original Razorpay payment is missing.")

    result = _request(
        f"payments/{quote(payment.gateway_payment_id, safe='')}/refund",
        method="POST",
        payload={
            "amount": amount_in_paise,
            "notes": {
                "refund_request_id": refund.idempotency_key,
                "reason": refund.reason[:256],
            },
        },
    )
    if (
        not result.get("id")
        or result.get("payment_id") != payment.gateway_payment_id
        or result.get("amount") != amount_in_paise
    ):
        raise PaymentGatewayError(
            "Razorpay returned an invalid refund response.",
            uncertain=True,
        )
    return result
