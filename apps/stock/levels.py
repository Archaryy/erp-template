"""How much is there? Always worked out from the movements, never stored. Read-only."""
from decimal import Decimal

from django.db.models import DecimalField, F, Sum
from django.db.models.functions import Coalesce, Round

from .models import StockItem

CENT = Decimal("0.01")
_DECIMAL = DecimalField(max_digits=14, decimal_places=2)


def with_levels(items=None):
    """Stock items, each with its `level`."""
    items = StockItem.objects.all() if items is None else items
    # Round: SQLite adds decimals up as floats, where 0.1 + 0.2 is a hair more than 0.3.
    return items.annotate(level=Round(
        Coalesce(Sum("movements__quantity"), Decimal("0"), output_field=_DECIMAL), precision=2, output_field=_DECIMAL,
    ))


def level_of(item):
    total = item.movements.aggregate(total=Sum("quantity"))["total"] or Decimal("0")
    return total.quantize(CENT)


def low(items):
    """Products still on sale that are at or below their minimum. Needs with_levels() first."""
    return items.filter(level__lte=F("minimum"), product__is_active=True)


def plain(number):
    """12.00 -> "12", 2.50 -> "2.5", for use in a sentence."""
    return f"{number.normalize():f}"
