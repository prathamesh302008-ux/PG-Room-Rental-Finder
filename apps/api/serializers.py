from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from apps.bookings.models import Booking, BookingExtension
from apps.notifications.models import Notification
from apps.payments.models import Payment, Refund
from apps.rent.models import RentInvoice
from apps.properties.models import Favorite, Property, PropertyImage
from apps.reviews.models import Review


User = get_user_model()


class CustomerRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    phone = serializers.CharField(required=True)

    class Meta:
        model = User
        fields = (
            "username",
            "email",
            "first_name",
            "last_name",
            "phone",
            "password",
        )

    def validate_password(self, value):
        try:
            password_validation.validate_password(value)
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.messages) from error
        return value

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "This email address is already registered."
            )
        return value.lower()

    def validate_phone(self, value):
        if not value or not value.isdigit() or len(value) != 10 or value[0] not in "6789":
            raise serializers.ValidationError(
                "Enter a valid 10-digit Indian mobile number."
            )
        return value

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exclude(
            pk=self.instance.pk if self.instance else None
        ).exists():
            raise serializers.ValidationError(
                "This email address is already registered."
            )
        return value

    def create(self, validated_data):
        return User.objects.create_user(
            **validated_data,
            role=User.Role.CUSTOMER,
        )


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )


class LoginResponseSerializer(serializers.Serializer):
    challenge_id = serializers.CharField()
    expires_in = serializers.IntegerField()
    detail = serializers.CharField()


class LoginCompletionResponseSerializer(serializers.Serializer):
    token = serializers.CharField()
    user = serializers.DictField()


class MessageSerializer(serializers.Serializer):
    detail = serializers.CharField()


class EmailVerificationConfirmSerializer(serializers.Serializer):
    code = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=64,
        trim_whitespace=False,
    )


class LoginOTPConfirmSerializer(serializers.Serializer):
    challenge_id = serializers.CharField(max_length=128)
    code = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=64,
        trim_whitespace=False,
    )


class LoginOTPResendSerializer(serializers.Serializer):
    challenge_id = serializers.CharField(max_length=128)


class CategorySerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class PaymentOrderRequestSerializer(serializers.Serializer):
    booking_id = serializers.IntegerField(min_value=1, required=False)
    extension_id = serializers.IntegerField(min_value=1, required=False)
    subscription_id = serializers.IntegerField(min_value=1, required=False)
    rent_invoice_id = serializers.IntegerField(min_value=1, required=False)

    def validate(self, attrs):
        if sum(
            field in attrs
            for field in (
                "booking_id",
                "extension_id",
                "subscription_id",
                "rent_invoice_id",
            )
        ) != 1:
            raise serializers.ValidationError(
                "Provide exactly one booking_id, extension_id, subscription_id, "
                "or rent_invoice_id."
            )
        return attrs


class PaymentOrderResponseSerializer(serializers.Serializer):
    payment_id = serializers.IntegerField()
    key_id = serializers.CharField()
    order_id = serializers.CharField()
    amount = serializers.IntegerField()
    currency = serializers.CharField()
    verify_url = serializers.CharField()


class PaymentVerifyRequestSerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField()
    razorpay_payment_id = serializers.CharField()
    razorpay_signature = serializers.CharField()


class ProfileSerializer(serializers.ModelSerializer):
    role = serializers.CharField(source="get_role_display", read_only=True)
    is_email_verified = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "phone",
            "profile_photo",
            "role",
            "is_email_verified",
        )
        read_only_fields = (
            "id",
            "username",
            "email",
            "role",
            "is_email_verified",
        )

    def validate_phone(self, value):
        if value and (
            not value.isdigit()
            or len(value) != 10
            or value[0] not in "6789"
        ):
            raise serializers.ValidationError(
                "Enter a valid 10-digit Indian mobile number."
            )
        return value

class RegistrationResponseSerializer(serializers.Serializer):
    token = serializers.CharField()
    user = ProfileSerializer()
    email_verification_sent = serializers.BooleanField()
    detail = serializers.CharField()


class PropertyImageSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = PropertyImage
        fields = ("id", "image", "caption", "is_primary", "uploaded_at")

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_image(self, obj):
        if not obj.image:
            return None
        request = self.context.get("request")
        url = obj.image.url
        return request.build_absolute_uri(url) if request else url


