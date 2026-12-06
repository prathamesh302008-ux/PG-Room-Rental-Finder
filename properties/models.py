from django.db import models
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from builtins import property as builtin_property


class District(models.Model):
    name = models.CharField(max_length=100, unique=True)
    state = models.CharField(max_length=100, default='Maharashtra')

    def clean(self):
        if self.state.strip().lower() != 'maharashtra':
            raise ValidationError({'state': 'Only Districts within Maharashtra are allowed.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name}, {self.state}"


class City(models.Model):
    name = models.CharField(max_length=100)
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='cities')
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = 'Cities'
        unique_together = ('name', 'district')
        ordering = ['name']

    def clean(self):
        if self.district and self.district.state.strip().lower() != 'maharashtra':
            raise ValidationError({'district': 'Selected City must belong to a Maharashtra district.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.district.name})"


class Amenity(models.Model):
    name = models.CharField(max_length=100, unique=True)
    icon_code = models.CharField(max_length=50, blank=True, help_text="CSS or SVG icon identifier")

    class Meta:
        verbose_name_plural = 'Amenities'
        ordering = ['name']

    def __str__(self):
        return self.name


class Property(models.Model):
    PROPERTY_TYPE_CHOICES = (
        ('pg', 'PG Accommodation'),
        ('hostel', 'Hostel'),
        ('room', 'Private Room'),
        ('flat_share', 'Flat / Room Sharing'),
    )

    ROOM_TYPE_CHOICES = (
        ('single', 'Single Room'),
        ('double', 'Double Sharing'),
        ('triple', 'Triple Sharing'),
        ('four', 'Four Sharing'),
        ('private', 'Private Room'),
        ('shared', 'Shared Room'),
    )

    GENDER_CHOICES = (
        ('male', 'Male Only'),
        ('female', 'Female Only'),
        ('any', 'Any / Co-ed'),
    )

    STATUS_CHOICES = (
        ('pending', 'Pending Approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('inactive', 'Inactive'),
    )

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='properties')
    name = models.CharField(max_length=255)
    property_type = models.CharField(max_length=20, choices=PROPERTY_TYPE_CHOICES, default='pg')
    description = models.TextField()
    address = models.TextField()
    area = models.CharField(max_length=150, help_text="Locality or Area, e.g., Kothrud, Bandra West")
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name='properties')
    district = models.ForeignKey(District, on_delete=models.PROTECT, related_name='properties')
    pincode = models.CharField(max_length=6)
    
    monthly_rent = models.DecimalField(max_digits=10, decimal_places=2)
    security_deposit = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    room_type = models.CharField(max_length=20, choices=ROOM_TYPE_CHOICES, default='single')
    gender = models.CharField(max_length=20, choices=GENDER_CHOICES, default='any')
    
    total_rooms = models.PositiveIntegerField(default=1)
    available_rooms = models.PositiveIntegerField(default=1)

    # Boolean amenity flags for quick filtering
    furnished = models.BooleanField(default=False)
    food_available = models.BooleanField(default=False)
    ac = models.BooleanField(default=False)
    wifi = models.BooleanField(default=False)
    parking = models.BooleanField(default=False)
    attached_bathroom = models.BooleanField(default=False)
    laundry = models.BooleanField(default=False)
    power_backup = models.BooleanField(default=False)
    security = models.BooleanField(default=False)

    house_rules = models.TextField(blank=True, help_text="e.g. No smoking, Gate closes at 10 PM")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    is_approved = models.BooleanField(default=False)
    rejection_reason = models.TextField(blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, validators=[MinValueValidator(-180), MaxValueValidator(180)])
    show_exact_location = models.BooleanField(default=False)
    
    amenities = models.ManyToManyField(Amenity, blank=True, related_name='properties')
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'Properties'
        ordering = ['-created_at']

    def clean(self):
        # Enforce Maharashtra validation
        if self.district and self.district.state.strip().lower() != 'maharashtra':
            raise ValidationError({'district': 'Listings are strictly restricted to Maharashtra.'})
        if self.city_id and self.district_id and self.city.district_id != self.district_id:
            raise ValidationError({'city': 'Selected city does not belong to the selected district.'})
        if self.available_rooms > self.total_rooms:
            raise ValidationError({'available_rooms': 'Available rooms cannot exceed total rooms.'})
        if self.monthly_rent is not None and self.monthly_rent <= 0:
            raise ValidationError({'monthly_rent': 'Monthly rent must be greater than zero.'})
        if self.status == 'rejected' and not self.rejection_reason.strip():
            raise ValidationError({'rejection_reason': 'Rejected listings must include a reason.'})
        if self.latitude is not None and not 15.5 <= self.latitude <= 22.2:
            raise ValidationError({'latitude': 'The selected location must be within Maharashtra.'})
        if self.longitude is not None and not 72.5 <= self.longitude <= 80.9:
            raise ValidationError({'longitude': 'The selected location must be within Maharashtra.'})
        if (self.latitude is None) != (self.longitude is None):
            raise ValidationError('Provide both latitude and longitude, or leave both blank.')

    def save(self, *args, **kwargs):
        # Keep is_approved synchronized with status
        if self.status == 'approved':
            self.is_approved = True
        elif self.status in ['pending', 'rejected', 'inactive']:
            self.is_approved = False
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def primary_image(self):
        primary = self.images.filter(is_primary=True).first()
        if primary:
            return primary
        return self.images.first()

    def __str__(self):
        return f"{self.name} - {self.city.name} (₹{self.monthly_rent}/mo)"


class PropertyImage(models.Model):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='properties/')
    is_primary = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Image for {self.property.name}"


class Favorite(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='favorites')
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='favorited_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'property')

    def __str__(self):
        return f"{self.user.username} -> {self.property.name}"


class Inquiry(models.Model):
    STATUS_CHOICES = (
        ('new', 'New'),
        ('contacted', 'Contacted'),
        ('closed', 'Closed'),
    )
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='inquiries_sent')
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='inquiries')
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='inquiries_received')
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=15)
    message = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'Inquiries'
        ordering = ['-created_at']

    def __str__(self):
        return f"Inquiry from {self.name} for {self.property.name}"


