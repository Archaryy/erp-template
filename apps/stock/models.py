from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.sales.models import Product


class StockItem(models.Model):
    """A product whose stock is counted. A service, like a training day, simply has none of these.

    There is no "level" field on purpose: the level is the sum of the movements (see levels.py),
    so it can never disagree with its own history."""
    product = models.OneToOneField(Product, on_delete=models.PROTECT, related_name="stock_item")
    minimum = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)],
        help_text="At this level or below, the product is marked as low.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["product__name", "id"]
        permissions = [("correct_stock", "Can correct a stock count and reverse movements")]
        constraints = [
            models.CheckConstraint(condition=models.Q(minimum__gte=0), name="stock_minimum_not_negative"),
        ]

    def __str__(self):
        return str(self.product)


class StockMovement(models.Model):
    """One change of the level. Never edited or deleted: a mistake is reversed with a second entry."""
    class Kind(models.TextChoices):
        IN = "in", "Stock in"
        OUT = "out", "Stock out"
        COUNT = "count", "Count"

    item = models.ForeignKey(StockItem, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)  # what it adds to the level, so stock out is negative
    reference = models.CharField(max_length=100, blank=True)
    reason = models.CharField(max_length=200, blank=True)
    # E.g. PO-2026-0001: made by that document, so it can only be undone there.
    document = models.CharField(max_length=20, blank=True, editable=False)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reverses = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name="reversal")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # In adds and out takes away. Only a count or a reversal may go either way, and nothing is zero.
            models.CheckConstraint(
                condition=(
                    models.Q(kind="in", quantity__gt=0)
                    | models.Q(kind="out", quantity__lt=0)
                    | (~models.Q(quantity=Decimal("0")) & (models.Q(kind="count") | models.Q(reverses__isnull=False)))
                ),
                name="stock_movement_direction",
            ),
        ]

    def __str__(self):
        return f"{self.quantity:+} {self.item}"
