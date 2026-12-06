from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Q, Count, Avg
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.utils import timezone
from PIL import Image
from .models import Property, PropertyImage, City, District, Amenity, Favorite, Inquiry, Notification, Review, VisitRequest, VerifiedStay
from .forms import PropertyForm, InquiryForm, ReviewForm, VisitRequestForm
from accounts.models import UserProfile
from .notifications import notify_user

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.db.models import Count

from .models import Property


@login_required
def owner_dashboard_view(request):
    """Dashboard for the logged-in property owner."""
    properties = Property.objects.filter(owner=request.user).order_by("-id")

    context = {
        "properties": properties,
        "total_listings": properties.count(),
    }

    return render(
        request,
        "properties/owner_dashboard.html",
        context,
    )


@login_required

@login_required
def user_dashboard_view(request):
    from .models import VisitRequest, Favorite

    favorites = Favorite.objects.filter(
        user=request.user
    ).select_related("property")

    visits = VisitRequest.objects.filter(
        seeker=request.user
    ).select_related("property").order_by("-id")

    context = {
        "favorites": favorites,
        "visits": visits,
        "favorite_count": favorites.count(),
        "visit_count": visits.count(),
    }

    return render(
        request,
        "properties/user_dashboard.html",
        context,
    )



def _validate_images(files):
    errors = []
    for image_file in files:
        if image_file.size > 5 * 1024 * 1024:
            errors.append(f'{image_file.name} is larger than 5 MB.')
            continue
        try:
            with Image.open(image_file) as image:
                image.verify()
        except (Image.UnidentifiedImageError, OSError):
            errors.append(f'{image_file.name} is not a valid image.')
    return errors


def home_view(request):
    featured_properties = Property.objects.filter(
        status='approved', is_approved=True
    ).select_related('city', 'district').prefetch_related('images')[:6]

    popular_cities = City.objects.filter(is_active=True).annotate(
        property_count=Count('properties', filter=Q(properties__status='approved', properties__is_approved=True))
    ).order_by('-property_count')[:10]

    all_cities = City.objects.filter(is_active=True).order_by('name')

    return render(request, 'properties/home.html', {
        'featured_properties': featured_properties,
        'popular_cities': popular_cities,
        'all_cities': all_cities,
    })


def property_list_view(request):
    properties = Property.objects.filter(status='approved', is_approved=True, available_rooms__gt=0).select_related('city', 'district').prefetch_related('images', 'amenities')

    # Query Filter Parameters
    city_param = request.GET.get('city', '').strip()
    area_param = request.GET.get('area', '').strip()
    min_rent = request.GET.get('min_rent', '').strip()
    max_rent = request.GET.get('max_rent', '').strip()
    room_type = request.GET.get('room_type', '').strip()
    gender = request.GET.get('gender', '').strip()
    property_type = request.GET.get('property_type', '').strip()
    availability = request.GET.get('availability', '').strip()

    # Boolean filters
    furnished = request.GET.get('furnished') == 'on' or request.GET.get('furnished') == 'true'
    ac = request.GET.get('ac') == 'on' or request.GET.get('ac') == 'true'
    wifi = request.GET.get('wifi') == 'on' or request.GET.get('wifi') == 'true'
    food = request.GET.get('food') == 'on' or request.GET.get('food') == 'true'
    parking = request.GET.get('parking') == 'on' or request.GET.get('parking') == 'true'
    attached_bathroom = request.GET.get('attached_bathroom') == 'on' or request.GET.get('attached_bathroom') == 'true'
    laundry = request.GET.get('laundry') == 'on' or request.GET.get('laundry') == 'true'
    power_backup = request.GET.get('power_backup') == 'on' or request.GET.get('power_backup') == 'true'
    security = request.GET.get('security') == 'on' or request.GET.get('security') == 'true'

    # Filter logic
    if city_param:
        properties = properties.filter(Q(city__name__icontains=city_param) | Q(district__name__icontains=city_param) | Q(name__icontains=city_param))

    if area_param:
        properties = properties.filter(area__icontains=area_param)

    if min_rent and min_rent.isdigit():
        properties = properties.filter(monthly_rent__gte=float(min_rent))

    if max_rent and max_rent.isdigit():
        properties = properties.filter(monthly_rent__lte=float(max_rent))

    if room_type:
        properties = properties.filter(room_type=room_type)

    if gender and gender != 'any':
        properties = properties.filter(Q(gender=gender) | Q(gender='any'))

    if property_type:
        properties = properties.filter(property_type=property_type)
    if availability == 'available':
        properties = properties.filter(available_rooms__gt=0)

    if furnished: properties = properties.filter(furnished=True)
    if ac: properties = properties.filter(ac=True)
    if wifi: properties = properties.filter(wifi=True)
    if food: properties = properties.filter(food_available=True)
    if parking: properties = properties.filter(parking=True)
    if attached_bathroom: properties = properties.filter(attached_bathroom=True)
    if laundry: properties = properties.filter(laundry=True)
    if power_backup: properties = properties.filter(power_backup=True)
    if security: properties = properties.filter(security=True)

    # Sorting
    sort = request.GET.get('sort', 'newest')
    if sort == 'price_low':
        properties = properties.order_by('monthly_rent')
    elif sort == 'price_high':
        properties = properties.order_by('-monthly_rent')
    else:
        properties = properties.order_by('-created_at')

    # Pagination (9 rooms per page)
    paginator = Paginator(properties, 9)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    # Saved favorites list for current user
    user_fav_ids = []
    if request.user.is_authenticated:
        user_fav_ids = list(Favorite.objects.filter(user=request.user).values_list('property_id', flat=True))

    all_cities = City.objects.filter(is_active=True).order_by('name')

    return render(request, 'properties/list.html', {
        'page_obj': page_obj,
        'user_fav_ids': user_fav_ids,
        'all_cities': all_cities,
        'total_count': properties.count(),
        # Pass filter state back to template
        'selected_city': city_param,
        'selected_area': area_param,
        'selected_min_rent': min_rent,
        'selected_max_rent': max_rent,
        'selected_room_type': room_type,
        'selected_gender': gender,
        'selected_property_type': property_type,
        'selected_availability': availability,
        'sort': sort,
        'filter_flags': {
            'furnished': furnished, 'ac': ac, 'wifi': wifi, 'food': food,
            'parking': parking, 'attached_bathroom': attached_bathroom,
            'laundry': laundry, 'power_backup': power_backup, 'security': security
        }
    })


