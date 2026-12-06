
import uuid
import math
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.db.models import Avg, Count
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .models import Favorite, Property, PropertyImage
from .forms import (
    PropertyForm,
    PropertyImageForm,
    PropertyImagesForm,
)


def property_list(request):
    properties = Property.objects.filter(
        approval_status="APPROVED",
        is_available=True,
        available_beds__gt=0
    ).prefetch_related("images")

    city = request.GET.get("city", "").strip()
    location = request.GET.get("location", "").strip()
    property_type = request.GET.get("type", "").strip()
    min_rent = request.GET.get("min_rent", "").strip()
    max_rent = request.GET.get("max_rent", "").strip()
    available_beds = request.GET.get("beds", "").strip()
    food = request.GET.get("food", "").strip()
    gender = request.GET.get("gender", "").strip().upper()
    sort = request.GET.get("sort", "latest")

    if city:
        properties = properties.filter(city__icontains=city)

    if location:
        properties = properties.filter(
            Q(address__icontains=location)
            | Q(city__icontains=location)
            | Q(pincode__icontains=location)
        )

    valid_types = {choice[0] for choice in Property.PROPERTY_TYPES}
    if property_type in valid_types:
        properties = properties.filter(property_type=property_type)
    elif property_type:
        messages.warning(request, "Select a valid PG category.")

    valid_genders = {choice[0] for choice in Property.GENDER_CHOICES}
    if gender in valid_genders:
        properties = properties.filter(gender=gender)
    elif gender:
        messages.warning(request, "Select a valid property preference.")

    for key, value, lookup in (
        ("Minimum rent", min_rent, "monthly_rent__gte"),
        ("Maximum rent", max_rent, "monthly_rent__lte"),
    ):
        if value:
            try:
                rent = Decimal(value)
                if not rent.is_finite() or rent < 0:
                    raise InvalidOperation
                properties = properties.filter(**{lookup: rent})
            except (InvalidOperation, ValueError):
                messages.warning(request, f"{key} must be a valid non-negative amount.")

    if available_beds:
        try:
            beds = int(available_beds)
            if beds < 1:
                raise ValueError
            properties = properties.filter(available_beds__gte=beds)
        except ValueError:
            messages.warning(request, "Available beds must be a positive whole number.")

    if food in {"yes", "no"}:
        properties = properties.filter(has_food=(food == "yes"))

    facility_fields = {
        "wifi": "has_wifi",
        "ac": "has_ac",
        "parking": "has_parking",
        "washing_machine": "has_washing_machine",
        "cctv": "has_cctv",
        "power_backup": "has_power_backup",
    }
    selected_facilities = [
        facility
        for facility in request.GET.getlist("facility")
        if facility in facility_fields
    ]
    for facility in selected_facilities:
        properties = properties.filter(**{facility_fields[facility]: True})

    near_lat = request.GET.get("near_lat", "").strip()
    near_lng = request.GET.get("near_lng", "").strip()
    radius = request.GET.get("radius_km", "10").strip()
    if near_lat or near_lng:
        try:
            latitude = float(near_lat)
            longitude = float(near_lng)
            radius_km = float(radius)
            if not (
                15.5 <= latitude <= 22.2
                and 72.5 <= longitude <= 80.9
                and 1 <= radius_km <= 100
            ):
                raise ValueError
        except ValueError:
            messages.warning(
                request,
                "Choose a valid Maharashtra map location and radius (1–100 km).",
            )
        else:
            latitude_delta = radius_km / 111
            longitude_delta = radius_km / max(
                111 * abs(math.cos(math.radians(latitude))),
                1,
            )
            properties = properties.filter(
                latitude__gte=latitude - latitude_delta,
                latitude__lte=latitude + latitude_delta,
                longitude__gte=longitude - longitude_delta,
                longitude__lte=longitude + longitude_delta,
            )

    if sort == "rent_asc":
        properties = properties.order_by("monthly_rent", "-created_at")
    elif sort == "rent_desc":
        properties = properties.order_by("-monthly_rent", "-created_at")
    else:
        properties = properties.order_by("-created_at")

    query_params = request.GET.copy()
    query_params.pop("page", None)
    page_obj = Paginator(properties, 12).get_page(request.GET.get("page"))
    map_properties = [
        {
            "title": item.title,
            "url": reverse("properties:detail", args=[item.slug]),
            "lat": float(item.latitude),
            "lng": float(item.longitude),
        }
        for item in page_obj.object_list
        if item.latitude is not None and item.longitude is not None
    ]

    return render(
        request,
        "properties/property_list.html",
        {
            "properties": page_obj.object_list,
            "page_obj": page_obj,
            "query_string": query_params.urlencode(),
            "property_categories": Property.PROPERTY_TYPES,
            "property_genders": Property.GENDER_CHOICES,
            "facility_options": (
                ("wifi", "Wi-Fi"),
                ("ac", "Air conditioning"),
                ("parking", "Parking"),
                ("washing_machine", "Washing machine"),
                ("cctv", "CCTV"),
                ("power_backup", "Power backup"),
            ),
            "selected_facilities": selected_facilities,
            "map_properties": map_properties,
            "maps_api_key": settings.GOOGLE_MAPS_API_KEY,
        }
    )


