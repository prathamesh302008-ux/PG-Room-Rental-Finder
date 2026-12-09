import hashlib
import hmac
import re
import secrets
import smtplib
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from .models import LoginOTPState, VerificationState


OTP_LIFETIME = timedelta(minutes=5)
OTP_RESEND_COOLDOWN = timedelta(seconds=60)
OTP_SEND_WINDOW = timedelta(hours=1)
OTP_SEND_LIMIT = 6
OTP_ATTEMPT_LIMIT = 5
_OTP_PATTERN = re.compile(r"^[0-9]{6}$")
_INVALID_CODE_MESSAGE = "The verification code is invalid or expired."
_INVALID_LOGIN_CODE_MESSAGE = "The login code is invalid or expired."
_INVALID_PASSWORD_RESET_MESSAGE = "The password reset code is invalid or expired."


class VerificationError(Exception):
    pass


class VerificationServiceUnavailable(VerificationError):
    pass


def send_email_verification(user, request=None):
    _send_verification_email(user, user.email, pending_email="")


def send_email_change_verification(user, new_email, request=None):
    new_email = new_email.strip().lower()
    if len(new_email) > 254:
        raise VerificationError("Enter a valid email address.")
    try:
        validate_email(new_email)
    except DjangoValidationError as error:
        raise VerificationError("Enter a valid email address.") from error
    _send_verification_email(user, new_email, pending_email=new_email)


def _send_verification_email(user, destination_email, pending_email):
    now = timezone.now()
    User = get_user_model()
    with transaction.atomic():
        state, _ = VerificationState.objects.get_or_create(user=user)
        state = VerificationState.objects.select_for_update().get(pk=state.pk)
        user = User.objects.select_for_update().get(pk=user.pk)
        if pending_email:
            if pending_email.lower() == user.email.lower():
                raise VerificationError(
                    "The new email address is already your current email address."
                )
            if User.objects.filter(email__iexact=pending_email).exclude(
                pk=user.pk
            ).exists():
                raise VerificationError(
                    "That email address is already registered to another account."
                )
        elif user.is_email_verified:
            raise VerificationError("Your email address is already verified.")

        _check_send_limit(state, now)
        code = f"{secrets.randbelow(1_000_000):06d}"
        digest = _otp_digest(user.pk, destination_email, code)
        state.email_otp_digest = digest
        state.email_verification_address = destination_email
        state.email_verification_expires_at = now + OTP_LIFETIME
        state.email_otp_attempts = 0
        state.pending_email_change = pending_email
        state.email_last_sent_at = now
        state.email_sends_in_window += 1
        state.save(
            update_fields=[
                "email_last_sent_at",
                "email_window_started_at",
                "email_sends_in_window",
                "email_otp_digest",
                "email_verification_address",
                "email_verification_expires_at",
                "email_otp_attempts",
                "pending_email_change",
            ]
        )

    try:
        sent = send_mail(
            "Your PG Room Rental Finder verification code",
            (
                f"Your email verification code is {code}.\n\n"
                "It expires in 5 minutes and can only be used once. "
                "If you did not request this code, you can ignore this email."
            ),
            settings.DEFAULT_FROM_EMAIL,
            [destination_email],
            fail_silently=False,
        )
    except (OSError, smtplib.SMTPException) as error:
        _invalidate_undelivered_code(user.pk, digest)
        raise VerificationServiceUnavailable(
            "The verification email could not be sent. Check the email service configuration."
        ) from error

    if sent != 1:
        _invalidate_undelivered_code(user.pk, digest)
        raise VerificationServiceUnavailable(
            "The email service did not accept the verification message."
        )


