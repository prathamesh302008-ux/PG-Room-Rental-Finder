
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404

from apps.bookings.models import Booking
from apps.properties.models import Property
from .models import Review
from .forms import ReviewForm


@login_required
def add_review(request, property_id):
    if request.user.role != "TENANT":
        messages.error(request, "Only customers can submit reviews.")
        return redirect("properties:list")

    property_obj = get_object_or_404(
        Property,
        pk=property_id,
        approval_status="APPROVED"
    )

    has_completed_booking = Booking.objects.filter(
        tenant=request.user,
        property=property_obj,
        status="COMPLETED"
    ).exists()

    if not has_completed_booking:
        messages.error(
            request,
            "You can review only after completing a booking."
        )
        return redirect("properties:detail", slug=property_obj.slug)

    if Review.objects.filter(
        tenant=request.user,
        property=property_obj
    ).exists():
        messages.error(request, "You have already reviewed this property.")
        return redirect("properties:detail", slug=property_obj.slug)

    if request.method == "POST":
        form = ReviewForm(request.POST)

        if form.is_valid():
            review = form.save(commit=False)
            review.tenant = request.user
            review.property = property_obj
            review.is_approved = False
            review.save()

            messages.success(
                request,
                "Review submitted. It will appear after admin approval."
            )
            return redirect("properties:detail", slug=property_obj.slug)
    else:
        form = ReviewForm()

    return render(
        request,
        "reviews/add_review.html",
        {
            "form": form,
            "property": property_obj
        }
    )


def property_reviews(request, property_id):
    property_obj = get_object_or_404(
        Property,
        pk=property_id,
        approval_status="APPROVED"
    )

    reviews = Review.objects.filter(
        property=property_obj,
        is_approved=True
    ).select_related("tenant")

    return render(
        request,
        "reviews/property_reviews.html",
        {
            "property": property_obj,
            "reviews": reviews
        }
    )