def property_detail(request, slug):
    property_obj = get_object_or_404(
        Property.objects.prefetch_related("images"),
        slug=slug,
        approval_status="APPROVED",
    )

    from apps.reviews.models import Review

    reviews = Review.objects.filter(
        property=property_obj,
        is_approved=True,
    ).select_related("tenant")[:5]
    rating_summary = Review.objects.filter(
        property=property_obj,
        is_approved=True,
    ).aggregate(average=Avg("rating"), count=Count("id"))
    similar_properties = Property.objects.filter(
        approval_status="APPROVED",
        is_available=True,
        available_beds__gt=0,
        city=property_obj.city,
    ).exclude(pk=property_obj.pk)[:4]

    return render(
        request,
        "properties/property_detail.html",
        {
            "property": property_obj,
            "token_amount": (
                settings.BOOKING_TOKEN_AMOUNT
                or property_obj.token_amount
            ),
            "reviews": reviews,
            "rating_average": rating_summary["average"],
            "review_count": rating_summary["count"],
            "similar_properties": similar_properties,
            "is_favorite": (
                request.user.is_authenticated
                and request.user.role == "TENANT"
                and Favorite.objects.filter(
                    user=request.user,
                    property=property_obj,
                ).exists()
            ),
            "maps_api_key": settings.GOOGLE_MAPS_API_KEY,
        }
    )


@login_required
def favorite_list(request):
    if request.user.role != "TENANT":
        messages.error(request, "Saved properties are available to customers.")
        return redirect("accounts:dashboard")
    favorites = Favorite.objects.filter(
        user=request.user,
        property__approval_status="APPROVED",
    ).select_related("property").prefetch_related("property__images")
    return render(request, "properties/favorites.html", {"favorites": favorites})


@login_required
@require_POST
def toggle_favorite(request, property_id):
    if request.user.role != "TENANT":
        messages.error(request, "Only customers can save properties.")
        return redirect("properties:list")

    property_obj = get_object_or_404(
        Property,
        pk=property_id,
        approval_status="APPROVED",
    )
    favorite, created = Favorite.objects.get_or_create(
        user=request.user,
        property=property_obj,
    )
    if created:
        messages.success(request, "Property added to your saved list.")
    else:
        favorite.delete()
        messages.success(request, "Property removed from your saved list.")
    return redirect("properties:detail", slug=property_obj.slug)


@login_required
def add_property(request):

    if request.user.role != "OWNER":
        messages.error(
            request,
            "Only property owners can add properties."
        )
        return redirect("properties:list")

    if not hasattr(request.user, "owner_profile"):
        messages.error(
            request,
            "Please complete your owner profile first."
        )
        return redirect("owners:profile")

    if not request.user.owner_profile.is_verified:
        messages.error(
            request,
            "Your owner account is not verified yet."
        )
        return redirect("owners:dashboard")

    if request.method == "POST":

        form = PropertyForm(request.POST)

        image_form = PropertyImagesForm(
            request.POST,
            request.FILES
        )

        if form.is_valid() and image_form.is_valid():

            property_obj = form.save(commit=False)

            property_obj.owner = request.user

            base_slug = slugify(property_obj.title) or "property"

            property_obj.slug = (
                f"{base_slug}-{uuid.uuid4().hex[:8]}"
            )

            property_obj.approval_status = "PENDING"

            property_obj.save()

            images = image_form.cleaned_data.get("images", [])

            for index, uploaded_image in enumerate(images):

                PropertyImage.objects.create(
                    property=property_obj,
                    image=uploaded_image,
                    is_primary=(index == 0),
                    position=index,
                )

            messages.success(
                request,
                "Property submitted successfully. "
                "Waiting for admin approval."
            )

            return redirect("owners:dashboard")

    else:

        form = PropertyForm()
        image_form = PropertyImagesForm()

    return render(
        request,
        "properties/add_property.html",
        {
            "form": form,
            "image_form": image_form,
            "maps_api_key": settings.GOOGLE_MAPS_API_KEY,
        }
    )