def confirm_email_verification(user, code):
    failure = None
    verified_user = None
    now = timezone.now()

    with transaction.atomic():
        state = (
            VerificationState.objects.select_for_update()
            .filter(user=user)
            .first()
        )
        if state is None:
            failure = _INVALID_CODE_MESSAGE
        else:
            locked_user = get_user_model().objects.select_for_update().get(
                pk=user.pk
            )
            if state.email_otp_attempts >= OTP_ATTEMPT_LIMIT:
                failure = "Too many incorrect attempts. Request a new code."
            elif (
                not state.email_otp_digest
                or not state.email_verification_expires_at
                or state.email_verification_expires_at <= now
            ):
                if state.email_otp_digest:
                    state.email_otp_digest = ""
                    state.email_verification_expires_at = None
                    state.save(
                        update_fields=[
                            "email_otp_digest",
                            "email_verification_expires_at",
                        ]
                    )
                failure = _INVALID_CODE_MESSAGE
            elif not isinstance(code, str) or not _OTP_PATTERN.fullmatch(code):
                state.email_otp_attempts += 1
                if state.email_otp_attempts >= OTP_ATTEMPT_LIMIT:
                    state.email_otp_digest = ""
                    state.email_verification_expires_at = None
                state.save(
                    update_fields=[
                        "email_otp_attempts",
                        "email_otp_digest",
                        "email_verification_expires_at",
                    ]
                )
                failure = _INVALID_CODE_MESSAGE
            elif not hmac.compare_digest(
                state.email_otp_digest,
                _otp_digest(
                    locked_user.pk,
                    state.email_verification_address,
                    code,
                ),
            ):
                state.email_otp_attempts += 1
                if state.email_otp_attempts >= OTP_ATTEMPT_LIMIT:
                    state.email_otp_digest = ""
                    state.email_verification_expires_at = None
                state.save(
                    update_fields=[
                        "email_otp_attempts",
                        "email_otp_digest",
                        "email_verification_expires_at",
                    ]
                )
                failure = _INVALID_CODE_MESSAGE
            else:
                destination = state.email_verification_address.lower()
                if (
                    state.pending_email_change
                    and (
                        destination != state.pending_email_change.lower()
                        or destination == locked_user.email.lower()
                    )
                ):
                    failure = _INVALID_CODE_MESSAGE
                elif not state.pending_email_change and (
                    locked_user.is_email_verified
                    or destination != locked_user.email.lower()
                ):
                    failure = _INVALID_CODE_MESSAGE
                elif state.pending_email_change and get_user_model().objects.filter(
                    email__iexact=destination
                ).exclude(pk=locked_user.pk).exists():
                    failure = _INVALID_CODE_MESSAGE
                else:
                    if state.pending_email_change:
                        locked_user.email = destination
                    locked_user.is_email_verified = True
                    locked_user.save(
                        update_fields=["email", "is_email_verified", "updated_at"]
                    )
                    state.email_otp_digest = ""
                    state.email_verification_address = ""
                    state.email_verification_expires_at = None
                    state.email_otp_attempts = 0
                    state.pending_email_change = ""
                    state.save(
                        update_fields=[
                            "email_otp_digest",
                            "email_verification_address",
                            "email_verification_expires_at",
                            "email_otp_attempts",
                            "pending_email_change",
                        ]
                    )
                    verified_user = locked_user

    if failure:
        raise VerificationError(failure)
    return verified_user


def _otp_digest(user_id, email, code):
    message = f"email-otp:{user_id}:{email.lower()}:{code}".encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def _invalidate_undelivered_code(user_id, digest):
    VerificationState.objects.filter(
        user_id=user_id,
        email_otp_digest=digest,
    ).update(
        email_otp_digest="",
        email_verification_expires_at=None,
    )


def _check_send_limit(state, now):
    if (
        state.email_last_sent_at
        and now - state.email_last_sent_at < OTP_RESEND_COOLDOWN
    ):
        raise VerificationError(
            "Wait at least 60 seconds before requesting another verification code."
        )
    window_start = state.email_window_started_at
    if window_start is None or now - window_start >= OTP_SEND_WINDOW:
        state.email_window_started_at = now
        state.email_sends_in_window = 0
    if state.email_sends_in_window >= OTP_SEND_LIMIT:
        raise VerificationError(
            "The hourly verification email limit was reached. Try again later."
        )


