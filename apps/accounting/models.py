from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from apps.core.payments import Payable, PaymentEntry
from apps.purchasing.models import PurchaseOrder, Supplier
from apps.sales.models import Numbered


class ExpenseCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField("in use", default=True, help_text="Untick to stop using it. Old expenses keep it.")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "expense categories"

    def __str__(self):
        return self.name


class Expense(Payable, Numbered):
    """Anything we have to pay: a supplier's bill, rent, a train ticket. Never edited: void it and enter it again."""
    PREFIX = "EXP"

    class Status(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PARTLY_PAID = "partly_paid", "Partly paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    OPEN = (Status.UNPAID, Status.PARTLY_PAID)

    description = models.CharField(max_length=200, help_text="What it is for, e.g. Office rent January.")
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name="expenses")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="expenses")
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="expenses")
    reference = models.CharField("invoice number", max_length=100, blank=True, help_text="The number on their invoice. The same one is refused twice.")
    issue_date = models.DateField("date", default=timezone.localdate)
    due_date = models.DateField(null=True, blank=True)
    total = models.DecimalField("amount to pay", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    tax = models.DecimalField("tax in it", max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)], help_text="Leave 0 if there is none.")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNPAID, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    voided_at = models.DateTimeField(null=True, blank=True, editable=False)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    void_reason = models.CharField(max_length=200, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issue_date", "-id"]
        permissions = [("view_report", "Can see the yearly result of the whole company")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(total__gt=0, tax__gte=0, tax__lte=models.F("total")), name="expense_amounts_make_sense",
            ),
            # A void one doesn't count, so the bill can be entered again.
            models.UniqueConstraint(
                fields=["supplier", "reference"], name="one_expense_per_supplier_invoice",
                condition=~models.Q(status="void") & ~models.Q(reference=""),
            ),
        ]

    @property
    def net(self):
        return self.total - self.tax

    @property
    def is_overdue(self):
        return self.status in self.OPEN and self.due_date is not None and self.due_date < timezone.localdate()

    def __str__(self):
        return f"{self.number} {self.description}"


class ExpensePayment(PaymentEntry):
    """Money we paid. The rules are in apps/core/payments.py."""
    PARENT = "expense"

    expense = models.ForeignKey(Expense, on_delete=models.PROTECT, related_name="payments")

    class Meta(PaymentEntry.Meta):
        pass


def still_owed(expenses):
    billed = expenses.aggregate(total=Sum("total"))["total"] or Decimal("0")
    paid = ExpensePayment.objects.filter(expense__in=expenses).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    return billed - paid