@login_required
def edit_property(request, pk):

    property_obj = get_object_or_404(
        Property,
        pk=pk,
        owner=request.user
    )

    if request.user.role != "OWNER":
        return redirect("properties:list")

    if request.method == "POST":

        form = PropertyForm(
            request.POST,
            instance=property_obj
        )

        if form.is_valid():

            updated_property = form.save(commit=False)

            updated_property.approval_status = "PENDING"

            updated_property.save()

            messages.success(
                request,
                "Property updated and sent for re-approval."
            )

            return redirect("owners:dashboard")

    else:

        form = PropertyForm(instance=property_obj)

    return render(
        request,
        "properties/edit_property.html",
        {
            "form": form,
            "property": property_obj,
            "maps_api_key": settings.GOOGLE_MAPS_API_KEY,
        }
    )


@login_required
def delete_property(request, pk):

    property_obj = get_object_or_404(
        Property,
        pk=pk,
        owner=request.user
    )

    if request.method == "POST":

        property_obj.delete()

        messages.success(
            request,
            "Property deleted successfully."
        )

        return redirect("owners:dashboard")

    return render(
        request,
        "properties/delete_property.html",
        {"property": property_obj}
    )


@login_required
def upload_property_image(request, pk):

    property_obj = get_object_or_404(
        Property,
        pk=pk,
        owner=request.user
    )
    if request.user.role != "OWNER":
        messages.error(request, "Only property owners can manage images.")
        return redirect("properties:list")

    if request.method == "POST":

        form = PropertyImageForm(
            request.POST,
            request.FILES
        )

        if form.is_valid():
            if PropertyImage.objects.filter(
                property=property_obj
            ).count() >= 8:
                form.add_error(
                    "image",
                    "A property can have no more than 8 photos.",
                )
            else:
                image = form.save(commit=False)
                image.property = property_obj
                image.position = (
                    PropertyImage.objects.filter(property=property_obj).count()
                )
                if image.is_primary:
                    PropertyImage.objects.filter(
                        property=property_obj,
                        is_primary=True,
                    ).update(is_primary=False)
                image.save()

                messages.success(
                    request,
                    "Property image uploaded successfully."
                )
                return redirect("properties:edit", pk=pk)

    else:

        form = PropertyImageForm()

    return render(
        request,
        "properties/upload_image.html",
        {
            "form": form,
            "property": property_obj
        }
    )


@login_required
def edit_property_image(request, pk, image_id):
    property_obj = get_object_or_404(
        Property,
        pk=pk,
        owner=request.user,
    )
    image = get_object_or_404(
        PropertyImage,
        pk=image_id,
        property=property_obj,
    )
    if request.user.role != "OWNER":
        messages.error(request, "Only property owners can manage images.")
        return redirect("properties:list")
    if request.method == "POST":
        form = PropertyImageForm(
            request.POST,
            request.FILES,
            instance=image,
        )
        if form.is_valid():
            old_image_name = image.image.name
            updated_image = form.save(commit=False)
            if updated_image.is_primary:
                PropertyImage.objects.filter(
                    property=property_obj,
                    is_primary=True,
                ).exclude(pk=image.pk).update(is_primary=False)
            updated_image.save()
            if old_image_name != updated_image.image.name:
                image.image.storage.delete(old_image_name)
            messages.success(request, "Property photo updated.")
            return redirect("properties:edit", pk=property_obj.pk)
    else:
        form = PropertyImageForm(instance=image)
    return render(
        request,
        "properties/edit_image.html",
        {"property": property_obj, "image": image, "form": form},
    )


@login_required
def delete_property_image(request, pk, image_id):
    if request.method != "POST":
        return redirect("properties:edit", pk=pk)
    property_obj = get_object_or_404(
        Property,
        pk=pk,
        owner=request.user,
    )
    image = get_object_or_404(
        PropertyImage,
        pk=image_id,
        property=property_obj,
    )
    if request.user.role != "OWNER":
        messages.error(request, "Only property owners can manage images.")
        return redirect("properties:list")
    was_primary = image.is_primary
    image.image.delete(save=False)
    image.delete()
    if was_primary:
        replacement = property_obj.images.order_by("position", "uploaded_at").first()
        if replacement:
            replacement.is_primary = True
            replacement.save(update_fields=["is_primary"])
    messages.success(request, "Property photo deleted.")
    return redirect("properties:edit", pk=property_obj.pk)