def send_login_otp(
    user,
    expected_challenge_id=None,
    enforce_cooldown=False,
):
    now = timezone.now()
    User = get_user_model()
    with transaction.atomic():
        state, _ = LoginOTPState.objects.get_or_create(user=user)
        state = LoginOTPState.objects.select_for_update().get(pk=state.pk)
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        if not locked_user.is_active or not locked_user.email:
            raise VerificationError("Unable to start sign-in. Please try again.")
        if expected_challenge_id and not hmac.compare_digest(
            state.challenge_digest,
            _login_challenge_digest(expected_challenge_id),
        ):
            raise VerificationError(_INVALID_LOGIN_CODE_MESSAGE)

        _check_login_send_limit(state, now, enforce_cooldown)
        code = f"{secrets.randbelow(1_000_000):06d}"
        challenge_id = secrets.token_urlsafe(32)
        challenge_digest = _login_challenge_digest(challenge_id)
        state.challenge_digest = challenge_digest
        state.otp_digest = _login_otp_digest(
            locked_user.pk,
            locked_user.email,
            challenge_id,
            code,
        )
        state.expires_at = now + OTP_LIFETIME
        state.attempts = 0
        state.last_sent_at = now
        state.sends_in_window += 1
        state.save(
            update_fields=[
                "challenge_digest",
                "otp_digest",
                "expires_at",
                "attempts",
                "last_sent_at",
                "window_started_at",
                "sends_in_window",
            ]
        )

    try:
        sent = send_mail(
            "Your PG Room Rental Finder login code",
            (
                f"Your login code is {code}.\n\n"
                "It expires in 5 minutes and can only be used once. "
                "If you did not request this code, you can ignore this email."
            ),
            settings.DEFAULT_FROM_EMAIL,
            [locked_user.email],
            fail_silently=False,
        )
    except (OSError, smtplib.SMTPException) as error:
        _invalidate_undelivered_login_code(user.pk, challenge_digest)
        raise VerificationServiceUnavailable(
            "The login email could not be sent. Check the email service configuration."
        ) from error

    if sent != 1:
        _invalidate_undelivered_login_code(user.pk, challenge_digest)
        raise VerificationServiceUnavailable(
            "The email service did not accept the login message."
        )
    return challenge_id


def resend_login_otp(challenge_id):
    if not isinstance(challenge_id, str) or not challenge_id:
        raise VerificationError(_INVALID_LOGIN_CODE_MESSAGE)
    challenge_digest = _login_challenge_digest(challenge_id)
    state = (
        LoginOTPState.objects.select_related("user")
        .filter(challenge_digest=challenge_digest)
        .first()
    )
    if state is None:
        raise VerificationError(_INVALID_LOGIN_CODE_MESSAGE)
    return send_login_otp(
        state.user,
        expected_challenge_id=challenge_id,
        enforce_cooldown=True,
    )


def get_login_otp_timing(challenge_id):
    if not isinstance(challenge_id, str) or not challenge_id:
        return None, None
    state = LoginOTPState.objects.filter(
        challenge_digest=_login_challenge_digest(challenge_id)
    ).first()
    if state is None:
        return None, None
    return state.expires_at, state.last_sent_at


def confirm_login_otp(challenge_id, code):
    failure = None
    verified_user = None
    now = timezone.now()
    if not isinstance(challenge_id, str) or not challenge_id:
        raise VerificationError(_INVALID_LOGIN_CODE_MESSAGE)

    with transaction.atomic():
        challenge_digest = _login_challenge_digest(challenge_id)
        state = (
            LoginOTPState.objects.select_for_update()
            .filter(challenge_digest=challenge_digest)
            .first()
        )
        if state is None:
            failure = _INVALID_LOGIN_CODE_MESSAGE
        else:
            locked_user = get_user_model().objects.select_for_update().get(
                pk=state.user_id
            )
            if state.attempts >= OTP_ATTEMPT_LIMIT:
                failure = "Too many incorrect login codes. Start sign-in again."
            elif (
                not state.otp_digest
                or not state.expires_at
                or state.expires_at <= now
            ):
                if state.otp_digest:
                    state.otp_digest = ""
                    state.expires_at = None
                    state.save(update_fields=["otp_digest", "expires_at"])
                failure = _INVALID_LOGIN_CODE_MESSAGE
            elif not isinstance(code, str) or not _OTP_PATTERN.fullmatch(code):
                failure = _record_login_attempt(state)
            elif not hmac.compare_digest(
                state.otp_digest,
                _login_otp_digest(
                    locked_user.pk,
                    locked_user.email,
                    challenge_id,
                    code,
                ),
            ):
                failure = _record_login_attempt(state)
            elif not locked_user.is_active:
                failure = _INVALID_LOGIN_CODE_MESSAGE
            else:
                state.challenge_digest = ""
                state.otp_digest = ""
                state.expires_at = None
                state.attempts = 0
                state.save(
                    update_fields=[
                        "challenge_digest",
                        "otp_digest",
                        "expires_at",
                        "attempts",
                    ]
                )
                verified_user = locked_user

    if failure:
        raise VerificationError(failure)
    return verified_user


