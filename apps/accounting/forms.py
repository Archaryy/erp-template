from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.core import modules
from apps.core.payments import PaymentEntry
from apps.purchasing.models import PurchaseOrder, Supplier
from apps.sales.forms import PaymentForm

from .models import Expense, ExpenseCategory, ExpensePayment

DATE = {"attrs": {"type": "date"}, "format": "%Y-%m-%d"}


class CategoryForm(forms.ModelForm):
    class Meta:
        model = ExpenseCategory
        fields = ["name", "is_active"]


class ExpenseForm(forms.ModelForm):
    paid = forms.BooleanField(label="Already paid in full, on that date", required=False)
    method = forms.ChoiceField(label="Paid by", choices=PaymentEntry.Method.choices, required=False)

    class Meta:
        model = Expense
        fields = ["description", "category", "supplier", "purchase_order", "reference", "issue_date", "due_date", "total", "tax"]
        widgets = {"issue_date": forms.DateInput(**DATE), "due_date": forms.DateInput(**DATE)}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ExpenseCategory.objects.filter(is_active=True)
        if modules.is_on("purchasing"):
            self.fields["supplier"].queryset = Supplier.objects.filter(is_active=True)
            self.fields["purchase_order"].queryset = PurchaseOrder.objects.select_related("supplier").exclude(
                Q(status=PurchaseOrder.Status.DRAFT) | Q(status=PurchaseOrder.Status.CANCELLED)
            )
        else:
            del self.fields["supplier"], self.fields["purchase_order"]

    def clean_issue_date(self):
        day = self.cleaned_data["issue_date"]
        if day > timezone.localdate():
            raise forms.ValidationError("This date is in the future.")
        return day

    def clean(self):
        cleaned = super().clean()
        day, due = cleaned.get("issue_date"), cleaned.get("due_date")
        if day and due and due < day:
            self.add_error("due_date", "This is before the date of the bill.")
        total, tax = cleaned.get("total"), cleaned.get("tax")
        if total is not None and tax is not None and tax > total:
            self.add_error("tax", "The tax can't be more than the amount.")
        cleaned["method"] = cleaned.get("method") or PaymentEntry.Method.BANK_TRANSFER
        return cleaned


class ExpensePaymentForm(PaymentForm):
    class Meta(PaymentForm.Meta):
        model = ExpensePayment
        labels = {"paid_on": "Date paid", "reference": "Bank reference (optional)"}
