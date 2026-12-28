"""The life of a purchase order. Every function locks the order first, so two people
at the same delivery can't both book it in."""
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.notifications import notify
from apps.stock.levels import plain
from apps.stock.models import StockItem, StockMovement
from apps.stock.services import StockRefused, move_stock, reverse_movement

from .models import PurchaseOrder, Receipt, ReceiptLine

Status = PurchaseOrder.Status


class PurchaseRefused(Exception):
    pass


@transaction.atomic
def place_order(order):
    """The draft goes to the supplier. From now on it can't be edited."""
    order = _lock(order)
    if order.status != Status.DRAFT:
        raise PurchaseRefused(f"This order is already {order.get_status_display().lower()}.")
    if not order.lines.exists():
        raise PurchaseRefused("Add at least one line before ordering.")
    if not order.supplier.is_active:
        raise PurchaseRefused(f"{order.supplier.name} is no longer in use as a supplier.")
    order.status = Status.ORDERED
    order.order_date = timezone.localdate()
    order.save()
    return order


@transaction.atomic
def receive_goods(order, quantities, *, received_by, reference=""):
    """Goods arrived: {line id: quantity}. Products whose stock is counted go straight into stock."""
    order = _lock(order)
    if not order.is_waiting:
        raise PurchaseRefused(f"This order is {order.get_status_display().lower()}, so nothing can be received on it.")
    lines = {line.pk: line for line in order.lines.select_related("product")}
    arrived = [(lines.get(pk), quantity) for pk, quantity in quantities.items() if quantity]
    if not arrived:
        raise PurchaseRefused("Fill in what arrived.")
    receipt = Receipt.objects.create(order=order, received_by=received_by, reference=reference[:100])
    for line, quantity in arrived:
        if line is None:
            raise PurchaseRefused("That line is not on this order.")
        if quantity < 0:
            raise PurchaseRefused("A quantity can't be less than zero.")
        if quantity > line.outstanding:
            raise PurchaseRefused(f"{line.description}: only {plain(line.outstanding)} still to come.")
        movement = None
        item = StockItem.objects.filter(product=line.product_id).first() if line.product_id else None
        if item:
            movement = move_stock(item, kind=StockMovement.Kind.IN, quantity=quantity, recorded_by=received_by,
                                  reference=reference, document=order.number)
        ReceiptLine.objects.create(receipt=receipt, line=line, quantity=quantity, movement=movement)
    _set_status(order)
    if order.created_by != received_by:
        notify(order.created_by, f"{order.number}: goods arrived from {order.supplier.name[:100]}.", _url(order))
    return receipt


@transaction.atomic
def undo_receipt(receipt, *, undone_by, reason):
    """This delivery was booked by mistake: take it out of stock again and wait for the goods. All or nothing."""
    order = _lock(receipt.order)
    receipt = Receipt.objects.get(pk=receipt.pk)
    reason = reason.strip()
    if not reason:
        raise PurchaseRefused("Say why the delivery is being undone.")
    if receipt.undone_at:
        raise PurchaseRefused("This delivery has already been undone.")
    if order.status == Status.CLOSED:
        raise PurchaseRefused("This order is closed, so its deliveries can't change.")
    for line in receipt.lines.select_related("movement", "line"):
        if line.movement:
            try:
                reverse_movement(line.movement, recorded_by=undone_by, reason=reason, document=order.number)
            except StockRefused as refused:
                raise PurchaseRefused(f"{line.line.description}: {refused}")
    receipt.undone_at = timezone.now()
    receipt.undone_by = undone_by
    receipt.undo_reason = reason[:200]
    receipt.save()
    _set_status(order)
    return receipt


@transaction.atomic
def close_order(order, *, closed_by, reason):
    """Stop waiting. Cancelled when nothing came, closed when a part did. Final."""
    order = _lock(order)
    reason = reason.strip()
    if not (order.is_editable or order.is_waiting):
        raise PurchaseRefused(f"This order is already {order.get_status_display().lower()}.")
    if not reason:
        raise PurchaseRefused("Say why.")
    order.status = Status.CLOSED if order.status == Status.PARTLY_RECEIVED else Status.CANCELLED
    order.closed_at = timezone.now()
    order.closed_by = closed_by
    order.close_reason = reason[:200]
    order.save()
    return order


def _lock(order):
    return PurchaseOrder.objects.select_for_update().get(pk=order.pk)


def _set_status(order):
    lines = list(order.lines.prefetch_related("receipt_lines__receipt"))
    if all(line.outstanding <= 0 for line in lines):
        order.status = Status.RECEIVED
    elif any(line.received for line in lines):
        order.status = Status.PARTLY_RECEIVED
    else:
        order.status = Status.ORDERED
    order.save()


def _url(order):
    return reverse("purchasing:order_detail", args=[order.pk])