def _record_login_attempt(state):
    state.attempts += 1
    update_fields = ["attempts"]
    if state.attempts >= OTP_ATTEMPT_LIMIT:
        state.challenge_digest = ""
        state.otp_digest = ""
        state.expires_at = None
        update_fields.extend(["challenge_digest", "otp_digest", "expires_at"])
    state.save(update_fields=update_fields)
    return _INVALID_LOGIN_CODE_MESSAGE


def _login_challenge_digest(challenge_id):
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"login-challenge:{challenge_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _login_otp_digest(user_id, email, challenge_id, code):
    message = (
        f"login-otp:{user_id}:{email.lower()}:{challenge_id}:{code}"
    ).encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def _invalidate_undelivered_login_code(user_id, challenge_digest):
    LoginOTPState.objects.filter(
        user_id=user_id,
        challenge_digest=challenge_digest,
    ).update(
        challenge_digest="",
        otp_digest="",
        expires_at=None,
    )


def _check_login_send_limit(state, now, enforce_cooldown):
    if (
        enforce_cooldown
        and state.last_sent_at
        and now - state.last_sent_at < OTP_RESEND_COOLDOWN
    ):
        raise VerificationError(
            "Wait at least 60 seconds before requesting another login code."
        )
    window_start = state.window_started_at
    if window_start is None or now - window_start >= OTP_SEND_WINDOW:
        state.window_started_at = now
        state.sends_in_window = 0
    if state.sends_in_window >= OTP_SEND_LIMIT:
        raise VerificationError(
            "The hourly login email limit was reached. Try again later."
        )


def send_password_reset_otp(user, challenge_id):
    if not isinstance(challenge_id, str) or not challenge_id:
        raise VerificationError(_INVALID_PASSWORD_RESET_MESSAGE)

    now = timezone.now()
    User = get_user_model()
    with transaction.atomic():
        state, _ = VerificationState.objects.get_or_create(user=user)
        state = VerificationState.objects.select_for_update().get(pk=state.pk)
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        if not locked_user.is_active or not locked_user.email:
            raise VerificationError(_INVALID_PASSWORD_RESET_MESSAGE)

        _check_password_reset_send_limit(state, now)
        code = f"{secrets.randbelow(1_000_000):06d}"
        challenge_digest = _password_reset_challenge_digest(challenge_id)
        state.password_reset_challenge_digest = challenge_digest
        state.password_reset_otp_digest = _password_reset_otp_digest(
            locked_user.pk,
            locked_user.email,
            challenge_id,
            code,
        )
        state.password_reset_expires_at = now + OTP_LIFETIME
        state.password_reset_attempts = 0
        state.password_reset_last_sent_at = now
        state.password_reset_sends_in_window += 1
        state.password_reset_session_digest = ""
        state.password_reset_session_expires_at = None
        state.save(
            update_fields=[
                "password_reset_challenge_digest",
                "password_reset_otp_digest",
                "password_reset_expires_at",
                "password_reset_attempts",
                "password_reset_last_sent_at",
                "password_reset_window_started_at",
                "password_reset_sends_in_window",
                "password_reset_session_digest",
                "password_reset_session_expires_at",
            ]
        )

    try:
        sent = send_mail(
            "Your PG Room Rental Finder password reset code",
            (
                f"Your password reset code is {code}.\n\n"
                "It expires in 5 minutes and can only be used once. "
                "If you did not request a password reset, you can ignore this email."
            ),
            settings.DEFAULT_FROM_EMAIL,
            [locked_user.email],
            fail_silently=False,
        )
    except (OSError, smtplib.SMTPException) as error:
        _invalidate_undelivered_password_reset_code(
            user.pk,
            challenge_digest,
        )
        raise VerificationServiceUnavailable(
            "The password reset email could not be sent."
        ) from error

    if sent != 1:
        _invalidate_undelivered_password_reset_code(
            user.pk,
            challenge_digest,
        )
        raise VerificationServiceUnavailable(
            "The email service did not accept the password reset message."
        )
    return challenge_id


