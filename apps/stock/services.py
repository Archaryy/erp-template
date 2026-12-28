"""The only way to change stock. Every function locks the item first, so two people
who act at the same moment can't both take the last one."""
from django.db import transaction
from django.urls import reverse

from apps.core.notifications import notify, people_with
from apps.sales.models import Product

from .levels import level_of, plain
from .models import StockItem, StockMovement

Kind = StockMovement.Kind


class StockRefused(Exception):
    pass


@transaction.atomic
def start_counting(product, *, minimum=0, opening=0, recorded_by=None):
    """From now on this product has a stock level."""
    product = Product.objects.select_for_update().get(pk=product.pk)
    if StockItem.objects.filter(product=product).exists():
        raise StockRefused("The stock of this product is already counted.")
    item = StockItem.objects.create(product=product, minimum=minimum)
    if opening:
        count_stock(item, counted=opening, recorded_by=recorded_by, reason="Opening stock")
    return item


@transaction.atomic
def stop_counting(item):
    """For a product added by mistake. With any history it stays: records are never thrown away."""
    item = _lock(item)
    if item.movements.exists():
        raise StockRefused("This product has stock movements, so it stays on record.")
    item.delete()


@transaction.atomic
def move_stock(item, *, kind, quantity, recorded_by, reference="", document=""):
    """Goods came in or went out. `document` is the number of the order that caused it, if any."""
    item = _lock(item)
    if kind not in (Kind.IN, Kind.OUT):
        raise StockRefused("Choose stock in or stock out.")
    if quantity <= 0:
        raise StockRefused("The quantity must be more than zero.")
    return _add(item, kind, quantity if kind == Kind.IN else -quantity, recorded_by=recorded_by,
                reference=reference[:100], document=document)


@transaction.atomic
def count_stock(item, *, counted, recorded_by, reason):
    """Someone counted the shelf: write down the difference, so the level becomes what was counted."""
    item = _lock(item)
    reason = reason.strip()
    if not reason:
        raise StockRefused("Say why the level is being corrected.")
    if counted < 0:
        raise StockRefused("You can't count less than zero.")
    difference = counted - level_of(item)
    if not difference:
        raise StockRefused("The count matches the level, so there is nothing to correct.")
    return _add(item, Kind.COUNT, difference, recorded_by=recorded_by, reason=reason[:200])


@transaction.atomic
def reverse_movement(movement, *, recorded_by, reason, document=""):
    """Undo an entry made by mistake, keeping both on record. An entry made by a document is only
    undone by that document (it passes its own number), so the two never disagree."""
    item = _lock(movement.item)
    movement = StockMovement.objects.get(pk=movement.pk)
    reason = reason.strip()
    if not reason:
        raise StockRefused("Say why the entry is being reversed.")
    if movement.reverses_id:
        raise StockRefused("That entry is itself a reversal.")
    if movement.document != document:
        raise StockRefused(f"This entry belongs to {movement.document}, so undo it there.")
    if StockMovement.objects.filter(reverses=movement).exists():
        raise StockRefused("That entry has already been reversed.")
    # A count sets the level to what is really there, mistakes included. Undoing an older
    # entry after that would correct the same mistake twice.
    if item.movements.filter(kind=Kind.COUNT, pk__gt=movement.pk, reverses__isnull=True, reversal__isnull=True).exists():
        raise StockRefused("The stock was counted after this entry, so the level is already right. Count again if it is not.")
    return _add(item, movement.kind, -movement.quantity, recorded_by=recorded_by, reason=reason[:200],
                reference=movement.reference, document=movement.document, reverses=movement)


def _lock(item):
    return StockItem.objects.select_for_update().get(pk=item.pk)


def _add(item, kind, quantity, **details):
    before = level_of(item)
    after = before + quantity
    unit = item.product.unit
    if after < 0:
        raise StockRefused(f"There are only {plain(before)} {unit} in stock.")
    movement = StockMovement.objects.create(item=item, kind=kind, quantity=quantity, **details)
    if before > item.minimum >= after and item.product.is_active:  # only on the way down, so one message, not one per sale
        for person in people_with("stock.correct_stock"):
            if person != details.get("recorded_by"):
                notify(person, f"{item.product.name[:100]} is low: {plain(after)} {unit} left.", reverse("stock:item_detail", args=[item.pk]))
    return movement
