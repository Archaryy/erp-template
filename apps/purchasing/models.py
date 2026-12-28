from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from apps.sales.models import Line, Numbered, Totals
from apps.stock.models import StockMovement


class Supplier(models.Model):
    name = models.CharField(max_length=200, unique=True)
    contact_name = models.CharField(max_length=200, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField("in use", default=True, help_text="Untick to stop ordering from this supplier. Old orders stay.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PurchaseOrder(Totals, Numbered):
    """What we order from a supplier. The status only changes through services.py."""
    PREFIX = "PO"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ORDERED = "ordered", "Ordered"
        PARTLY_RECEIVED = "partly_received", "Partly received"
        RECEIVED = "received", "Received"
        CLOSED = "closed", "Closed"  # part came, the rest never will
        CANCELLED = "cancelled", "Cancelled"  # nothing came

    WAITING = (Status.ORDERED, Status.PARTLY_RECEIVED)  # goods are still to come

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, editable=False)
    order_date = models.DateField(null=True, blank=True, editable=False)  # filled in when it is ordered
    expected_date = models.DateField("expected delivery", null=True, blank=True)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0)], help_text="Percent, e.g. 11 for 11%")
    notes = models.TextField(blank=True, help_text="Printed on the order, for the supplier.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True, editable=False)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    close_reason = models.CharField(max_length=200, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    @property
    def is_editable(self):
        return self.status == self.Status.DRAFT

    @property
    def is_waiting(self):
        return self.status in self.WAITING

    @property
    def is_late(self):
        return self.is_waiting and self.expected_date is not None and self.expected_date < timezone.localdate()

    def __str__(self):
        return f"{self.number} ({self.supplier})"


class PurchaseLine(Line):
    """The price here is what we pay. It has nothing to do with the selling price of the product."""
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")

    @property
    def received(self):
        return sum((r.quantity for r in self.receipt_lines.all() if r.receipt.undone_at is None), Decimal("0.00"))

    @property
    def outstanding(self):
        return self.quantity - self.received


class Receipt(models.Model):
    """One delivery that arrived. Never edited: a mistake is undone, and stays on record."""
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="receipts")
    reference = models.CharField(max_length=100, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True, blank=True, editable=False)
    undone_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    undo_reason = models.CharField(max_length=200, blank=True, editable=False)

    class Meta:
        ordering = ["created_at", "id"]
        permissions = [("undo_receipt", "Can undo goods received by mistake")]

    def __str__(self):
        return f"Delivery for {self.order.number}"


class ReceiptLine(models.Model):
    receipt = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="lines")
    line = models.ForeignKey(PurchaseLine, on_delete=models.PROTECT, related_name="receipt_lines")
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    # Empty when the stock of this product is not counted, or the line is not a product at all.
    movement = models.OneToOneField(StockMovement, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="receipt_quantity_more_than_zero"),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.line.description}"
