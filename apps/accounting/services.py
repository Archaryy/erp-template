"""The only way to add or void an expense. Paying one goes through apps/core/payments.py."""
from django.db import transaction
from django.utils import timezone

from apps.core.payments import PaymentEntry, record_payment
from apps.purchasing.models import Supplier

from .models import Expense


class ExpenseRefused(Exception):
    pass


@transaction.atomic
def add_expense(*, created_by, paid=False, method=PaymentEntry.Method.BANK_TRANSFER, **details):
    """Enter a bill or another cost. paid=True also records the payment, on the same day."""
    expense = Expense(created_by=created_by, **details)
    order = expense.purchase_order
    if order:
        expense.supplier = expense.supplier or order.supplier
        if expense.supplier != order.supplier:
            raise ExpenseRefused(f"{order.number} is an order from {order.supplier.name}, not from {expense.supplier.name}.")
    expense.reference = expense.reference.strip()
    if expense.supplier and expense.reference:
        # Lock the supplier, so two people can't enter the same bill at the same moment.
        Supplier.objects.select_for_update().get(pk=expense.supplier_id)
        same = Expense.objects.exclude(status=Expense.Status.VOID).filter(
            supplier=expense.supplier, reference__iexact=expense.reference,
        ).first()
        if same:
            raise ExpenseRefused(f"Invoice {expense.reference} from {expense.supplier.name} was already entered as {same.number}.")
    expense.save()
    if paid:
        record_payment(expense, amount=expense.total, recorded_by=created_by, paid_on=expense.issue_date, method=method)
        expense.refresh_from_db()
    return expense


@transaction.atomic
def void_expense(expense, *, voided_by, reason):
    """This expense should not exist, or was entered wrong. Final, and only when no money went out."""
    expense = Expense.objects.select_for_update().get(pk=expense.pk)
    reason = reason.strip()
    if expense.status == Expense.Status.VOID:
        raise ExpenseRefused("This expense is already void.")
    if expense.amount_paid:
        raise ExpenseRefused("Money was paid on this expense. Reverse the payment first.")
    if not reason:
        raise ExpenseRefused("Say why the expense is being voided.")
    expense.status = Expense.Status.VOID
    expense.voided_at = timezone.now()
    expense.voided_by = voided_by
    expense.void_reason = reason[:200]
    expense.save()
    return expense
