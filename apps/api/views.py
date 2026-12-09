import hashlib
import hmac
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth import logout as auth_logout
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import GenericAPIView, ListCreateAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema

from apps.bookings.models import Booking, BookingExtension
from apps.accounts.verification import (
    OTP_LIFETIME,
    VerificationError,
    VerificationServiceUnavailable,
    confirm_email_verification,
    confirm_login_otp,
    resend_login_otp,
    send_email_verification,
    send_login_otp,
)
from apps.bookings.services import (
    BookingOperationError,
    cancel_booking,
    create_booking,
    create_extension,
)
from apps.notifications.models import Notification
from apps.payments.gateway import PaymentGatewayError, create_order, fetch_payment
from apps.payments.models import Payment, Refund
from apps.rent.models import RentInvoice
from apps.rent.services import RentOperationError, confirm_offline_rent_payment
from apps.payments.services import (
    WebhookProcessingError,
    apply_captured_payment,
)
from apps.properties.models import Favorite, Property
from apps.reviews.models import Review
from apps.subscriptions.models import OwnerSubscription
from .permissions import IsEmailVerified

from .serializers import (
    BookingCreateSerializer,
    BookingExtensionCreateSerializer,
    BookingExtensionSerializer,
    BookingSerializer,
    CategorySerializer,
    CustomerRegistrationSerializer,
    FavoriteSerializer,
    NotificationSerializer,
    LoginResponseSerializer,
    LoginSerializer,
    LoginCompletionResponseSerializer,
    LoginOTPConfirmSerializer,
    LoginOTPResendSerializer,
    MessageSerializer,
    OfflineRentConfirmationSerializer,
    PaymentSerializer,
    PaymentOrderRequestSerializer,
    PaymentOrderResponseSerializer,
    PaymentVerifyRequestSerializer,
    RegistrationResponseSerializer,
    ProfileSerializer,
    EmailVerificationConfirmSerializer,
    PropertySerializer,
    RefundSerializer,
    ReviewSerializer,
    RentInvoiceSerializer,
)


User = get_user_model()


