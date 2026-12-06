
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.core.validators import MaxValueValidator, MinValueValidator


class Property(models.Model):

    PROPERTY_TYPES = [
        ("SINGLE", "Single Sharing Room"),
        ("DOUBLE", "Double Sharing Room"),
        ("TRIPLE", "Triple Sharing Room"),
        ("FOUR", "Four Sharing Room"),
        ("PRIVATE", "Full Room / Private Room"),
        ("BOYS", "Boys PG"),
        ("GIRLS", "Girls PG"),
    ]

    APPROVAL_STATUS = [
        ("PENDING", "Pending"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
        ("SUSPENDED", "Suspended"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="properties"
    )

    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True, blank=True)
    description = models.TextField()
    property_type = models.CharField(
        max_length=20,
        choices=PROPERTY_TYPES
    )
    GENDER_CHOICES = [
        ("ANY", "Any"),
        ("BOYS", "Boys"),
        ("GIRLS", "Girls"),
    ]
    gender = models.CharField(
        max_length=10,
        choices=GENDER_CHOICES,
        default="ANY",
    )

    monthly_rent = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(1)]
    )

    token_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(1)]
    )

    address = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100, default="Maharashtra")
    pincode = models.CharField(max_length=10)

    latitude = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )

    longitude = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )

    total_beds = models.PositiveIntegerField(default=1)
    available_beds = models.PositiveIntegerField(default=1)

    has_wifi = models.BooleanField(default=False)
    has_ac = models.BooleanField(default=False)
    has_food = models.BooleanField(default=False)
    has_parking = models.BooleanField(default=False)
    has_washing_machine = models.BooleanField(default=False)
    has_cctv = models.BooleanField(default=False)
    has_power_backup = models.BooleanField(default=False)

    approval_status = models.CharField(
        max_length=20,
        choices=APPROVAL_STATUS,
        default="PENDING"
    )
    rejection_reason = models.TextField(blank=True)

    is_available = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        db_table = "rental_properties_property"

    def __str__(self):
        return self.title

    def clean(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValidationError(
                "Provide both latitude and longitude, or leave both blank."
            )
        if self.latitude is not None and not (
            15.5 <= self.latitude <= 22.2
            and 72.5 <= self.longitude <= 80.9
        ):
            raise ValidationError(
                "Property coordinates must be within Maharashtra."
            )
        if self.total_beds < 1:
            raise ValidationError(
                {"total_beds": "A property must have at least one bed."}
            )
        if self.available_beds > self.total_beds:
            raise ValidationError(
                {"available_beds": "Available beds cannot exceed total beds."}
            )
        if self.approval_status == "REJECTED" and not self.rejection_reason.strip():
            raise ValidationError(
                {"rejection_reason": "Provide a reason when rejecting a listing."}
            )


class PropertyImage(models.Model):
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="images"
    )

    image = models.ImageField(upload_to="property_images/")
    caption = models.CharField(max_length=200, blank=True)
    is_primary = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField(default=0)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "rental_properties_propertyimage"
        ordering = ["-is_primary", "position", "uploaded_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["property"],
                condition=models.Q(is_primary=True),
                name="one_primary_image_per_property",
            )
        ]

    def __str__(self):
        return f"Image - {self.property.title}"


class Favorite(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="favorite_properties",
    )
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name="favorited_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        db_table = "rental_properties_favorite"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "property"],
                name="unique_user_favorite_property",
            )
        ]

    def __str__(self):
        return f"{self.user.username} saved {self.property.title}"