class VerifiedStay(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Pending verification'),
        ('verified', 'Verified'),
        ('rejected', 'Rejected'),
    )
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='stays')
    guest = models.ForeignKey(User, on_delete=models.CASCADE, related_name='verified_stays')
    visit_request = models.OneToOneField('VisitRequest', on_delete=models.SET_NULL, null=True, blank=True, related_name='verified_stay')
    check_in = models.DateField()
    check_out = models.DateField(null=True, blank=True)
    evidence_reference = models.CharField(max_length=255, blank=True, help_text='Internal reference only; do not store identity documents here.')
    admin_note = models.TextField(blank=True, max_length=1000)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='stays_verified')
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def clean(self):
        if self.check_out and self.check_out < self.check_in:
            raise ValidationError({'check_out': 'Check-out cannot be before check-in.'})
        if self.status == 'verified' and not self.verified_by_id:
            raise ValidationError({'verified_by': 'A staff verifier is required.'})
        if self.verified_by_id and not self.verified_by.is_staff:
            raise ValidationError({'verified_by': 'Only authorized staff can verify stays.'})
        if self.verified_by_id and self.verified_by_id == self.guest_id:
            raise ValidationError({'verified_by': 'Users cannot verify their own stays.'})
        if self.status == 'verified' and not self.evidence_reference.strip():
            raise ValidationError({'evidence_reference': 'Verified stays require an internal evidence reference.'})
        if self.status == 'verified' and not self.check_out:
            raise ValidationError({'check_out': 'Verified stays must have a completed check-out date.'})
        if self.visit_request_id and self.status == 'verified' and self.visit_request.status != 'completed':
            raise ValidationError({'visit_request': 'Only completed visit requests can support verified stays.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class Review(models.Model):
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='reviews')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='property_reviews')
    verified_stay = models.ForeignKey(VerifiedStay, on_delete=models.SET_NULL, null=True, blank=True, related_name='review')
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    body = models.TextField(max_length=2000)
    is_approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['property', 'user'], name='one_review_per_user_property'),
            models.UniqueConstraint(fields=['verified_stay'], condition=models.Q(verified_stay__isnull=False), name='one_review_per_verified_stay'),
        ]
        ordering = ['-created_at']

    def clean(self):
        if self.verified_stay_id:
            stay = self.verified_stay
            if stay.status != 'verified':
                raise ValidationError({'verified_stay': 'Only verified stays can receive a verified-stay review.'})
            if stay.property_id != self.property_id or stay.guest_id != self.user_id:
                raise ValidationError({'verified_stay': 'This stay does not belong to the review author and property.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @builtin_property
    def is_verified_stay(self):
        return bool(self.verified_stay_id and self.verified_stay.status == 'verified')


class VisitRequest(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Pending'), ('confirmed', 'Confirmed'), ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'), ('completed', 'Completed'),
    )
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='visit_requests')
    seeker = models.ForeignKey(User, on_delete=models.CASCADE, related_name='visit_requests')
    requested_for = models.DateTimeField()
    message = models.TextField(blank=True, max_length=1000)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    owner_note = models.TextField(blank=True, max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['requested_for', '-created_at']
        constraints = [models.UniqueConstraint(fields=['property', 'seeker', 'requested_for'], name='unique_visit_request')]


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=160)
    message = models.TextField(max_length=1000)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class ContactSubmission(models.Model):
    name = models.CharField(max_length=100)
    email = models.EmailField()
    subject = models.CharField(max_length=200)
    message = models.TextField(max_length=5000)
    created_at = models.DateTimeField(auto_now_add=True)
    is_resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']
