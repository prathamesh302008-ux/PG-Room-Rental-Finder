
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator


def validate_property_image(image):
    max_size = 5 * 1024 * 1024

    if image.size > max_size:
        raise ValidationError("Image size cannot exceed 5 MB.")

    allowed_extensions = ["jpg", "jpeg", "png", "webp"]

    extension = image.name.rsplit(".", 1)[-1].lower()

    if extension not in allowed_extensions:
        raise ValidationError(
            "Only JPG, JPEG, PNG and WEBP images are allowed."
        )


property_image_validator = FileExtensionValidator(
    allowed_extensions=["jpg", "jpeg", "png", "webp"]
)


def validate_monthly_rent(value):
    if value <= 0:
        raise ValidationError("Monthly rent must be greater than zero.")


def validate_token_amount(value):
    if value <= 0:
        raise ValidationError("Booking token must be greater than zero.")