class PropertySerializer(serializers.ModelSerializer):
    images = PropertyImageSerializer(many=True, read_only=True)
    owner_name = serializers.SerializerMethodField()

    class Meta:
        model = Property
        fields = (
            "id",
            "title",
            "slug",
            "description",
            "property_type",
            "monthly_rent",
            "token_amount",
            "address",
            "city",
            "district",
            "state",
            "pincode",
            "latitude",
            "longitude",
            "gender",
            "available_beds",
            "total_beds",
            "is_available",
            "has_wifi",
            "has_ac",
            "has_food",
            "has_parking",
            "has_washing_machine",
            "has_cctv",
            "has_power_backup",
            "is_featured",
            "owner_name",
            "images",
            "created_at",
        )

    @extend_schema_field(serializers.CharField())
    def get_owner_name(self, obj):
        return obj.owner.get_full_name() or obj.owner.username


class BookingCreateSerializer(serializers.Serializer):
    property_id = serializers.IntegerField(min_value=1)
    move_in_date = serializers.DateField()
    rental_months = serializers.IntegerField(min_value=1, default=1)

    def validate_move_in_date(self, value):
        from django.utils import timezone

        if value < timezone.localdate():
            raise serializers.ValidationError("Move-in date cannot be in the past.")
        return value

    def create(self, validated_data):
        from apps.bookings.services import (
            BookingOperationError,
            create_booking,
        )

        try:
            return create_booking(
                self.context["request"].user,
                validated_data["property_id"],
                validated_data["move_in_date"],
                validated_data["rental_months"],
            )
        except BookingOperationError as error:
            raise serializers.ValidationError({"detail": str(error)}) from error


class BookingSerializer(serializers.ModelSerializer):
    property_title = serializers.CharField(source="property.title", read_only=True)
    customer_username = serializers.CharField(
        source="tenant.username",
        read_only=True,
    )
    end_date = serializers.DateField(read_only=True)

    class Meta:
        model = Booking
        fields = (
            "id",
            "property",
            "property_title",
            "customer_username",
            "move_in_date",
            "end_date",
            "rental_months",
            "monthly_rent",
            "token_amount",
            "status",
            "payment_status",
            "refund_amount",
            "refund_status",
            "created_at",
        )
        read_only_fields = fields


class BookingExtensionCreateSerializer(serializers.Serializer):
    booking_id = serializers.IntegerField(min_value=1)
    duration_months = serializers.IntegerField(min_value=1, default=1)

    def create(self, validated_data):
        from apps.bookings.services import (
            BookingOperationError,
            create_extension,
        )

        try:
            return create_extension(
                validated_data["booking_id"],
                self.context["request"].user,
                validated_data["duration_months"],
            )
        except BookingOperationError as error:
            raise serializers.ValidationError({"detail": str(error)}) from error


class BookingExtensionSerializer(serializers.ModelSerializer):
    class Meta:
        model = BookingExtension
        fields = (
            "id",
            "booking",
            "start_date",
            "duration_months",
            "amount",
            "status",
            "created_at",
            "confirmed_at",
        )
        read_only_fields = fields


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = (
            "id",
            "booking",
            "extension",
            "subscription",
            "rent_invoice",
            "payment_type",
            "amount",
            "status",
            "gateway_name",
            "gateway_order_id",
            "gateway_payment_id",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class RentInvoiceSerializer(serializers.ModelSerializer):
    property_title = serializers.CharField(
        source="booking.property.title",
        read_only=True,
    )

    class Meta:
        model = RentInvoice
        fields = (
            "id",
            "booking",
            "property_title",
            "period_start",
            "period_end",
            "due_date",
            "amount",
            "status",
            "paid_at",
            "payment_method",
            "offline_reference",
        )
        read_only_fields = fields


class OfflineRentConfirmationSerializer(serializers.Serializer):
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True)


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = (
            "id",
            "booking",
            "amount",
            "reason",
            "status",
            "gateway_refund_id",
            "requested_at",
            "processed_at",
        )
        read_only_fields = fields


class ReviewSerializer(serializers.ModelSerializer):
    customer_username = serializers.CharField(
        source="tenant.username",
        read_only=True,
    )

    class Meta:
        model = Review
        fields = (
            "id",
            "property",
            "customer_username",
            "rating",
            "comment",
            "is_approved",
            "created_at",
        )
        read_only_fields = ("id", "customer_username", "is_approved", "created_at")


class FavoriteSerializer(serializers.ModelSerializer):
    property_data = PropertySerializer(source="property", read_only=True)

    class Meta:
        model = Favorite
        fields = ("id", "property", "property_data", "created_at")
        read_only_fields = ("id", "created_at")


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = (
            "id",
            "title",
            "message",
            "notification_type",
            "is_read",
            "created_at",
        )
        read_only_fields = (
            "id",
            "title",
            "message",
            "notification_type",
            "created_at",
        )
