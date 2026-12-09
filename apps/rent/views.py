from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.payments.models import Payment

from .forms import OfflineRentConfirmationForm
from .models import RentInvoice
from .services import RentOperationError, confirm_offline_rent_payment


@login_required
def customer_invoices(request):
    if request.user.role != "TENANT":
        messages.error(request, "Monthly rent invoices are available to Customers.")
        return redirect("accounts:dashboard")
    invoices = RentInvoice.objects.filter(
        booking__tenant=request.user
    ).select_related("booking__property").prefetch_related("payments__refunds")
    today = timezone.localdate()
    totals = {
        "unpaid": invoices.filter(status=RentInvoice.Status.UNPAID).aggregate(
            total=Sum("amount")
        )["total"] or 0,
        "overdue": invoices.filter(
            status=RentInvoice.Status.UNPAID,
            due_date__lt=today,
        ).aggregate(total=Sum("amount"))["total"] or 0,
        "paid": invoices.filter(status=RentInvoice.Status.PAID).aggregate(
            total=Sum("amount")
        )["total"] or 0,
    }
    return render(
        request,
        "rent/customer_invoices.html",
        {
            "invoices": Paginator(invoices, 20).get_page(
                request.GET.get("page")
            ),
            "totals": totals,
        },
    )


@login_required
def owner_invoices(request):
    if request.user.role != "OWNER":
        messages.error(request, "Only property Owners can manage rent invoices.")
        return redirect("accounts:dashboard")
    invoices = RentInvoice.objects.filter(
        booking__property__owner=request.user
    ).select_related(
        "booking__property",
        "booking__tenant",
        "offline_confirmed_by",
    ).prefetch_related("payments__refunds")
    today = timezone.localdate()
    totals = {
        "unpaid": invoices.filter(status=RentInvoice.Status.UNPAID).aggregate(
            total=Sum("amount")
        )["total"] or 0,
        "overdue": invoices.filter(
            status=RentInvoice.Status.UNPAID,
            due_date__lt=today,
        ).aggregate(total=Sum("amount"))["total"] or 0,
        "paid": invoices.filter(status=RentInvoice.Status.PAID).aggregate(
            total=Sum("amount")
        )["total"] or 0,
    }
    return render(
        request,
        "rent/owner_invoices.html",
        {
            "invoices": Paginator(invoices, 25).get_page(
                request.GET.get("page")
            ),
            "totals": totals,
            "form": OfflineRentConfirmationForm(),
        },
    )


@login_required
@require_POST
def confirm_offline_payment(request, invoice_id):
    if request.user.role != "OWNER":
        messages.error(request, "Only the property's Owner can confirm rent.")
        return redirect("accounts:dashboard")
    invoice = get_object_or_404(
        RentInvoice.objects.filter(
            booking__property__owner=request.user
        ).select_related("booking__property"),
        pk=invoice_id,
    )
    form = OfflineRentConfirmationForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid payment reference and notes.")
        return redirect("rent:owner")
    pending_online_payment = Payment.objects.filter(
        rent_invoice=invoice,
        status="PENDING",
    ).exclude(gateway_order_id="").exists()
    try:
        confirm_offline_rent_payment(
            invoice.pk,
            request.user,
            reference=form.cleaned_data["reference"],
            notes=form.cleaned_data["notes"],
        )
    except RentOperationError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            "The offline rent payment has been recorded.",
        )
        if pending_online_payment:
            messages.warning(
                request,
                "A Razorpay order is still pending. Any later captured "
                "online payment will be refunded automatically.",
            )
    return redirect("rent:owner")


@login_required
def admin_invoices(request):
    if not request.user.is_staff:
        messages.error(request, "You do not have permission to monitor rent.")
        return redirect("accounts:dashboard")
    invoices = RentInvoice.objects.select_related(
        "booking__property",
        "booking__tenant",
        "offline_confirmed_by",
    ).prefetch_related("payments__refunds")
    status_filter = request.GET.get("status", "")
    valid_statuses = {value for value, _ in RentInvoice.Status.choices}
    if status_filter in valid_statuses:
        invoices = invoices.filter(status=status_filter)
    elif status_filter == "OVERDUE":
        invoices = invoices.filter(
            status=RentInvoice.Status.UNPAID,
            due_date__lt=timezone.localdate(),
        )
    query = request.GET.get("q", "").strip()
    if query:
        invoices = invoices.filter(
            Q(booking__tenant__username__icontains=query)
            | Q(booking__property__title__icontains=query)
            | Q(offline_reference__icontains=query)
        )
    counts = {
        "total": RentInvoice.objects.count(),
        "unpaid": RentInvoice.objects.filter(
            status=RentInvoice.Status.UNPAID
        ).count(),
        "overdue": RentInvoice.objects.filter(
            status=RentInvoice.Status.UNPAID,
            due_date__lt=timezone.localdate(),
        ).count(),
        "paid": RentInvoice.objects.filter(
            status=RentInvoice.Status.PAID
        ).count(),
        "unpaid_amount": RentInvoice.objects.filter(
            status=RentInvoice.Status.UNPAID
        ).aggregate(total=Sum("amount"))["total"] or 0,
        "paid_amount": RentInvoice.objects.filter(
            status=RentInvoice.Status.PAID
        ).aggregate(total=Sum("amount"))["total"] or 0,
    }
    return render(
        request,
        "rent/admin_invoices.html",
        {
            "invoices": Paginator(invoices, 50).get_page(
                request.GET.get("page")
            ),
            "counts": counts,
            "status_filter": status_filter,
            "query": query,
            "statuses": RentInvoice.Status.choices,
        },
    )
