
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404

from .models import SubscriptionPlan, OwnerSubscription
from apps.payments.services import activate_subscription


@login_required
def plan_list(request):
    plans = SubscriptionPlan.objects.filter(is_active=True)

    return render(
        request,
        "subscriptions/plan_list.html",
        {"plans": plans}
    )


@login_required
def my_subscription(request):
    if request.user.role != "OWNER":
        messages.error(request, "Only owners can view subscriptions.")
        return redirect("accounts:dashboard")

    subscriptions = OwnerSubscription.objects.filter(
        owner=request.user
    ).select_related("plan").prefetch_related("payments")

    return render(
        request,
        "subscriptions/my_subscription.html",
        {"subscriptions": subscriptions}
    )


@login_required
def subscribe(request, plan_id):
    if request.user.role != "OWNER" or not getattr(
        getattr(request.user, "owner_profile", None),
        "is_verified",
        False,
    ):
        messages.error(request, "Only owners can subscribe.")
        return redirect("accounts:dashboard")

    plan = get_object_or_404(
        SubscriptionPlan,
        pk=plan_id,
        is_active=True
    )

    if request.method == "POST":
        with transaction.atomic():
            subscription, _ = OwnerSubscription.objects.get_or_create(
                owner=request.user,
                plan=plan,
                status="PENDING",
            )
            if plan.price == 0:
                activate_subscription(subscription)
                messages.success(request, "Your listing plan is now active.")
            else:
                messages.info(
                    request,
                    "Complete payment to activate this listing plan.",
                )

        return redirect("subscriptions:my_subscription")

    return render(
        request,
        "subscriptions/confirm_subscription.html",
        {"plan": plan}
    )
