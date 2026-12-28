from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core import csv_tools, modules
from apps.core.models import CompanyProfile
from apps.core.pagination import keep_filters, paginate
from apps.core.params import whole_number
from apps.core.payments import PaymentRefused, record_payment, reverse_payment
from apps.purchasing.models import PurchaseOrder

from . import reports
from .forms import CategoryForm, ExpenseForm, ExpensePaymentForm
from .models import Expense, ExpenseCategory, ExpensePayment
from .services import ExpenseRefused, add_expense, void_expense


# ---- Expenses --------------------------------------------------------------

@login_required
@permission_required("accounting.view_expense", raise_exception=True)
def expense_list(request):
    expenses = Expense.objects.select_related("supplier", "category")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    category = whole_number(request.GET.get("category"))
    if q:
        expenses = expenses.filter(
            Q(number__icontains=q) | Q(description__icontains=q) | Q(reference__icontains=q) | Q(supplier__name__icontains=q)
        )
    if status in Expense.Status.values:
        expenses = expenses.filter(status=status)
    elif status == "overdue":
        expenses = expenses.filter(status__in=Expense.OPEN, due_date__lt=timezone.localdate())
    if category:
        expenses = expenses.filter(category=category)
    if request.GET.get("export") == "csv":
        return csv_tools.export("expenses", [
            ("number", lambda e: e.number), ("date", lambda e: e.issue_date), ("description", lambda e: e.description),
            ("category", lambda e: e.category.name), ("supplier", lambda e: e.supplier.name if e.supplier else ""),
            ("invoice_number", lambda e: e.reference), ("due", lambda e: e.due_date), ("total", lambda e: e.total),
            ("tax", lambda e: e.tax), ("status", lambda e: e.status),
        ], expenses)
    page = paginate(request, expenses)
    return render(request, "accounting/expense_list.html", {
        "expenses": page, "page": page, "filters": keep_filters(request), "q": q, "status": status, "category": category,
        "statuses": [*Expense.Status.choices, ("overdue", "Overdue")], "categories": ExpenseCategory.objects.all(),
    })


@login_required
@permission_required("accounting.add_expense", raise_exception=True)
def expense_create(request):
    initial = {}
    order_id = whole_number(request.GET.get("order"))
    if order_id and modules.is_on("purchasing"):  # from the button on a purchase order
        order = PurchaseOrder.objects.filter(pk=order_id).first()
        if order:
            initial = {"purchase_order": order, "supplier": order.supplier, "description": f"Goods from {order.supplier.name}"[:200],
                       "total": order.total, "tax": order.tax_amount}
    form = ExpenseForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            expense = add_expense(created_by=request.user, **form.cleaned_data)
        except ExpenseRefused as refused:
            form.add_error(None, str(refused))
        else:
            messages.success(request, f"{expense.number} saved.")
            warn_above_order(request, expense)
            return redirect("accounting:expense_detail", pk=expense.pk)
    return render(request, "accounting/form.html", {
        "form": form, "title": "New expense", "cancel_url": reverse("accounting:expense_list"),
    })


def warn_above_order(request, expense):
    order = expense.purchase_order
    if order:
        billed = sum((e.total for e in order.expenses.exclude(status=Expense.Status.VOID)), Decimal("0"))
        if billed > order.total:
            messages.error(request, f"Please check: the bills for {order.number} add up to {billed}, but the order was {order.total}.")


def get_expense(pk):
    return get_object_or_404(Expense.objects.select_related("supplier", "category", "purchase_order", "voided_by"), pk=pk)


def render_expense(request, expense, payment_form=None):
    can_pay = request.user.has_perm("accounting.add_expensepayment")
    if expense.status in Expense.OPEN and can_pay:
        payment_form = payment_form or ExpensePaymentForm(initial={"amount": expense.balance})
    else:
        payment_form = None
    return render(request, "accounting/expense_detail.html", {
        "expense": expense,
        "payments": expense.payments.select_related("reversal"),
        "payment_form": payment_form,
        "can_reverse": can_pay,
        "can_void": (
            expense.status != Expense.Status.VOID and not expense.amount_paid
            and request.user.has_perm("accounting.change_expense")
        ),
    })


