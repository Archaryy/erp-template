from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import IntegrityError, models, transaction
from django.db.models.functions import Length
from django.utils import timezone

class Customer(models.Model):
    class Status(models.TextChoices):
        PROSPECT = "prospect", "Prospect"
        ACTIVE = "active", "Active customer"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=200)
    industry = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    website = models.URLField(blank=True)
    address = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROSPECT)
    # The sales rep responsible. Reps only see customers they own (see rules.py).
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="customers",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        permissions = [
            ("view_all_customer", "Can see every customer, not only their own"),
        ]

    def __str__(self):
        return self.name


class Contact(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="contacts")
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    job_title = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    is_primary = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["customer__name", "last_name", "first_name"]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    def __str__(self):
        return f"{self.full_name} ({self.customer})"

class Product(models.Model):
    sku = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=200)
    category = models.CharField(max_length= 100, blank=True)
    description = models.TextField(blank=True)
    unit = models.CharField(max_length=20, default="pcs")
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.sku} {self.name}"

class Lead(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "New"
        CONTACTED = "contacted", "Contacted"
        QUALIFIED = "qualified", "Qualified"
        CONVERTED = "converted", "Converted to opportunity"
        LOST = "lost", "Lost"

    class Source(models.TextChoices):
        WEBSITE = "website", "Website"
        REFERRAL = "referral", "Referral"
        EVENT = "event", "Event"
        COLD_CALL = "cold_call", "Cold call"
        ADVERTISING = "advertising", "Advertising"
        OTHER = "other", "Other"

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    company = models.CharField(max_length=200, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.OTHER)
    campaign = models.ForeignKey("marketing.Campaign", on_delete=models.SET_NULL, null=True, blank=True, related_name="leads")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="leads")
    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("view_all_lead", "Can see every lead, not only their own")]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    def __str__(self):
        return f"{self.full_name} ({self.company or 'no company'})"


class Opportunity(models.Model):
    class Stage(models.TextChoices):
        QUALIFICATION = "qualification", "Qualification"
        PROPOSAL = "proposal", "Proposal"
        NEGOTIATION = "negotiation", "Negotiation"
        WON = "won", "Won"
        LOST = "lost", "Lost"

    title = models.CharField(max_length=200)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="opportunities")
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.QUALIFICATION)
    expected_value = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    expected_close_date = models.DateField(null=True, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="opportunities")
    source_lead = models.OneToOneField(Lead, on_delete=models.SET_NULL, null=True, blank=True, related_name="opportunity")
    notes = models.TextField(blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("view_all_opportunity", "Can see every opportunity, not only their own")]
        verbose_name_plural = "opportunities"

    def __str__(self):
        return f"{self.title} ({self.customer})"

CENT = Decimal("0.01")


def money(value):
    """Round to cents the way people expect (0.005 becomes 0.01)."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class Numbered(models.Model):
    """A document with a number like Q-2026-0001, given once when it is first saved. Not a table of its own."""
    PREFIX = ""
    number = models.CharField(max_length=20, unique=True, editable=False)

    class Meta:
        abstract = True

    def _next_number(self):
        prefix = f"{self.PREFIX}-{timezone.localdate().year}-"
        # Longest first: as text, 9999 would sort above 10000.
        last = type(self).objects.filter(number__startswith=prefix).order_by(Length("number").desc(), "-number").first()
        sequence = int(last.number.rsplit("-", 1)[1]) + 1 if last else 1
        return f"{prefix}{sequence:04d}"

    def save(self, *args, **kwargs):
        if self.number:
            return super().save(*args, **kwargs)
        # Two people saving at once could pick the same number; the unique constraint
        # catches that, and we simply try the next one.
        for attempt in range(5):
            self.number = self._next_number()
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                # Any other clash (a second invoice for the same quote) fails every time,
                # so it is raised after the last try.
                if attempt == 4:
                    self.number = ""
                    raise


class Totals:
    """Subtotal, tax and total of a document with lines and a tax rate. Shared by quotes and purchase orders."""
    @property
    def subtotal(self):
        return sum((line.line_total for line in self.lines.all()), Decimal("0.00"))

    @property
    def tax_amount(self):
        return money(self.subtotal * self.tax_rate / 100)

    @property
    def total(self):
        return self.subtotal + self.tax_amount


class Quote(Totals, Numbered):
    PREFIX = "Q"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="quotes")
    opportunity = models.ForeignKey(Opportunity, on_delete=models.SET_NULL, null=True, blank=True, related_name="quotes")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    issue_date = models.DateField(default=timezone.localdate)
    valid_until = models.DateField(blank=True, null=True)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0)], help_text="Percent, e.g 11 for 11%")
    notes = models.TextField(blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="quotes")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        permissions = [("view_all_quote", "Can see every quote, not only their own")]

    @property
    def is_editable(self):
        return self.status == self.Status.DRAFT

    def __str__(self):
        return f"{self.number} ({self.customer})"


class Line(models.Model):
    """What every kind of line has in common. Not a table of its own."""
    product = models.ForeignKey(Product, on_delete=models.PROTECT, null=True, blank=True)
    description = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=1, validators=[MinValueValidator(Decimal("0.01"))])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        abstract = True
        ordering = ["id"]

    @property
    def line_total(self):
        return money(self.quantity * self.unit_price)

    def __str__(self):
        return f"{self.quantity} x {self.description}"


class QuoteLine(Line):
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name="lines")


class Order(Numbered):
    """What the customer ordered: made from an accepted quote. Optional, a quote can also be invoiced directly."""
    PREFIX = "SO"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PARTLY_DELIVERED = "partly_delivered", "Partly delivered"
        DELIVERED = "delivered", "Delivered"
        CLOSED = "closed", "Closed"  # part was delivered, the rest never will be
        CANCELLED = "cancelled", "Cancelled"  # nothing was delivered

    WAITING = (Status.OPEN, Status.PARTLY_DELIVERED)  # something is still to be delivered

    quote = models.ForeignKey(Quote, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, editable=False)
    order_date = models.DateField(default=timezone.localdate)
    expected_date = models.DateField("expected delivery", null=True, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders")
    cancelled_at = models.DateTimeField(null=True, blank=True, editable=False)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    cancel_reason = models.CharField(max_length=200, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        permissions = [("view_all_order", "Can see every order, not only their own")]
        constraints = [
            # Cancelling is final. A cancelled order doesn't count, so its quote can be ordered again.
            models.UniqueConstraint(fields=["quote"], condition=~models.Q(status="cancelled"), name="one_live_order_per_quote"),
        ]

    @property
    def is_waiting(self):
        return self.status in self.WAITING

    @property
    def is_late(self):
        return self.is_waiting and self.expected_date is not None and self.expected_date < timezone.localdate()

    def __str__(self):
        return f"{self.number} ({self.quote.customer})"


class OrderLine(Line):
    """Copied from the quote when the order is made."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")

    @property
    def delivered(self):
        return sum((d.quantity for d in self.delivery_lines.all() if d.delivery.undone_at is None), Decimal("0.00"))

    @property
    def outstanding(self):
        return self.quantity - self.delivered


