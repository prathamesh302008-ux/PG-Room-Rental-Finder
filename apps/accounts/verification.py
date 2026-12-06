import base64
import hashlib
import hmac
import json
import secrets
import smtplib
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import VerificationState


class VerificationError(Exception):
    pass


class VerificationServiceUnavailable(VerificationError):
    pass


def send_email_verification(user, request):
    if user.is_email_verified:
        raise VerificationError("Your email address is already verified.")
    now = timezone.now()
    with transaction.atomic():
        state, _ = VerificationState.objects.get_or_create(user=user)
        state = VerificationState.objects.select_for_update().get(pk=state.pk)
        _check_send_limit(
            state,
            now,
            "email_last_sent_at",
            "email_window_started_at",
            "email_sends_in_window",
        )
        token = signing.dumps(
            {"user_id": user.pk, "email": user.email},
            salt="accounts.email-verification",
        )
        verify_url = request.build_absolute_uri(
            f"{reverse('accounts:verify_email')}?{urlencode({'token': token})}"
        )
        state.email_last_sent_at = now
        state.email_sends_in_window += 1
        state.save(
            update_fields=[
                "email_last_sent_at",
                "email_window_started_at",
                "email_sends_in_window",
            ]
        )

    try:
        sent = send_mail(
            "Verify your PG Room Rental Finder email",
            (
                "Use the following link within 24 hours to verify your email "
                f"address:\n\n{verify_url}"
            ),
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )
    except (OSError, smtplib.SMTPException) as error:
        raise VerificationServiceUnavailable(
            "The verification email could not be sent. Check the email service configuration."
        ) from error
    if sent != 1:
        raise VerificationServiceUnavailable(
            "The email service did not accept the verification message."
        )


def confirm_email_verification(token):
    try:
        data = signing.loads(
            token,
            salt="accounts.email-verification",
            max_age=24 * 60 * 60,
        )
    except signing.SignatureExpired as error:
        raise VerificationError("This email verification link has expired.") from error
    except signing.BadSignature as error:
        raise VerificationError("This email verification link is invalid.") from error

    User = get_user_model()
    try:
        user = User.objects.get(pk=data["user_id"], email=data["email"])
    except (User.DoesNotExist, KeyError) as error:
        raise VerificationError(
            "This email verification link no longer matches your account."
        ) from error
    if not user.is_email_verified:
        user.is_email_verified = True
        user.save(update_fields=["is_email_verified", "updated_at"])
    return user


def send_phone_verification_code(user):
    if user.is_phone_verified:
        raise VerificationError("Your mobile number is already verified.")
    phone = normalize_indian_phone(user.phone)
    if not all(
        (
            settings.TWILIO_ACCOUNT_SID,
            settings.TWILIO_AUTH_TOKEN,
            settings.TWILIO_FROM_NUMBER,
        )
    ):
        raise VerificationServiceUnavailable(
            "Phone verification is unavailable: configure Twilio account SID, "
            "auth token, and sender number."
        )

    now = timezone.now()
    code = f"{secrets.randbelow(1_000_000):06d}"
    digest = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"{user.pk}:{phone}:{code}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    with transaction.atomic():
        state, _ = VerificationState.objects.get_or_create(user=user)
        state = VerificationState.objects.select_for_update().get(pk=state.pk)
        _check_send_limit(
            state,
            now,
            "phone_last_sent_at",
            "phone_window_started_at",
            "phone_sends_in_window",
        )
        state.phone = phone
        state.phone_code_digest = digest
        state.phone_code_created_at = now
        state.phone_code_expires_at = now + timedelta(minutes=10)
        state.phone_last_sent_at = now
        state.phone_attempts = 0
        state.phone_sends_in_window += 1
        state.save(
            update_fields=[
                "phone",
                "phone_code_digest",
                "phone_code_created_at",
                "phone_code_expires_at",
                "phone_last_sent_at",
                "phone_window_started_at",
                "phone_attempts",
                "phone_sends_in_window",
            ]
        )

    try:
        _send_twilio_sms(
            phone,
            f"Your PG Room Rental Finder verification code is {code}. "
            "It expires in 10 minutes.",
        )
    except VerificationError:
        VerificationState.objects.filter(user=user).update(
            phone_code_digest="",
            phone_code_expires_at=None,
        )
        raise