def resend_password_reset_otp(user, challenge_id):
    if not isinstance(challenge_id, str) or not challenge_id:
        raise VerificationError(_INVALID_PASSWORD_RESET_MESSAGE)
    state = VerificationState.objects.filter(user=user).first()
    if state is None or state.password_reset_session_digest:
        raise VerificationError(_INVALID_PASSWORD_RESET_MESSAGE)
    return send_password_reset_otp(user, challenge_id)


def password_reset_otp_timing(challenge_id):
    if not isinstance(challenge_id, str) or not challenge_id:
        return None, None
    state = VerificationState.objects.filter(
        password_reset_challenge_digest=_password_reset_challenge_digest(
            challenge_id
        )
    ).first()
    if state is None:
        return None, None
    return (
        state.password_reset_expires_at,
        state.password_reset_last_sent_at,
    )


def confirm_password_reset_otp(challenge_id, code):
    failure = None
    reset_user = None
    reset_token = None
    now = timezone.now()
    if not isinstance(challenge_id, str) or not challenge_id:
        raise VerificationError(_INVALID_PASSWORD_RESET_MESSAGE)

    with transaction.atomic():
        challenge_digest = _password_reset_challenge_digest(challenge_id)
        state = (
            VerificationState.objects.select_for_update()
            .filter(password_reset_challenge_digest=challenge_digest)
            .first()
        )
        if state is None:
            failure = _INVALID_PASSWORD_RESET_MESSAGE
        else:
            locked_user = get_user_model().objects.select_for_update().get(
                pk=state.user_id
            )
            if state.password_reset_attempts >= OTP_ATTEMPT_LIMIT:
                failure = (
                    "Too many incorrect codes. Request a new reset code."
                )
            elif (
                not state.password_reset_otp_digest
                or not state.password_reset_expires_at
                or state.password_reset_expires_at <= now
            ):
                if state.password_reset_otp_digest:
                    state.password_reset_otp_digest = ""
                    state.password_reset_expires_at = None
                    state.save(
                        update_fields=[
                            "password_reset_otp_digest",
                            "password_reset_expires_at",
                        ]
                    )
                failure = _INVALID_PASSWORD_RESET_MESSAGE
            elif not isinstance(code, str) or not _OTP_PATTERN.fullmatch(code):
                failure = _record_password_reset_attempt(state)
            elif not hmac.compare_digest(
                state.password_reset_otp_digest,
                _password_reset_otp_digest(
                    locked_user.pk,
                    locked_user.email,
                    challenge_id,
                    code,
                ),
            ):
                failure = _record_password_reset_attempt(state)
            elif not locked_user.is_active:
                failure = _INVALID_PASSWORD_RESET_MESSAGE
            else:
                reset_token = secrets.token_urlsafe(32)
                state.password_reset_challenge_digest = ""
                state.password_reset_otp_digest = ""
                state.password_reset_expires_at = None
                state.password_reset_attempts = 0
                state.password_reset_session_digest = (
                    _password_reset_session_digest(
                        locked_user.pk,
                        reset_token,
                    )
                )
                state.password_reset_session_expires_at = now + OTP_LIFETIME
                state.save(
                    update_fields=[
                        "password_reset_challenge_digest",
                        "password_reset_otp_digest",
                        "password_reset_expires_at",
                        "password_reset_attempts",
                        "password_reset_session_digest",
                        "password_reset_session_expires_at",
                    ]
                )
                reset_user = locked_user

    if failure:
        raise VerificationError(failure)
    return reset_user, reset_token


