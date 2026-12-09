
import uuid
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .models import Favorite, Property, PropertyImage
from .forms import (
    MAX_PROPERTY_IMAGES,
    PropertyForm,
    PropertyImageForm,
    PropertyImagesForm,
)


def property_list(request):
    properties = Property.objects.filter(
        approval_status="APPROVED",
        is_available=True,
        available_beds__gt=0
    ).annotate(
        review_average=Avg(
            "reviews__rating",
            filter=Q(reviews__is_approved=True),
        ),
        review_count=Count(
            "reviews",
            filter=Q(reviews__is_approved=True),
            distinct=True,
        ),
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
            | Q(district__icontains=location)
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
        is_available=True,
        available_beds__gt=0,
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
    ).exclude(pk=property_obj.pk).prefetch_related("images")[:4]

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
        property__is_available=True,
        property__available_beds__gt=0,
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
        is_available=True,
        available_beds__gt=0,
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
        messages.error(request, "Only property owners can add properties.")
        return redirect("properties:list")

    if not request.user.is_email_verified:
        messages.info(request, "Verify your email before submitting a property.")
        return redirect("accounts:verification_pending")

    if not hasattr(request.user, "owner_profile"):
        messages.error(request, "Please complete your owner profile first.")
        return redirect("owners:profile")

    if not request.user.owner_profile.is_verified:
        messages.error(request, "Your owner account is not verified yet.")
        return redirect("owners:dashboard")

    if request.method == "POST":
        form = PropertyForm(request.POST)
        image_form = PropertyImagesForm(request.POST, request.FILES)

        form_valid = form.is_valid()
        image_form_valid = image_form.is_valid()
        if form_valid and image_form_valid:
            images = image_form.cleaned_data["images"]
            if not images:
                image_form.add_error(
                    "images",
                    "Upload a main cover photo before submitting the listing.",
                )
            else:
                primary_value = request.POST.get("primary_image", "new-0")
                if not primary_value.startswith("new-"):
                    image_form.add_error(
                        None,
                        "Choose one of the new photos as the main cover.",
                    )
                else:
                    try:
                        primary_index = int(primary_value[4:])
                    except ValueError:
                        primary_index = -1
                    if not 0 <= primary_index < len(images):
                        image_form.add_error(
                            None,
                            "Choose a valid photo for the main cover.",
                        )

                if not image_form.errors:
                    with transaction.atomic():
                        property_obj = form.save(commit=False)
                        property_obj.owner = request.user
                        base_slug = slugify(property_obj.title) or "property"
                        property_obj.slug = (
                            f"{base_slug}-{uuid.uuid4().hex[:8]}"
                        )
                        property_obj.approval_status = "PENDING"
                        property_obj.save()

                        for index, uploaded_image in enumerate(images):
                            PropertyImage.objects.create(
                                property=property_obj,
                                image=uploaded_image,
                                is_primary=(index == primary_index),
                                position=index,
                            )

                    messages.success(
                        request,
                        "Property and cover photo submitted. Waiting for admin approval.",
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
            "media_storage_warning": settings.CLOUDINARY_STORAGE_WARNING,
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
        with transaction.atomic():
            property_obj = get_object_or_404(
                Property.objects.select_for_update(),
                pk=pk,
                owner=request.user,
            )
            form = PropertyForm(request.POST, instance=property_obj)
            image_form = PropertyImagesForm(
                request.POST,
                request.FILES,
            )
            form_valid = form.is_valid()
            image_form_valid = image_form.is_valid()
            if form_valid and image_form_valid:
                images = list(
                    property_obj.images.select_for_update().all()
                )
                image_ids = {image.pk for image in images}
                try:
                    delete_ids = {
                        int(value)
                        for value in request.POST.getlist("remove_image")
                    }
                except ValueError:
                    delete_ids = set()
                    image_form.add_error(
                        None,
                        "The selected photo removal request is invalid.",
                    )

                if delete_ids - image_ids:
                    image_form.add_error(
                        None,
                        "A selected photo does not belong to this property.",
                    )

                remaining = [
                    image for image in images if image.pk not in delete_ids
                ]
                new_images = image_form.cleaned_data["images"]
                if len(remaining) + len(new_images) > MAX_PROPERTY_IMAGES:
                    image_form.add_error(
                        "images",
                        f"A property can have no more than {MAX_PROPERTY_IMAGES} photos.",
                    )
                if not remaining and not new_images:
                    image_form.add_error(
                        "images",
                        "Keep or upload a main cover photo.",
                    )

                positions = {}
                for index, image in enumerate(images):
                    if image.pk in delete_ids:
                        continue
                    raw_position = request.POST.get(
                        f"position_{image.pk}",
                        str(index),
                    )
                    try:
                        position = int(raw_position)
                    except ValueError:
                        image_form.add_error(
                            None,
                            "Photo order must use whole numbers.",
                        )
                        continue
                    if position < 0 or position >= MAX_PROPERTY_IMAGES:
                        image_form.add_error(
                            None,
                            f"Photo order must be between 0 and {MAX_PROPERTY_IMAGES - 1}.",
                        )
                    positions[image.pk] = position
                if len(set(positions.values())) != len(positions):
                    image_form.add_error(
                        None,
                        "Each retained photo must have a different order number.",
                    )

                primary_value = request.POST.get("primary_image", "")
                primary_existing_id = None
                primary_new_index = None
                if primary_value.startswith("new-"):
                    try:
                        primary_new_index = int(primary_value[4:])
                    except ValueError:
                        primary_new_index = -1
                    if not 0 <= primary_new_index < len(new_images):
                        image_form.add_error(
                            None,
                            "Choose a valid photo for the cover.",
                        )
                elif primary_value:
                    try:
                        primary_existing_id = int(primary_value)
                    except ValueError:
                        primary_existing_id = -1
                    if (
                        primary_existing_id not in image_ids
                        or primary_existing_id in delete_ids
                    ):
                        image_form.add_error(
                            None,
                            "The cover photo must be one of the retained photos.",
                        )
                elif remaining:
                    current_primary = next(
                        (image for image in remaining if image.is_primary),
                        remaining[0],
                    )
                    primary_existing_id = current_primary.pk
                else:
                    primary_new_index = 0

                if not image_form.errors:
                    updated_property = form.save(commit=False)
                    updated_property.approval_status = "PENDING"
                    updated_property.save()

                    for image in images:
                        if image.pk in delete_ids:
                            stored_name = image.image.name
                            storage = image.image.storage
                            image.delete()
                            transaction.on_commit(
                                lambda storage=storage, name=stored_name: (
                                    storage.delete(name)
                                )
                            )

                    remaining.sort(
                        key=lambda image: (
                            positions[image.pk],
                            image.position,
                            image.pk,
                        )
                    )
                    property_obj.images.update(is_primary=False)
                    for index, image in enumerate(remaining):
                        image.position = index
                        image.is_primary = (
                            image.pk == primary_existing_id
                        )
                        image.save(
                            update_fields=["position", "is_primary"]
                        )

                    for index, uploaded_image in enumerate(new_images):
                        PropertyImage.objects.create(
                            property=property_obj,
                            image=uploaded_image,
                            is_primary=(index == primary_new_index),
                            position=len(remaining) + index,
                        )

                    messages.success(
                        request,
                        "Property photos saved and listing sent for re-approval.",
                    )
                    return redirect("owners:dashboard")
    else:
        form = PropertyForm(instance=property_obj)
        image_form = PropertyImagesForm()

    return render(
        request,
        "properties/edit_property.html",
        {
            "form": form,
            "image_form": image_form,
            "property": property_obj,
            "maps_api_key": settings.GOOGLE_MAPS_API_KEY,
            "media_storage_warning": settings.CLOUDINARY_STORAGE_WARNING,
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
            with transaction.atomic():
                property_obj = Property.objects.select_for_update().get(
                    pk=property_obj.pk,
                    owner=request.user,
                )
                existing_images = property_obj.images.select_for_update()
                if existing_images.count() >= MAX_PROPERTY_IMAGES:
                    form.add_error(
                        "image",
                        f"A property can have no more than {MAX_PROPERTY_IMAGES} photos.",
                    )
                else:
                    image = form.save(commit=False)
                    image.property = property_obj
                    image.position = existing_images.count()
                    make_primary = (
                        form.cleaned_data["is_primary"]
                        or not existing_images.filter(is_primary=True).exists()
                    )
                    if make_primary:
                        existing_images.update(is_primary=False)
                    image.is_primary = make_primary
                    image.save()
                    property_obj.approval_status = "PENDING"
                    property_obj.save(update_fields=["approval_status", "updated_at"])
                    messages.success(
                        request,
                        "Property photo uploaded. The listing is waiting for admin review.",
                    )
                    return redirect("properties:edit", pk=pk)

    else:
        form = PropertyImageForm()

    return render(
        request,
        "properties/upload_image.html",
        {
            "form": form,
            "property": property_obj,
            "media_storage_warning": settings.CLOUDINARY_STORAGE_WARNING,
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
        with transaction.atomic():
            property_obj = Property.objects.select_for_update().get(
                pk=property_obj.pk,
                owner=request.user,
            )
            image = get_object_or_404(
                PropertyImage.objects.select_for_update(),
                pk=image_id,
                property=property_obj,
            )
            was_primary = image.is_primary
            old_image_name = image.image.name
            form = PropertyImageForm(
                request.POST,
                request.FILES,
                instance=image,
            )
            if form.is_valid():
                updated_image = form.save(commit=False)
                make_primary = form.cleaned_data["is_primary"]
                if make_primary:
                    property_obj.images.update(is_primary=False)
                updated_image.is_primary = make_primary
                updated_image.save()
                property_obj.approval_status = "PENDING"
                property_obj.save(update_fields=["approval_status", "updated_at"])

                if (
                    was_primary
                    and not make_primary
                    and not property_obj.images.filter(is_primary=True).exists()
                ):
                    replacement = property_obj.images.exclude(
                        pk=image.pk
                    ).order_by("position", "uploaded_at").first()
                    if replacement:
                        replacement.is_primary = True
                        replacement.save(update_fields=["is_primary"])
                    else:
                        image.is_primary = True
                        image.save(update_fields=["is_primary"])

                if old_image_name != updated_image.image.name:
                    storage = image.image.storage
                    transaction.on_commit(
                        lambda storage=storage, name=old_image_name: (
                            storage.delete(name)
                        )
                    )
                messages.success(
                    request,
                    "Property photo updated. The listing is waiting for admin review.",
                )
                return redirect("properties:edit", pk=property_obj.pk)
    else:
        form = PropertyImageForm(instance=image)
    return render(
        request,
        "properties/edit_image.html",
        {
            "property": property_obj,
            "image": image,
            "form": form,
            "media_storage_warning": settings.CLOUDINARY_STORAGE_WARNING,
        },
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
    with transaction.atomic():
        property_obj = Property.objects.select_for_update().get(
            pk=property_obj.pk,
            owner=request.user,
        )
        image = get_object_or_404(
            PropertyImage.objects.select_for_update(),
            pk=image_id,
            property=property_obj,
        )
        if property_obj.images.count() <= 1:
            messages.error(
                request,
                "A property must keep at least one main cover photo.",
            )
            return redirect("properties:edit", pk=property_obj.pk)

        was_primary = image.is_primary
        stored_name = image.image.name
        storage = image.image.storage
        image.delete()
        if was_primary:
            replacement = property_obj.images.order_by(
                "position",
                "uploaded_at",
            ).first()
            if replacement:
                replacement.is_primary = True
                replacement.save(update_fields=["is_primary"])
        property_obj.approval_status = "PENDING"
        property_obj.save(update_fields=["approval_status", "updated_at"])
        transaction.on_commit(
            lambda storage=storage, name=stored_name: storage.delete(name)
        )
    messages.success(
        request,
        "Property photo deleted. The listing is waiting for admin review.",
    )
    return redirect("properties:edit", pk=property_obj.pk)