def confirm_phone_verification(user, code):
    if not code.isdigit() or len(code) != 6:
        raise VerificationError("Enter the six-digit verification code.")
    now = timezone.now()
    failure = None
    with transaction.atomic():
        try:
            state = VerificationState.objects.select_for_update().get(user=user)
        except VerificationState.DoesNotExist as error:
            raise VerificationError("Request a new verification code first.") from error
        if (
            not state.phone_code_digest
            or state.phone_code_expires_at is None
            or state.phone_code_expires_at <= now
        ):
            raise VerificationError(
                "The verification code expired. Request a new code."
            )
        if state.phone_attempts >= 5:
            raise VerificationError(
                "Too many incorrect attempts. Request a new code."
            )
        expected = hmac.new(
            settings.SECRET_KEY.encode("utf-8"),
            f"{user.pk}:{state.phone}:{code}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        state.phone_attempts += 1
        if not hmac.compare_digest(expected, state.phone_code_digest):
            state.save(update_fields=["phone_attempts"])
            failure = "The verification code is incorrect."
        elif normalize_indian_phone(user.phone) != state.phone:
            state.phone_code_digest = ""
            state.save(update_fields=["phone_code_digest"])
            failure = "Your mobile number changed. Request a new verification code."
        else:
            user.is_phone_verified = True
            user.save(update_fields=["is_phone_verified", "updated_at"])
            state.phone_code_digest = ""
            state.phone_code_expires_at = None
            state.save(
                update_fields=["phone_code_digest", "phone_code_expires_at"]
            )
    if failure:
        raise VerificationError(failure)
    return user


def normalize_indian_phone(value):
    digits = "".join(character for character in (value or "") if character.isdigit())
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+{digits}"
    raise VerificationError(
        "Enter a valid Indian mobile number before requesting verification."
    )


def _check_send_limit(state, now, last_sent_field, window_field, count_field):
    last_sent = getattr(state, last_sent_field)
    window_start = getattr(state, window_field)
    send_count = getattr(state, count_field)
    if last_sent and now - last_sent < timedelta(seconds=60):
        raise VerificationError(
            "Wait at least 60 seconds before requesting another verification message."
        )
    if window_start is None or now - window_start >= timedelta(days=1):
        setattr(state, window_field, now)
        setattr(state, count_field, 0)
        send_count = 0
    if send_count >= 5:
        raise VerificationError(
            "The daily verification message limit was reached. Try again later."
        )


def _send_twilio_sms(phone, body):
    account_sid = quote(settings.TWILIO_ACCOUNT_SID, safe="")
    url = (
        "https://api.twilio.com/2010-04-01/Accounts/"
        f"{account_sid}/Messages.json"
    )
    credentials = (
        f"{settings.TWILIO_ACCOUNT_SID}:{settings.TWILIO_AUTH_TOKEN}"
    )
    authorization = base64.b64encode(
        credentials.encode("utf-8")
    ).decode("ascii")
    request = Request(
        url,
        data=urlencode(
            {
                "To": phone,
                "From": settings.TWILIO_FROM_NUMBER,
                "Body": body,
            }
        ).encode("utf-8"),
        headers={
            "Authorization": f"Basic {authorization}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise VerificationServiceUnavailable(
            f"The SMS provider rejected the request (HTTP {error.code})."
        ) from error
    except (URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise VerificationServiceUnavailable(
            "The SMS provider could not be reached or returned invalid data."
        ) from error
    if (
        not isinstance(result, dict)
        or not result.get("sid")
        or result.get("status") in {"failed", "undelivered"}
    ):
        raise VerificationServiceUnavailable(
            "The SMS provider did not accept the verification message."
        )