def complete_password_reset(user_id, reset_token, new_password):
    from rest_framework.authtoken.models import Token

    failure = None
    reset_user = None
    now = timezone.now()
    with transaction.atomic():
        state = (
            VerificationState.objects.select_for_update()
            .filter(user_id=user_id)
            .first()
        )
        if state is None:
            failure = _INVALID_PASSWORD_RESET_MESSAGE
        else:
            user = get_user_model().objects.select_for_update().filter(
                pk=user_id,
                is_active=True,
            ).first()
            if (
                user is None
                or not isinstance(reset_token, str)
                or not reset_token
                or not state.password_reset_session_digest
                or not state.password_reset_session_expires_at
                or state.password_reset_session_expires_at <= now
                or not hmac.compare_digest(
                    state.password_reset_session_digest,
                    _password_reset_session_digest(user_id, reset_token),
                )
            ):
                failure = _INVALID_PASSWORD_RESET_MESSAGE
            else:
                try:
                    validate_password(new_password, user=user)
                except DjangoValidationError as error:
                    raise VerificationError(
                        " ".join(error.messages)
                    ) from error
                user.set_password(new_password)
                user.save(update_fields=["password", "updated_at"])
                _clear_password_reset_state(state)
                state.save(
                    update_fields=[
                        "password_reset_challenge_digest",
                        "password_reset_otp_digest",
                        "password_reset_expires_at",
                        "password_reset_attempts",
                        "password_reset_session_digest",
                        "password_reset_session_expires_at",
                    ]
                )
                LoginOTPState.objects.filter(user=user).update(
                    challenge_digest="",
                    otp_digest="",
                    expires_at=None,
                    attempts=0,
                )
                Token.objects.filter(user=user).delete()
                reset_user = user

    if failure:
        raise VerificationError(failure)
    return reset_user


def password_reset_session_user(user_id, reset_token):
    if not user_id or not isinstance(reset_token, str) or not reset_token:
        return None
    state = VerificationState.objects.filter(user_id=user_id).first()
    if (
        state is None
        or not state.password_reset_session_digest
        or not state.password_reset_session_expires_at
        or state.password_reset_session_expires_at <= timezone.now()
        or not hmac.compare_digest(
            state.password_reset_session_digest,
            _password_reset_session_digest(user_id, reset_token),
        )
    ):
        return None
    return get_user_model().objects.filter(pk=user_id, is_active=True).first()


def _record_password_reset_attempt(state):
    state.password_reset_attempts += 1
    update_fields = ["password_reset_attempts"]
    if state.password_reset_attempts >= OTP_ATTEMPT_LIMIT:
        _clear_password_reset_challenge(state)
        update_fields.extend(
            [
                "password_reset_challenge_digest",
                "password_reset_otp_digest",
                "password_reset_expires_at",
                "password_reset_session_digest",
                "password_reset_session_expires_at",
            ]
        )
    state.save(update_fields=update_fields)
    return _INVALID_PASSWORD_RESET_MESSAGE


def _password_reset_challenge_digest(challenge_id):
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"password-reset-challenge:{challenge_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _password_reset_otp_digest(user_id, email, challenge_id, code):
    message = (
        f"password-reset-otp:{user_id}:{email.lower()}:{challenge_id}:{code}"
    ).encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def _password_reset_session_digest(user_id, reset_token):
    message = f"password-reset-session:{user_id}:{reset_token}".encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()


def _invalidate_undelivered_password_reset_code(user_id, challenge_digest):
    VerificationState.objects.filter(
        user_id=user_id,
        password_reset_challenge_digest=challenge_digest,
    ).update(
        password_reset_otp_digest="",
        password_reset_expires_at=None,
        password_reset_session_digest="",
        password_reset_session_expires_at=None,
    )


def _clear_password_reset_challenge(state):
    state.password_reset_challenge_digest = ""
    state.password_reset_otp_digest = ""
    state.password_reset_expires_at = None
    state.password_reset_session_digest = ""
    state.password_reset_session_expires_at = None


def _clear_password_reset_state(state):
    _clear_password_reset_challenge(state)
    state.password_reset_attempts = 0


def _check_password_reset_send_limit(state, now):
    if (
        state.password_reset_last_sent_at
        and now - state.password_reset_last_sent_at < OTP_RESEND_COOLDOWN
    ):
        raise VerificationError(
            "Wait at least 60 seconds before requesting another reset code."
        )
    window_start = state.password_reset_window_started_at
    if window_start is None or now - window_start >= OTP_SEND_WINDOW:
        state.password_reset_window_started_at = now
        state.password_reset_sends_in_window = 0
    if state.password_reset_sends_in_window >= OTP_SEND_LIMIT:
        raise VerificationError(
            "The hourly password reset email limit was reached."
        )