class Delivery(Numbered):
    """Goods that left for the customer, with a delivery note. Never edited: a mistake is undone, and stays on record."""
    PREFIX = "DN"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="deliveries")
    delivery_date = models.DateField(default=timezone.localdate)
    delivered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True, blank=True, editable=False)
    undone_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    undo_reason = models.CharField(max_length=200, blank=True, editable=False)

    class Meta:
        ordering = ["created_at", "id"]
        permissions = [("undo_delivery", "Can undo a delivery made by mistake")]

    def __str__(self):
        return f"{self.number} for {self.order.number}"


class DeliveryLine(models.Model):
    delivery = models.ForeignKey(Delivery, on_delete=models.PROTECT, related_name="lines")
    line = models.ForeignKey(OrderLine, on_delete=models.PROTECT, related_name="delivery_lines")
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    # Empty when Stock is off, the stock of this product is not counted, or the line is not a product.
    movement = models.OneToOneField("stock.StockMovement", on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="delivery_quantity_more_than_zero"),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.line.description}"


class Invoice(Numbered):
    PREFIX = "INV"

    class Status(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PARTLY_PAID = "partly_paid", "Partly paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="invoices")
    quote = models.ForeignKey(Quote, on_delete=models.PROTECT, related_name="invoices")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNPAID)
    issue_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField(null=True, blank=True)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    total = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        permissions = [("view_all_invoice", "Can see every invoice, not only their own")]
        constraints = [
            # A void invoice doesn't count, so its quote can be billed again.
            models.UniqueConstraint(fields=["quote"], condition=~models.Q(status="void"), name="one_live_invoice_per_quote"),
        ]

    # --- what was billed ---
    @property
    def subtotal(self):
        return sum((line.line_total for line in self.lines.all()), Decimal("0.00"))

    @property
    def tax_amount(self):
        return self.total - self.subtotal

    # --- money still owed ---
    @property
    def amount_paid(self):
        return sum((p.amount for p in self.payments.all()), Decimal("0.00"))

    @property
    def balance(self):
        return self.total - self.amount_paid

    def __str__(self):
        return f"{self.number} ({self.customer})"


class InvoiceLine(Line):
    """Copied from the quote when the invoice is made, and never changed afterwards."""
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")


class Payment(models.Model):
    class Method(models.TextChoices):
        BANK_TRANSFER="bank_transfer", "Bank transfer"
        CASH="cash", "Cash"
        CARD="card", "Card (debit/credit)"
        E_WALLET="e_wallet", "E-wallet / QRIS"

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    paid_on = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.BANK_TRANSFER)
    reference = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # A mistake is never edited or deleted: a second, negative entry cancels it and says why.
    reverses = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name="reversal")
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["paid_on", "id"]

    def __str__(self):
        return f"{self.amount} for {self.invoice.number}"