def property_detail_view(request, pk):
    property_obj = get_object_or_404(Property.objects.select_related('city', 'district', 'owner').prefetch_related('images', 'amenities', 'reviews__user'), pk=pk)

    # Authorization check for unapproved properties
    if property_obj.status != 'approved' or not property_obj.is_approved:
        if not request.user.is_authenticated or (request.user != property_obj.owner and not request.user.is_staff):
            messages.error(request, "This listing is currently pending admin approval.")
            return redirect('property_list')

    is_favorite = False
    if request.user.is_authenticated:
        is_favorite = Favorite.objects.filter(user=request.user, property=property_obj).exists()

    inquiry_form = InquiryForm()
    review_form = ReviewForm()
    visit_form = VisitRequestForm()
    reviews = property_obj.reviews.filter(is_approved=True).select_related('user')
    review_average = reviews.aggregate(average=Avg('rating'))['average']

    return render(request, 'properties/detail.html', {
        'property': property_obj,
        'is_favorite': is_favorite,
        'inquiry_form': inquiry_form,
        'review_form': review_form,
        'visit_form': visit_form,
        'reviews': reviews,
        'review_average': review_average,
    })


@login_required
def add_property_view(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    if not profile.is_owner():
        profile.role = 'owner'
        profile.save()
        messages.info(request, "Your account role has been updated to Property Owner.")

    if request.method == 'POST':
        form = PropertyForm(request.POST)
        files = request.FILES.getlist('images')
        image_errors = _validate_images(files)

        if form.is_valid() and not image_errors:
            property_obj = form.save(commit=False)
            property_obj.owner = request.user
            property_obj.status = 'pending'
            property_obj.is_approved = False
            property_obj.save()
            form.save_m2m()

            # Process uploaded images
            for idx, f in enumerate(files):
                PropertyImage.objects.create(
                    property=property_obj,
                    image=f,
                    is_primary=(idx == 0)
                )

            messages.success(request, f"Property '{property_obj.name}' submitted successfully! It will appear publicly after Admin approval.")
            return redirect('my_listings')
        else:
            for error in image_errors:
                form.add_error(None, error)
            messages.error(request, "Please fix the validation errors below.")
    else:
        form = PropertyForm()

    return render(request, 'properties/add_edit.html', {
        'form': form,
        'title': 'Add New PG / Room Listing',
        'is_edit': False,
    })


@login_required
def edit_property_view(request, pk):
    property_obj = get_object_or_404(Property, pk=pk)

    if property_obj.owner != request.user and not request.user.is_staff:
        messages.error(request, "You are not authorized to edit this listing.")
        return redirect('my_listings')

    if request.method == 'POST':
        form = PropertyForm(request.POST, instance=property_obj)
        files = request.FILES.getlist('images')
        image_errors = _validate_images(files)

        if form.is_valid() and not image_errors:
            prop = form.save(commit=False)
            if not request.user.is_staff and property_obj.status == 'approved':
                prop.status = 'pending'
                prop.is_approved = False
                prop.rejection_reason = ''
            prop.save()
            form.save_m2m()

            if files:
                for idx, f in enumerate(files):
                    PropertyImage.objects.create(
                        property=prop,
                        image=f,
                        is_primary=(idx == 0 and not prop.images.filter(is_primary=True).exists())
                    )

            messages.success(request, f"Property '{prop.name}' updated successfully.")
            return redirect('my_listings')
        else:
            for error in image_errors:
                form.add_error(None, error)
            messages.error(request, "Error updating property.")
    else:
        form = PropertyForm(instance=property_obj)

    return render(request, 'properties/add_edit.html', {
        'form': form,
        'property': property_obj,
        'title': f'Edit Property: {property_obj.name}',
        'is_edit': True,
    })


@login_required
def delete_property_view(request, pk):
    property_obj = get_object_or_404(Property, pk=pk)

    if property_obj.owner != request.user and not request.user.is_staff:
        messages.error(request, "You are not authorized to delete this listing.")
        return redirect('my_listings')

    if request.method == 'POST':
        name = property_obj.name
        property_obj.delete()
        messages.success(request, f"Property '{name}' has been deleted.")
        return redirect('my_listings')

    return render(request, 'properties/confirm_delete.html', {'property': property_obj})


@login_required
def my_listings_view(request):
    properties = Property.objects.filter(owner=request.user).select_related('city', 'district').prefetch_related('images')
    return render(request, 'properties/my_listings.html', {'properties': properties})


@login_required
def owner_dashboard_view(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    if not profile.is_owner() and not request.user.is_staff:
        messages.warning(request, "Owner dashboard is restricted to property owners.")
        return redirect('home')

    user_properties = Property.objects.filter(owner=request.user)
    total_listings = user_properties.count()
    approved_count = user_properties.filter(status='approved').count()
    pending_count = user_properties.filter(status='pending').count()
    total_available_rooms = sum(p.available_rooms for p in user_properties)

    inquiries = Inquiry.objects.filter(owner=request.user).select_related('property', 'user')
    visits = VisitRequest.objects.filter(property__owner=request.user).select_related('property', 'seeker')[:10]

    return render(request, 'properties/owner_dashboard.html', {
        'total_listings': total_listings,
        'approved_count': approved_count,
        'pending_count': pending_count,
        'total_available_rooms': total_available_rooms,
        'inquiries': inquiries,
        'visits': visits,
        'recent_properties': user_properties[:5],
    })


@login_required
def toggle_favorite_view(request, pk):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST method required'}, status=405)

    property_obj = get_object_or_404(Property, pk=pk)
    fav, created = Favorite.objects.get_or_create(user=request.user, property=property_obj)

    if not created:
        fav.delete()
        return JsonResponse({'status': 'removed'})
    return JsonResponse({'status': 'added'})


@login_required
def favorites_view(request):
    favorites = Favorite.objects.filter(user=request.user).select_related('property', 'property__city').prefetch_related('property__images')
    return render(request, 'properties/favorites.html', {'favorites': favorites})


def compare_view(request):
    raw_ids = request.GET.get('ids', '')
    property_ids = [value for value in raw_ids.split(',') if value.isdigit()][:3]
    properties = Property.objects.filter(id__in=property_ids, status='approved', is_approved=True).select_related('city', 'district').prefetch_related('amenities')
    return render(request, 'properties/compare.html', {'properties': properties})


def send_inquiry_view(request, pk):
    if not request.user.is_authenticated:
        return redirect(f"/login/?next=/rooms/{pk}/")
    if request.method != 'POST':
        return redirect('property_detail', pk=pk)

    property_obj = get_object_or_404(Property, pk=pk)
    form = InquiryForm(request.POST)

    if form.is_valid():
        inquiry = form.save(commit=False)
        inquiry.property = property_obj
        inquiry.owner = property_obj.owner
        if request.user.is_authenticated:
            inquiry.user = request.user
        inquiry.save()
        notify_user(
            user=property_obj.owner,
            title='New property inquiry',
            message=f'{request.user.get_full_name() or request.user.username} sent an inquiry about {property_obj.name}.',
        )

        messages.success(request, f"Your inquiry has been sent to the property owner ({property_obj.owner.first_name or 'Owner'}).")
    else:
        messages.error(request, "Please enter a valid phone number and message.")

    return redirect('property_detail', pk=pk)


@login_required
def create_review_view(request, pk):
    property_obj = get_object_or_404(Property, pk=pk, status='approved', is_approved=True)
    if request.method != 'POST':
        return redirect('property_detail', pk=pk)
    form = ReviewForm(request.POST)
    if Review.objects.filter(property=property_obj, user=request.user).exists():
        messages.error(request, 'You have already reviewed this property.')
    elif form.is_valid():
        review = form.save(commit=False)
        review.property = property_obj
        review.user = request.user
        eligible_stay = VerifiedStay.objects.filter(property=property_obj, guest=request.user, status='verified').first()
        if eligible_stay:
            review.verified_stay = eligible_stay
        review.save()
        messages.success(request, 'Your review was submitted.')
    else:
        messages.error(request, 'Please provide a rating and review.')
    return redirect('property_detail', pk=pk)


@login_required
def edit_review_view(request, pk):
    review = get_object_or_404(Review, pk=pk, user=request.user)
    if request.method == 'POST':
        form = ReviewForm(request.POST, instance=review)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your review was updated.')
        else:
            messages.error(request, 'Please provide a valid rating and review.')
    return redirect('property_detail', pk=review.property_id)


@login_required
def delete_review_view(request, pk):
    review = get_object_or_404(Review, pk=pk, user=request.user)
    property_id = review.property_id
    if request.method == 'POST':
        review.delete()
        messages.success(request, 'Your review was deleted.')
    else:
        messages.error(request, 'Review deletion requires a POST request.')
    return redirect('property_detail', pk=property_id)


@login_required
def request_visit_view(request, pk):
    property_obj = get_object_or_404(Property, pk=pk, status='approved', is_approved=True, available_rooms__gt=0)
    if request.method != 'POST':
        return redirect('property_detail', pk=pk)
    form = VisitRequestForm(request.POST)
    if form.is_valid():
        visit = form.save(commit=False)
        visit.property = property_obj
        visit.seeker = request.user
        if VisitRequest.objects.filter(property=property_obj, seeker=request.user, requested_for=visit.requested_for, status__in=['pending', 'confirmed']).exists():
            messages.error(request, 'You already have a visit request for that time.')
        else:
            visit.save()
            notify_user(user=property_obj.owner, title='New visit request', message=f'A visit was requested for {property_obj.name}.')
            messages.success(request, 'Your visit request was sent to the owner.')
    else:
        messages.error(request, 'Please choose a valid future date and time.')
    return redirect('property_detail', pk=pk)


@login_required
def my_visits_view(request):
    visits = VisitRequest.objects.filter(seeker=request.user).select_related('property', 'property__city')
    return render(request, 'properties/visits.html', {'visits': visits, 'title': 'My Visit Requests'})


@login_required
def update_visit_view(request, pk, status):
    visit = get_object_or_404(VisitRequest.objects.select_related('property', 'seeker'), pk=pk)
    if request.user != visit.property.owner and request.user != visit.seeker:
        messages.error(request, 'You are not authorized to update this visit.')
    elif request.method != 'POST':
        messages.error(request, 'Visit updates require POST.')
    elif request.user == visit.seeker and status != 'cancelled':
        messages.error(request, 'Seekers can only cancel their own visit requests.')
    elif status not in dict(VisitRequest.STATUS_CHOICES):
        messages.error(request, 'Invalid visit status.')
    else:
        visit.status = status
        visit.save(update_fields=['status', 'updated_at'])
        recipient = visit.seeker if request.user == visit.property.owner else visit.property.owner
        notify_user(user=recipient, title='Visit request updated', message=f'Visit for {visit.property.name} is now {visit.get_status_display().lower()}.')
        messages.success(request, 'Visit request updated.')
    return redirect('owner_dashboard' if request.user == visit.property.owner else 'my_visits')


@login_required
def notifications_view(request):
    notifications = request.user.notifications.all()
    notifications.filter(is_read=False).update(is_read=True)
    return render(request, 'accounts/notifications.html', {'notifications': notifications})
