"""Payments on a document: money received on an invoice, or paid on an expense. One set of rules for both.

A document has a `total`, a `status` with UNPAID, PARTLY_PAID, PAID and VOID, and `payments`.
Its payment model extends PaymentEntry and says in PARENT which field points to the document."""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils import timezone


class Payable:
    """For the document: how much was paid, and what is left."""

    @property
    def amount_paid(self):
        return sum((p.amount for p in self.payments.all()), Decimal("0.00"))

    @property
    def balance(self):
        return self.total - self.amount_paid


class PaymentEntry(models.Model):
    """What every kind of payment has in common. Not a table of its own."""
    PARENT = ""

    class Method(models.TextChoices):
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        CASH = "cash", "Cash"
        CARD = "card", "Card (debit/credit)"
        E_WALLET = "e_wallet", "E-wallet / QRIS"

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
        abstract = True
        ordering = ["paid_on", "id"]

    def __str__(self):
        return f"{self.amount} for {getattr(self, self.PARENT).number}"


class PaymentRefused(Exception):
    pass


@transaction.atomic
def record_payment(document, *, amount, recorded_by, paid_on=None, method=PaymentEntry.Method.BANK_TRANSFER, reference=""):
    """Record money and move the document's status. The only way to add a payment."""
    # Lock the document so two people can't both pay off the same balance.
    document = type(document).objects.select_for_update().get(pk=document.pk)
    if document.status == document.Status.VOID:
        raise PaymentRefused(f"This {document._meta.verbose_name} is void, so it can't take payments.")
    if amount <= 0:
        raise PaymentRefused("A payment must be more than zero.")
    balance = document.balance
    if amount > balance:
        raise PaymentRefused(f"That is more than the {balance} still owed.")

    extra = {"paid_on": paid_on} if paid_on else {}
    payment = document.payments.create(amount=amount, method=method, reference=reference, recorded_by=recorded_by, **extra)
    _set_status(document, paid=document.total - balance + amount)
    return payment


@transaction.atomic
def reverse_payment(payment, *, recorded_by, reason):
    """Cancel a payment entered by mistake, keeping both entries on record."""
    Entry = type(payment)
    parent = Entry._meta.get_field(payment.PARENT)
    document = parent.related_model.objects.select_for_update().get(pk=getattr(payment, parent.attname))
    payment = Entry.objects.get(pk=payment.pk)
    reason = reason.strip()
    if not reason:
        raise PaymentRefused("Say why the payment is being reversed.")
    if payment.reverses_id:
        raise PaymentRefused("That entry is itself a reversal.")
    if Entry.objects.filter(reverses=payment).exists():
        raise PaymentRefused("That payment has already been reversed.")
    entry = document.payments.create(
        amount=-payment.amount, method=payment.method, reference=payment.reference,
        recorded_by=recorded_by, reverses=payment, reason=reason[:200],
    )
    _set_status(document, paid=document.amount_paid)
    return entry


def _set_status(document, *, paid):
    if paid <= 0:
        document.status = document.Status.UNPAID
    elif paid >= document.total:
        document.status = document.Status.PAID
    else:
        document.status = document.Status.PARTLY_PAID
    document.save()
