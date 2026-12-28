from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounting.models import Expense
from apps.core import csv_tools, modules
from apps.core.pagination import keep_filters, paginate

from .forms import PurchaseLineFormSet, PurchaseOrderForm, ReceiveForm, SupplierForm
from .models import PurchaseOrder, Receipt, Supplier
from .services import PurchaseRefused, close_order, place_order, receive_goods, undo_receipt


# ---- Suppliers -------------------------------------------------------------

@login_required
@permission_required("purchasing.view_supplier", raise_exception=True)
def supplier_list(request):
    suppliers = Supplier.objects.order_by("name")
    q = request.GET.get("q", "").strip()
    if q:
        suppliers = suppliers.filter(Q(name__icontains=q) | Q(contact_name__icontains=q) | Q(email__icontains=q))
    page = paginate(request, suppliers)
    return render(request, "purchasing/supplier_list.html", {
        "suppliers": page, "page": page, "filters": keep_filters(request), "q": q,
    })


def edit_supplier(request, supplier, title):
    form = SupplierForm(request.POST or None, instance=supplier)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Supplier saved.")
        return redirect("purchasing:supplier_list")
    return render(request, "purchasing/form.html", {
        "form": form, "title": title, "cancel_url": reverse("purchasing:supplier_list"),
    })


@login_required
@permission_required("purchasing.add_supplier", raise_exception=True)
def supplier_create(request):
    return edit_supplier(request, None, "Add supplier")


@login_required
@permission_required("purchasing.change_supplier", raise_exception=True)
def supplier_edit(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    return edit_supplier(request, supplier, f"Edit {supplier.name}")


# ---- Orders ----------------------------------------------------------------

@login_required
@permission_required("purchasing.view_purchaseorder", raise_exception=True)
def order_list(request):
    orders = PurchaseOrder.objects.select_related("supplier").prefetch_related("lines")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if q:
        orders = orders.filter(Q(number__icontains=q) | Q(supplier__name__icontains=q))
    if status in PurchaseOrder.Status.values:
        orders = orders.filter(status=status)
    elif status == "late":
        orders = orders.filter(status__in=PurchaseOrder.WAITING, expected_date__lt=timezone.localdate())
    if request.GET.get("export") == "csv":
        return csv_tools.export("purchase-orders", [
            ("number", lambda o: o.number), ("supplier", lambda o: o.supplier.name), ("status", lambda o: o.status),
            ("ordered", lambda o: o.order_date), ("expected", lambda o: o.expected_date), ("total", lambda o: o.total),
        ], orders)
    page = paginate(request, orders)
    return render(request, "purchasing/order_list.html", {
        "orders": page, "page": page, "filters": keep_filters(request),
        "statuses": [*PurchaseOrder.Status.choices, ("late", "Late")], "q": q, "status": status,
    })


def get_order(pk):
    return get_object_or_404(
        PurchaseOrder.objects.select_related("supplier", "created_by", "closed_by")
        .prefetch_related("lines__receipt_lines__receipt"), pk=pk,
    )


def render_order(request, order, receive_form=None):
    can_change = request.user.has_perm("purchasing.change_purchaseorder")
    accounting = modules.is_on("accounting")
    can_receive = order.is_waiting and request.user.has_perm("purchasing.add_receipt")
    return render(request, "purchasing/order_detail.html", {
        "order": order,
        "lines": order.lines.all(),
        "receipts": order.receipts.select_related("received_by", "undone_by").prefetch_related("lines__line"),
        "expenses": order.expenses.exclude(status=Expense.Status.VOID)
        if accounting and request.user.has_perm("accounting.view_expense") else [],
        "can_bill": (
            accounting and request.user.has_perm("accounting.add_expense")
            and order.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.CANCELLED)
        ),
        "can_edit": can_change and order.is_editable,
        "can_close": can_change and (order.is_editable or order.is_waiting),
        "receive_form": (receive_form or ReceiveForm(order=order)) if can_receive else None,
        "can_undo": order.status != PurchaseOrder.Status.CLOSED and request.user.has_perm("purchasing.undo_receipt"),
    })


@login_required
@permission_required("purchasing.view_purchaseorder", raise_exception=True)
def order_detail(request, pk):
    return render_order(request, get_order(pk))


def edit_order(request, order, title, cancel_url):
    form = PurchaseOrderForm(request.POST or None, instance=order)
    formset = PurchaseLineFormSet(request.POST or None, instance=order)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        order = form.save(commit=False)
        if order.pk is None:
            order.created_by = request.user
        order.save()
        formset.instance = order
        formset.save()
        messages.success(request, f"{order.number} saved.")
        return redirect("purchasing:order_detail", pk=order.pk)
    return render(request, "purchasing/order_form.html", {
        "form": form, "formset": formset, "title": title, "cancel_url": cancel_url,
    })


@login_required
@permission_required("purchasing.add_purchaseorder", raise_exception=True)
@transaction.atomic
def order_create(request):
    return edit_order(request, PurchaseOrder(), "New purchase order", reverse("purchasing:order_list"))


@login_required
@permission_required("purchasing.change_purchaseorder", raise_exception=True)
@transaction.atomic
def order_edit(request, pk):
    # Locked while saving, so nobody can send the order while its lines are changing.
    order = get_object_or_404(PurchaseOrder.objects.select_for_update(), pk=pk)
    if not order.is_editable:
        messages.error(request, "Only a draft can be edited.")
        return redirect("purchasing:order_detail", pk=order.pk)
    return edit_order(request, order, f"Edit {order.number}", reverse("purchasing:order_detail", args=[order.pk]))


@login_required
@permission_required("purchasing.change_purchaseorder", raise_exception=True)
@require_POST
def order_place(request, pk):
    order = get_order(pk)
    try:
        place_order(order)
    except PurchaseRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, f"{order.number} is now ordered. Print it or save it as PDF to send it to the supplier.")
    return redirect("purchasing:order_detail", pk=order.pk)


@login_required
@permission_required("purchasing.add_receipt", raise_exception=True)
@require_POST
def order_receive(request, pk):
    order = get_order(pk)
    form = ReceiveForm(request.POST, order=order)
    if form.is_valid():
        try:
            receive_goods(order, form.quantities(), received_by=request.user, reference=form.cleaned_data["reference"])
        except PurchaseRefused as refused:
            if not order.is_waiting:  # the form is gone, so say it at the top
                messages.error(request, str(refused))
            form.add_error(None, str(refused))
        else:
            messages.success(request, "Goods received.")
            return redirect("purchasing:order_detail", pk=order.pk)
    return render_order(request, order, receive_form=form)


@login_required
@permission_required("purchasing.undo_receipt", raise_exception=True)
@require_POST
def receipt_undo(request, pk):
    receipt = get_object_or_404(Receipt.objects.select_related("order"), pk=pk)
    try:
        undo_receipt(receipt, undone_by=request.user, reason=request.POST.get("reason", ""))
    except PurchaseRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, "Delivery undone. The order is waiting for these goods again.")
    return redirect("purchasing:order_detail", pk=receipt.order_id)


@login_required
@permission_required("purchasing.change_purchaseorder", raise_exception=True)
@require_POST
def order_close(request, pk):
    order = get_order(pk)
    try:
        order = close_order(order, closed_by=request.user, reason=request.POST.get("reason", ""))
    except PurchaseRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, f"{order.number} is now {order.get_status_display().lower()}.")
    return redirect("purchasing:order_detail", pk=order.pk)