@login_required
@permission_required("accounting.view_expense", raise_exception=True)
def expense_detail(request, pk):
    return render_expense(request, get_expense(pk))


@login_required
@permission_required("accounting.add_expensepayment", raise_exception=True)
@require_POST
def expense_pay(request, pk):
    expense = get_expense(pk)
    form = ExpensePaymentForm(request.POST)
    if form.is_valid():
        try:
            record_payment(expense, recorded_by=request.user, **form.cleaned_data)
        except PaymentRefused as refused:
            form.add_error(None, str(refused))
        else:
            messages.success(request, "Payment recorded.")
            return redirect("accounting:expense_detail", pk=expense.pk)
    expense = get_expense(pk)  # fresh, in case someone else just paid
    if expense.status not in Expense.OPEN:
        for error in form.non_field_errors():
            messages.error(request, error)
    return render_expense(request, expense, form)


@login_required
@permission_required("accounting.add_expensepayment", raise_exception=True)
@require_POST
def payment_reverse(request, pk):
    payment = get_object_or_404(ExpensePayment, pk=pk)
    try:
        reverse_payment(payment, recorded_by=request.user, reason=request.POST.get("reason", ""))
    except PaymentRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, "Payment reversed.")
    return redirect("accounting:expense_detail", pk=payment.expense_id)


@login_required
@permission_required("accounting.change_expense", raise_exception=True)
@require_POST
def expense_void(request, pk):
    expense = get_expense(pk)
    try:
        void_expense(expense, voided_by=request.user, reason=request.POST.get("reason", ""))
    except ExpenseRefused as refused:
        messages.error(request, str(refused))
    else:
        messages.success(request, f"{expense.number} is now void.")
    return redirect("accounting:expense_detail", pk=expense.pk)


# ---- Report ----------------------------------------------------------------

@login_required
@permission_required("accounting.view_report", raise_exception=True)
def report(request):
    start_month = CompanyProfile.load().fiscal_year_start_month
    current = reports.fiscal_year_of(timezone.localdate(), start_month)
    year = whole_number(request.GET.get("year")) or current
    if not 2000 <= year <= current:
        year = current
    basis = request.GET.get("basis", "")
    if basis not in reports.BASES:
        basis = "billed"
    data = reports.yearly(year, start_month, basis)
    if request.GET.get("export") == "csv":
        return csv_tools.export(f"result-{year}-{basis}", [
            ("month", lambda row: f"{row['month']:%Y-%m}"), ("income", lambda row: row["income"]),
            ("expenses", lambda row: row["expenses"]), ("result", lambda row: row["result"]),
        ], data["rows"])
    return render(request, "accounting/report.html", {
        **data, "year": year, "basis": basis, "bases": reports.BASES.items(), "basis_label": reports.BASES[basis],
        "label": reports.year_label(year, start_month),
        "years": [(y, reports.year_label(y, start_month)) for y in range(current, max(current - 10, 1999), -1)],
    })


# ---- Categories ------------------------------------------------------------

@login_required
@permission_required("accounting.view_expensecategory", raise_exception=True)
def category_list(request):
    page = paginate(request, ExpenseCategory.objects.order_by("name"))
    return render(request, "accounting/category_list.html", {"categories": page, "page": page, "filters": keep_filters(request)})


def edit_category(request, category, title):
    form = CategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Category saved.")
        return redirect("accounting:category_list")
    return render(request, "accounting/form.html", {"form": form, "title": title, "cancel_url": reverse("accounting:category_list")})


@login_required
@permission_required("accounting.add_expensecategory", raise_exception=True)
def category_create(request):
    return edit_category(request, None, "Add category")


@login_required
@permission_required("accounting.change_expensecategory", raise_exception=True)
def category_edit(request, pk):
    category = get_object_or_404(ExpenseCategory, pk=pk)
    return edit_category(request, category, f"Edit {category.name}")
