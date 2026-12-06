from django import forms
from .models import Property, City, District, Amenity, Inquiry, Review, VisitRequest
from django.utils import timezone
from django.core.exceptions import ValidationError


class PropertyForm(forms.ModelForm):
    class Meta:
        model = Property
        fields = [
            'name', 'property_type', 'description', 'address', 'area',
            'district', 'city', 'pincode', 'monthly_rent', 'security_deposit',
            'room_type', 'gender', 'total_rooms', 'available_rooms',
            'furnished', 'food_available', 'ac', 'wifi', 'parking',
            'attached_bathroom', 'laundry', 'power_backup', 'security',
            'house_rules', 'amenities', 'latitude', 'longitude', 'show_exact_location'
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'address': forms.Textarea(attrs={'rows': 2}),
            'house_rules': forms.Textarea(attrs={'rows': 3}),
            'amenities': forms.CheckboxSelectMultiple(),
            'latitude': forms.NumberInput(attrs={'step': '0.000001', 'min': '15.5', 'max': '22.2'}),
            'longitude': forms.NumberInput(attrs={'step': '0.000001', 'min': '72.5', 'max': '80.9'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Filter districts strictly to Maharashtra
        self.fields['district'].queryset = District.objects.filter(state__iexact='Maharashtra')
        self.fields['city'].queryset = City.objects.filter(district__state__iexact='Maharashtra', is_active=True)

    def clean_district(self):
        district = self.cleaned_data.get('district')
        if district and district.state.strip().lower() != 'maharashtra':
            raise ValidationError("Listings are strictly restricted to Maharashtra districts.")
        return district

    def clean(self):
        cleaned_data = super().clean()
        district = cleaned_data.get('district')
        city = cleaned_data.get('city')
        available = cleaned_data.get('available_rooms')
        total = cleaned_data.get('total_rooms')
        rent = cleaned_data.get('monthly_rent')

        if city and district and city.district != district:
            self.add_error('city', "Selected City does not belong to the selected Maharashtra District.")

        if available is not None and total is not None and available > total:
            self.add_error('available_rooms', "Available rooms cannot be greater than total rooms.")

        if rent is not None and rent <= 0:
            self.add_error('monthly_rent', "Monthly rent must be greater than 0.")

        return cleaned_data


class InquiryForm(forms.ModelForm):
    class Meta:
        model = Inquiry
        fields = ['name', 'phone', 'message']
        widgets = {
            'message': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Hi, I am interested in this room. Is it available?'}),
        }

    def clean_phone(self):
        phone = self.cleaned_data['phone'].strip()
        if not phone.replace('+', '').replace(' ', '').isdigit() or len(phone.replace(' ', '').replace('+91', '')) != 10:
            raise forms.ValidationError('Enter a valid 10-digit Indian phone number.')
        return phone


class ReviewForm(forms.ModelForm):
    rating = forms.TypedChoiceField(
        choices=[(value, f'{value}/5') for value in range(1, 6)],
        coerce=int,
        empty_value=None,
    )

    class Meta:
        model = Review
        fields = ['rating', 'body']
        widgets = {'body': forms.Textarea(attrs={'rows': 4, 'placeholder': 'Share your genuine experience.'})}


class VisitRequestForm(forms.ModelForm):
    class Meta:
        model = VisitRequest
        fields = ['requested_for', 'message']
        widgets = {'requested_for': forms.DateTimeInput(attrs={'type': 'datetime-local'}), 'message': forms.Textarea(attrs={'rows': 3})}

    def clean_requested_for(self):
        requested_for = self.cleaned_data['requested_for']
        if requested_for <= timezone.now():
            raise forms.ValidationError('Choose a future visit date and time.')
        return requested_for
