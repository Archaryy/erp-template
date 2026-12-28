from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core import csv_tools
from apps.core.pagination import keep_filters, paginate

from .forms import CountForm, MinimumForm, MoveForm, StockItemForm
from .levels import low, with_levels
from .models import StockMovement
from .services import StockRefused, count_stock, move_stock, reverse_movement, start_counting, stop_counting


@login_required
@permission_required("stock.view_stockitem", raise_exception=True)
def item_list(request):
    items = with_levels().select_related("product")
    q = request.GET.get("q", "").strip()
    only_low = request.GET.get("low") == "1"
    if q:
        items = items.filter(Q(product__name__icontains=q) | Q(product__sku__icontains=q) | Q(product__category__icontains=q))
    if only_low:
        items = low(items)
    items = items.order_by("product__name", "pk")
    if request.GET.get("export") == "csv":
        return csv_tools.export("stock", [
            ("sku", lambda i: i.product.sku), ("name", lambda i: i.product.name), ("category", lambda i: i.product.category),
            ("in_stock", lambda i: i.level), ("unit", lambda i: i.product.unit), ("minimum", lambda i: i.minimum),
        ], items)
    page = paginate(request, items)
    return render(request, "stock/item_list.html", {
        "items": page, "page": page, "filters": keep_filters(request), "q": q, "only_low": only_low,
    })


def get_item(pk):
    return get_object_or_404(with_levels().select_related("product"), pk=pk)


def render_item(request, pk, move_form=None, count_form=None):
    item = get_item(pk)
    movements = StockMovement.objects.none()
    if request.user.has_perm("stock.view_stockmovement"):
        movements = item.movements.select_related("recorded_by", "reversal")
    page = paginate(request, movements)
    return render(request, "stock/item_detail.html", {
        "item": item,
        "movements": page,
        "page": page,
        "filters": keep_filters(request),
        "move_form": (move_form or MoveForm()) if request.user.has_perm("stock.add_stockmovement") else None,
        "count_form": (count_form or CountForm()) if request.user.has_perm("stock.correct_stock") else None,
        "can_remove": request.user.has_perm("stock.delete_stockitem") and not item.movements.exists(),
    })


@login_required
@permission_required("stock.view_stockitem", raise_exception=True)
def item_detail(request, pk):
    return render_item(request, pk)


@login_required
@permission_required("stock.add_stockitem", raise_exception=True)
def item_create(request):
    form = StockItemForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            item = start_counting(data["product"], minimum=data["minimum"], opening=data["opening"] or 0, recorded_by=request.user)
        except StockRefused as refused:
            form.add_error(None, str(refused))
        else:
            messages.success(request, f"The stock of {item.product.name} is now counted.")
            return redirect("stock:item_detail", pk=item.pk)
    return render(request, "stock/form.html", {
        "form": form, "title": "Count a product", "cancel_url": reverse("stock:item_list"),
    })


@login_required
@permission_required("stock.change_stockitem", raise_exception=True)
def item_edit(request, pk):
    item = get_item(pk)
    form = MinimumForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Minimum saved.")
        return redirect("stock:item_detail", pk=item.pk)
    return render(request, "stock/form.html", {
        "form": form, "title": f"Minimum for {item.product.name}", "cancel_url": reverse("stock:item_detail", args=[item.pk]),
    })


@login_required
@permission_required("stock.add_stockmovement", raise_exception=True)
@require_POST
def item_move(request, pk):
    item = get_item(pk)
    form = MoveForm(request.POST)
    if form.is_valid():
        try:
            move_stock(item, recorded_by=request.user, **form.cleaned_data)
        except StockRefused as refused:
            form.add_error(None, str(refused))
        else:
            messages.success(request, "Saved.")
            return redirect("stock:item_detail", pk=item.pk)
    return render_item(request, pk, move_form=form)


@login_required
@permission_required("stock.correct_stock", raise_exception=True)
@require_POST
def item_count(request, pk):
    item = get_item(pk)
    form = CountForm(request.POST)
    if form.is_valid():
        try:
            count_stock(item, recorded_by=request.user, **form.cleaned_data)
        except StockRefused as refused:
            form.add_error(None, str(refused))
        else:
            messages.success(request, "Level corrected.")
            return redirect("stock:item_detail", pk=item.pk)
    return render_item(request, pk, count_form=form)


@login_required
@permission_required("stock.delete_stockitem", raise_exception=True)
@require_POST
def item_remove(request, pk):
    item = get_item(pk)
    try:
        stop_counting(item)
    except StockRefused as refused:
        messages.error(request, str(refused))
        return redirect("stock:item_detail", pk=item.pk)
    messages.success(request, f"{item.product.name} is no longer counted.")
    return redirect("stock:item_list")


@login_required
@permission_required("stock.view_stockmovement", raise_exception=True)
def movement_list(request):
    movements = StockMovement.objects.select_related("item__product", "recorded_by", "reversal")
    q = request.GET.get("q", "").strip()
    kind = request.GET.get("kind", "")
    if q:
        movements = movements.filter(
            Q(item__product__name__icontains=q) | Q(item__product__sku__icontains=q) | Q(reference__icontains=q)
            | Q(document__icontains=q)
        )
    if kind in StockMovement.Kind.values:
        movements = movements.filter(kind=kind)
    page = paginate(request, movements)
    return render(request, "stock/movement_list.html", {
        "movements": page, "page": page, "filters": keep_filters(request),
        "kinds": StockMovement.Kind.choices, "q": q, "kind": kind,
    })


@login_required
@permission_required("stock.correct_stock", raise_exception=True)
@require_POST
def movement_reverse(request, pk):
    movement = get_object_or_404(StockMovement.objects.select_related("item"), pk=pk)
    try:
        reverse_movement(movement, recorded_by=request.user, reason=request.POST.get("reason", ""))
    except StockRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, "Entry reversed.")
    return redirect("stock:item_detail", pk=movement.item_id)