class RegistrationView(GenericAPIView):
    permission_classes = [AllowAny]
    serializer_class = CustomerRegistrationSerializer

    @extend_schema(
        request=CustomerRegistrationSerializer,
        responses={201: RegistrationResponseSerializer},
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        token, _ = Token.objects.get_or_create(user=user)
        try:
            send_email_verification(user, request)
        except VerificationServiceUnavailable:
            email_verification_sent = False
            detail = (
                "Your account was created, but the verification email could "
                "not be sent. Check SMTP configuration and request a new code."
            )
        except VerificationError:
            email_verification_sent = False
            detail = (
                "Your account was created, but the verification code is not "
                "available. Request a new code."
            )
        else:
            email_verification_sent = True
            detail = "Please verify your email address using the code sent."
        return Response(
            {
                "token": token.key,
                "user": ProfileSerializer(user).data,
                "email_verification_sent": email_verification_sent,
                "detail": detail,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        request=LoginSerializer,
        responses={202: LoginResponseSerializer},
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        identifier = serializer.validated_data["username"].strip()
        password = serializer.validated_data["password"]
        user_record = User.objects.filter(email__iexact=identifier).first()
        username = user_record.username if user_record else identifier
        user = authenticate(request, username=username, password=password)
        if user is None:
            return Response(
                {"detail": "Invalid username/email or password."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not user.is_admin and not user.is_email_verified:
            return Response(
                {"detail": "Please verify your email address before signing in."},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            challenge_id = send_login_otp(user)
        except VerificationServiceUnavailable as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except VerificationError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        return Response(
            {
                "challenge_id": challenge_id,
                "expires_in": int(OTP_LIFETIME.total_seconds()),
                "detail": "A login code has been sent to your email.",
            },
            status=status.HTTP_202_ACCEPTED,
        )


class LoginOTPConfirmView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        request=LoginOTPConfirmSerializer,
        responses={200: LoginCompletionResponseSerializer},
    )
    def post(self, request):
        serializer = LoginOTPConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = confirm_login_otp(
                serializer.validated_data["challenge_id"],
                serializer.validated_data.get("code"),
            )
        except VerificationError as error:
            error_status = (
                status.HTTP_429_TOO_MANY_REQUESTS
                if str(error).startswith("Too many incorrect")
                else status.HTTP_400_BAD_REQUEST
            )
            return Response({"detail": str(error)}, status=error_status)
        if not user.is_admin and not user.is_email_verified:
            return Response(
                {"detail": "Please verify your email address before signing in."},
                status=status.HTTP_403_FORBIDDEN,
            )
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {
                "token": token.key,
                "user": ProfileSerializer(user).data,
            }
        )


class LoginOTPResendView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        request=LoginOTPResendSerializer,
        responses={202: LoginResponseSerializer},
    )
    def post(self, request):
        serializer = LoginOTPResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            challenge_id = resend_login_otp(
                serializer.validated_data["challenge_id"]
            )
        except VerificationServiceUnavailable as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except VerificationError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        return Response(
            {
                "challenge_id": challenge_id,
                "expires_in": int(OTP_LIFETIME.total_seconds()),
                "detail": "A new login code has been sent.",
            },
            status=status.HTTP_202_ACCEPTED,
        )


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        if isinstance(request.auth, Token):
            request.auth.delete()
        auth_logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProfileView(RetrieveUpdateAPIView):
    serializer_class = ProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


class EmailVerificationRequestView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={202: MessageSerializer})
    def post(self, request):
        try:
            send_email_verification(request.user, request)
        except VerificationServiceUnavailable as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except VerificationError as error:
            raise ValidationError({"detail": str(error)}) from error
        return Response(
            {"detail": "Email verification code sent."},
            status=status.HTTP_202_ACCEPTED,
        )


class EmailVerificationConfirmView(APIView):
    permission_classes = [IsAuthenticated]
    serializer_class = EmailVerificationConfirmSerializer

    @extend_schema(
        request=EmailVerificationConfirmSerializer,
        responses={200: MessageSerializer},
    )
    def post(self, request):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            confirm_email_verification(
                request.user,
                serializer.validated_data.get("code"),
            )
        except VerificationError as error:
            raise ValidationError({"detail": str(error)}) from error
        return Response({"detail": "Your email address has been verified."})


class PropertyViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PropertySerializer
    permission_classes = [AllowAny]
    queryset = Property.objects.none()

    def get_queryset(self):
        queryset = Property.objects.filter(
            approval_status="APPROVED",
            is_available=True,
            available_beds__gt=0,
        ).prefetch_related("images")
        query = self.request.query_params
        city = query.get("city", "").strip()
        location = query.get("location", "").strip()
        category = query.get("category", "").strip()
        gender = query.get("gender", "").strip().upper()
        if city:
            queryset = queryset.filter(city__icontains=city)
        if location:
            queryset = queryset.filter(
                models_q("address", location)
                | models_q("city", location)
                | models_q("district", location)
                | models_q("pincode", location)
            )
        valid_categories = {value for value, _ in Property.PROPERTY_TYPES}
        if category:
            if category not in valid_categories:
                raise ValidationError({"category": "Unknown PG category."})
            queryset = queryset.filter(property_type=category)
        if gender:
            if gender not in {value for value, _ in Property.GENDER_CHOICES}:
                raise ValidationError({"gender": "Choose ANY, BOYS, or GIRLS."})
            queryset = queryset.filter(gender=gender)
        for parameter, lookup in (
            ("min_rent", "monthly_rent__gte"),
            ("max_rent", "monthly_rent__lte"),
        ):
            raw_value = query.get(parameter)
            if raw_value:
                try:
                    value = Decimal(raw_value)
                except InvalidOperation as error:
                    raise ValidationError(
                        {parameter: "Enter a valid rent amount."}
                    ) from error
                if not value.is_finite() or value < 0:
                    raise ValidationError(
                        {parameter: "Rent cannot be negative."}
                    )
                queryset = queryset.filter(**{lookup: value})
        beds = query.get("beds")
        if beds:
            try:
                beds_value = int(beds)
            except ValueError as error:
                raise ValidationError({"beds": "Enter a whole number."}) from error
            if beds_value < 1:
                raise ValidationError({"beds": "Beds must be positive."})
            queryset = queryset.filter(available_beds__gte=beds_value)
        food = query.get("food")
        if food in {"true", "false"}:
            queryset = queryset.filter(has_food=(food == "true"))
        for facility in (
            "has_wifi",
            "has_ac",
            "has_parking",
            "has_washing_machine",
            "has_cctv",
            "has_power_backup",
        ):
            if query.get(facility) == "true":
                queryset = queryset.filter(**{facility: True})

        ordering = query.get("ordering", "-created_at")
        if ordering not in {"-created_at", "monthly_rent", "-monthly_rent"}:
            raise ValidationError({"ordering": "Unsupported sort order."})
        return queryset.order_by(ordering)


def models_q(field, value):
    from django.db.models import Q

    return Q(**{f"{field}__icontains": value})


class PropertyCategoryView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(responses=CategorySerializer(many=True))
    def get(self, request):
        return Response(
            [{"value": value, "label": label} for value, label in Property.PROPERTY_TYPES]
        )


class BookingViewSet(viewsets.ModelViewSet):
    permission_classes = [IsEmailVerified]
    queryset = Booking.objects.none()
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        queryset = Booking.objects.select_related("property", "tenant")
        if self.request.user.is_staff:
            return queryset
        if self.request.user.role == "TENANT":
            return queryset.filter(tenant=self.request.user)
        if self.request.user.role == "OWNER":
            return queryset.filter(property__owner=self.request.user)
        return queryset.none()

    def get_serializer_class(self):
        if self.action == "create":
            return BookingCreateSerializer
        return BookingSerializer

    def create(self, request, *args, **kwargs):
        if request.user.role != "TENANT":
            raise PermissionDenied("Only customers may create bookings.")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking = serializer.save()
        return Response(
            BookingSerializer(booking, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        if request.user.role != "TENANT":
            raise PermissionDenied("Only customers may cancel their bookings.")
        booking = self.get_object()
        reason = str(request.data.get("reason", "")).strip()
        if not reason or len(reason) > 2000:
            raise ValidationError({"reason": "A reason of up to 2000 characters is required."})
        try:
            booking = cancel_booking(booking.pk, request.user, reason)
        except BookingOperationError as error:
            raise ValidationError({"detail": str(error)}) from error
        return Response(BookingSerializer(booking).data)


class BookingExtensionListCreateView(ListCreateAPIView):
    permission_classes = [IsEmailVerified]
    queryset = BookingExtension.objects.none()

    def get_queryset(self):
        if self.request.user.role != "TENANT":
            return BookingExtension.objects.none()
        return BookingExtension.objects.filter(
            booking__tenant=self.request.user
        ).select_related("booking")

    def get_serializer_class(self):
        if self.request.method == "POST":
            return BookingExtensionCreateSerializer
        return BookingExtensionSerializer

    def create(self, request, *args, **kwargs):
        if request.user.role != "TENANT":
            raise PermissionDenied("Only customers may extend bookings.")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        extension = serializer.save()
        return Response(
            BookingExtensionSerializer(extension).data,
            status=status.HTTP_201_CREATED,
        )


class PaymentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PaymentSerializer
    permission_classes = [IsEmailVerified]
    queryset = Payment.objects.none()

    def get_queryset(self):
        if self.request.user.is_staff:
            return Payment.objects.all()
        return Payment.objects.filter(user=self.request.user).select_related(
            "booking",
            "extension",
            "subscription",
            "rent_invoice",
        )


class PaymentOrderView(APIView):
    permission_classes = [IsEmailVerified]

    @extend_schema(
        request=PaymentOrderRequestSerializer,
        responses={
            201: PaymentOrderResponseSerializer,
            503: None,
        },
    )
    def post(self, request):
        serializer = PaymentOrderRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if "rent_invoice_id" in serializer.validated_data:
            raise ValidationError(
                {
                    "rent_invoice_id": (
                        "Monthly rent must be paid offline to the Owner "
                        "at the property."
                    )
                }
            )
        selectors = [
            ("booking_id", "BOOKING_TOKEN"),
            ("extension_id", "BOOKING_EXTENSION"),
            ("subscription_id", "PREMIUM_SUBSCRIPTION"),
        ]
        selected = [
            (key, kind)
            for key, kind in selectors
            if key in serializer.validated_data
        ]
        field, payment_type = selected[0]
        if not settings_configured():
            return Response(
                {"detail": "Razorpay credentials are not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        with transaction.atomic():
            payment = self._get_or_create_payment(
                request.user,
                field,
                payment_type,
                serializer.validated_data[field],
            )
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
            except PaymentGatewayError as error:
                return Response(
                    {"detail": str(error)},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
        return Response(
            {
                "payment_id": payment.pk,
                "key_id": settings_key_id(),
                "order_id": payment.gateway_order_id,
                "amount": int(payment.amount * 100),
                "currency": "INR",
                "verify_url": f"/api/payments/{payment.pk}/verify/",
            },
            status=status.HTTP_201_CREATED,
        )

    def _get_or_create_payment(self, user, field, payment_type, object_id):
        if field == "booking_id":
            booking = get_object_or_404(
                Booking.objects.select_for_update(),
                pk=object_id,
                tenant=user,
                status__in=["PENDING", "TOKEN_PENDING"],
            )
            if booking.token_amount <= 0 or booking.payment_status == "TOKEN_PAID":
                raise ValidationError({"booking_id": "This booking cannot accept token payment."})
            return Payment.objects.get_or_create(
                booking=booking,
                payment_type=payment_type,
                status="PENDING",
                defaults={
                    "user": user,
                    "amount": booking.token_amount,
                },
            )[0]
        if field == "extension_id":
            extension = get_object_or_404(
                BookingExtension.objects.select_for_update(),
                pk=object_id,
                booking__tenant=user,
                status="PENDING",
            )
            return Payment.objects.get_or_create(
                extension=extension,
                status="PENDING",
                defaults={
                    "booking": extension.booking,
                    "user": user,
                    "payment_type": payment_type,
                    "amount": extension.amount,
                },
            )[0]
        subscription = get_object_or_404(
            OwnerSubscription.objects.select_for_update().select_related("plan"),
            pk=object_id,
            owner=user,
            status="PENDING",
        )
        if subscription.plan.price <= 0:
            raise ValidationError({"subscription_id": "This plan does not require payment."})
        return Payment.objects.get_or_create(
            subscription=subscription,
            status="PENDING",
            defaults={
                "user": user,
                "payment_type": payment_type,
                "amount": subscription.plan.price,
            },
        )[0]


class PaymentVerifyView(APIView):
    permission_classes = [IsEmailVerified]

    @extend_schema(
        request=PaymentVerifyRequestSerializer,
        responses={200: PaymentSerializer},
    )
    def post(self, request, payment_id):
        serializer = PaymentVerifyRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = get_object_or_404(
            Payment,
            pk=payment_id,
            user=request.user,
        )
        order_id = serializer.validated_data["razorpay_order_id"]
        gateway_payment_id = serializer.validated_data["razorpay_payment_id"]
        signature = serializer.validated_data["razorpay_signature"]
        expected = hmac.new(
            settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
            f"{order_id}|{gateway_payment_id}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if (
            order_id != payment.gateway_order_id
            or not gateway_payment_id
            or not hmac.compare_digest(expected, signature)
        ):
            return Response(
                {"detail": "Payment signature verification failed."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            gateway_payment = fetch_payment(gateway_payment_id)
            payment, _ = apply_captured_payment(
                payment.pk,
                gateway_payment,
                signature,
            )
        except (PaymentGatewayError, WebhookProcessingError) as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(PaymentSerializer(payment).data)


class RefundViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = RefundSerializer
    permission_classes = [IsEmailVerified]
    queryset = Refund.objects.none()

    def get_queryset(self):
        if self.request.user.is_staff:
            return Refund.objects.select_related("booking", "original_payment")
        return Refund.objects.filter(
            booking__tenant=self.request.user
        ).select_related("booking", "original_payment")


class RentInvoiceViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = RentInvoiceSerializer
    permission_classes = [IsEmailVerified]
    queryset = RentInvoice.objects.none()

    def get_queryset(self):
        queryset = RentInvoice.objects.select_related(
            "booking__property",
            "booking__tenant",
            "offline_confirmed_by",
        )
        if self.request.user.is_staff:
            return queryset
        if self.request.user.role == "TENANT":
            return queryset.filter(booking__tenant=self.request.user)
        if self.request.user.role == "OWNER":
            return queryset.filter(
                booking__property__owner=self.request.user
            )
        return queryset.none()

    @action(detail=True, methods=["post"], url_path="confirm-offline")
    def confirm_offline(self, request, pk=None):
        if request.user.role != "OWNER":
            raise PermissionDenied("Only property Owners can confirm offline rent.")
        invoice = self.get_object()
        serializer = OfflineRentConfirmationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            invoice = confirm_offline_rent_payment(
                invoice.pk,
                request.user,
                reference=serializer.validated_data.get("reference", ""),
                notes=serializer.validated_data.get("notes", ""),
            )
        except RentOperationError as error:
            raise ValidationError({"detail": str(error)}) from error
        return Response(self.get_serializer(invoice).data)


class ReviewViewSet(viewsets.ModelViewSet):
    serializer_class = ReviewSerializer
    permission_classes = [IsEmailVerified]
    queryset = Review.objects.none()
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        return Review.objects.filter(
            is_approved=True,
            property__approval_status="APPROVED",
        ).select_related("property", "tenant")

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [AllowAny()]
        return super().get_permissions()

    def perform_create(self, serializer):
        if self.request.user.role != "TENANT":
            raise PermissionDenied("Only customers may write reviews.")
        property_obj = serializer.validated_data["property"]
        if property_obj.approval_status != "APPROVED":
            raise ValidationError({"property": "Only approved properties can be reviewed."})
        if Review.objects.filter(
            tenant=self.request.user,
            property=property_obj,
        ).exists():
            raise ValidationError({"property": "You have already reviewed this property."})
        try:
            serializer.save(tenant=self.request.user, is_approved=False)
        except IntegrityError as error:
            raise ValidationError(
                {"property": "You have already reviewed this property."}
            ) from error


class FavoriteViewSet(viewsets.ModelViewSet):
    serializer_class = FavoriteSerializer
    permission_classes = [IsEmailVerified]
    queryset = Favorite.objects.none()
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        if self.request.user.role != "TENANT":
            return Favorite.objects.none()
        return Favorite.objects.filter(
            user=self.request.user,
            property__approval_status="APPROVED",
        ).select_related("property").prefetch_related("property__images")

    def create(self, request, *args, **kwargs):
        if request.user.role != "TENANT":
            raise PermissionDenied("Only customers may save properties.")
        property_id = request.data.get("property")
        property_obj = get_object_or_404(
            Property,
            pk=property_id,
            approval_status="APPROVED",
        )
        favorite, _ = Favorite.objects.get_or_create(
            user=request.user,
            property=property_obj,
        )
        return Response(
            self.get_serializer(favorite).data,
            status=status.HTTP_201_CREATED,
        )


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = NotificationSerializer
    permission_classes = [IsEmailVerified]
    queryset = Notification.objects.none()

    def get_queryset(self):
        return Notification.objects.filter(
            recipient=self.request.user
        )

    @action(detail=True, methods=["post"])
    def mark_read(self, request, pk=None):
        notification = self.get_object()
        notification.is_read = True
        notification.save(update_fields=["is_read"])
        return Response(self.get_serializer(notification).data)


def settings_configured():
    return bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)


def settings_key_id():
    return settings.RAZORPAY_KEY_ID
