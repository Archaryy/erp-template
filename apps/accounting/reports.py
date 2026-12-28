"""Income minus expenses, per month of one fiscal year. Read-only.

Two ways to look at it:
  billed  what we invoiced and what we were billed, by the date on the document, without tax
  cash    the money that really came in and went out, by the day it moved, tax included
"""
from datetime import date
from decimal import Decimal

from apps.sales.models import Invoice, Payment

from .models import Expense, ExpensePayment

ZERO = Decimal("0.00")
BASES = {"billed": "Billed (without tax)", "cash": "Money in and out"}


def fiscal_year_of(day, start_month):
    """The calendar year in which the fiscal year of this day started."""
    return day.year if day.month >= start_month else day.year - 1


def year_label(year, start_month):
    return str(year) if start_month == 1 else f"{year}/{(year + 1) % 100:02d}"


def months_of(year, start_month):
    """The first day of each of the 12 months."""
    return [date(year + (start_month - 1 + i) // 12, (start_month - 1 + i) % 12 + 1, 1) for i in range(12)]


def yearly(year, start_month, basis):
    months = months_of(year, start_month)
    period = (months[0], date(year + 1, start_month, 1))  # up to, not including, the next year

    if basis == "cash":
        income = [(p.paid_on, p.amount) for p in _within(Payment.objects, "paid_on", period)]
        spent = [
            (p.paid_on, p.amount, p.expense.category.name)
            for p in _within(ExpensePayment.objects.select_related("expense__category"), "paid_on", period)
        ]
    else:
        invoices = Invoice.objects.exclude(status=Invoice.Status.VOID).prefetch_related("lines")
        expenses = Expense.objects.exclude(status=Expense.Status.VOID).select_related("category")
        income = [(i.issue_date, i.subtotal) for i in _within(invoices, "issue_date", period)]
        spent = [(e.issue_date, e.net, e.category.name) for e in _within(expenses, "issue_date", period)]

    rows = {month: {"month": month, "income": ZERO, "expenses": ZERO} for month in months}
    for day, amount in income:
        rows[day.replace(day=1)]["income"] += amount
    categories = {}
    for day, amount, category in spent:
        rows[day.replace(day=1)]["expenses"] += amount
        categories[category] = categories.get(category, ZERO) + amount
    rows = list(rows.values())
    for row in rows:
        row["result"] = row["income"] - row["expenses"]
    total = {key: sum((row[key] for row in rows), ZERO) for key in ("income", "expenses", "result")}
    return {
        "rows": rows,
        "total": total,
        "categories": sorted(((name, amount) for name, amount in categories.items() if amount), key=lambda c: (-c[1], c[0])),
    }


def _within(records, field, period):
    return records.filter(**{f"{field}__gte": period[0], f"{field}__lt": period[1]})
