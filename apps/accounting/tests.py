from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog, CompanyProfile
from apps.core.payments import PaymentRefused, record_payment, reverse_payment
from apps.purchasing.models import PurchaseLine, PurchaseOrder, Supplier
from apps.sales.models import Customer, Invoice, InvoiceLine, Quote

from .models import Expense, ExpenseCategory, ExpensePayment
from .reports import fiscal_year_of, months_of, year_label, yearly
from .services import ExpenseRefused, add_expense, void_expense

VIEW = ["view_expense", "view_expensepayment", "view_expensecategory", "view_report"]
ALL = VIEW + ["add_expense", "change_expense", "add_expensepayment", "add_expensecategory", "change_expensecategory"]


class AccountingTestCase(TestCase):
    def make_user(self, username, keys):
        user = User.objects.create_user(username, password="x")
        user.user_permissions.set(Permission.objects.filter(content_type__app_label="accounting", codename__in=keys))
        return user

    def setUp(self):
        self.finance = self.make_user("finance", ALL)
        self.looker = self.make_user("looker", VIEW)
        self.rent = ExpenseCategory.objects.get(name="Rent")
        self.supplier = Supplier.objects.create(name="Office Supply")

    def add(self, total="110", tax="10", **details):
        return add_expense(**{
            "created_by": self.finance, "description": "Something", "category": self.rent,
            "total": Decimal(total), "tax": Decimal(tax), **details,
        })

    def order(self, price=100):
        order = PurchaseOrder.objects.create(supplier=self.supplier, tax_rate=10, status="ordered")
        PurchaseLine.objects.create(order=order, description="Paper", quantity=1, unit_price=price)
        return order

    def refused(self, text, error=ExpenseRefused):
        return self.assertRaisesMessage(error, text)

    def post(self, name, record, **data):
        return self.client.post(reverse(f"accounting:{name}", args=[record.pk]), data, follow=True)


class ExpenseTests(AccountingTestCase):
    def test_an_expense_gets_a_number_and_is_unpaid(self):
        expense = self.add()
        self.assertRegex(expense.number, r"^EXP-\d{4}-0001$")
        self.assertEqual((expense.status, expense.net, expense.balance, expense.issue_date), ("unpaid", 100, 110, timezone.localdate()))

    def test_already_paid_records_the_payment_on_that_day(self):
        day = timezone.localdate() - timedelta(days=3)
        expense = self.add(paid=True, method="cash", issue_date=day)
        payment = expense.payments.get()
        self.assertEqual((expense.status, payment.amount, payment.paid_on, payment.method, payment.recorded_by),
                         ("paid", 110, day, "cash", self.finance))

    def test_the_same_bill_is_never_entered_twice(self):
        first = self.add(supplier=self.supplier, reference="INV-9")
        with self.refused(f"already entered as {first.number}"):
            self.add(supplier=self.supplier, reference=" inv-9 ")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Expense.objects.create(description="x", category=self.rent, total=5, supplier=self.supplier, reference="INV-9")
        self.add(supplier=Supplier.objects.create(name="Other"), reference="INV-9")  # their own numbering
        self.add(supplier=self.supplier)
        self.add(supplier=self.supplier)  # without a number we can't know
        void_expense(first, voided_by=self.finance, reason="Typed wrong")
        self.add(supplier=self.supplier, reference="INV-9")

    def test_a_bill_follows_its_purchase_order(self):
        order = self.order()
        self.assertEqual(self.add(purchase_order=order).supplier, self.supplier)
        with self.refused("not from Other"):
            self.add(purchase_order=order, supplier=Supplier.objects.create(name="Other"))

    def test_database_refuses_impossible_amounts(self):
        for total, tax in ((0, 0), (-5, 0), (5, -1), (5, 6)):
            with self.subTest(total=total, tax=tax), self.assertRaises(IntegrityError), transaction.atomic():
                Expense.objects.create(description="x", category=self.rent, total=total, tax=tax)

    def test_paying_follows_the_same_rules_as_invoices(self):
        expense = self.add()
        record_payment(expense, amount=Decimal("60"), recorded_by=self.finance)
        expense.refresh_from_db()
        self.assertEqual((expense.status, expense.balance), ("partly_paid", 50))
        with self.refused("more than the 50.00", PaymentRefused):
            record_payment(expense, amount=Decimal("50.01"), recorded_by=self.finance)
        with self.refused("Reverse the payment first"):
            void_expense(expense, voided_by=self.finance, reason="x")
        payment = expense.payments.get()
        reverse_payment(payment, recorded_by=self.finance, reason="Wrong account")
        with self.refused("already been reversed", PaymentRefused):
            reverse_payment(payment, recorded_by=self.finance, reason="x")
        expense.refresh_from_db()
        self.assertEqual((expense.status, expense.balance, expense.payments.count()), ("unpaid", 110, 2))
        with self.refused("Say why"):
            void_expense(expense, voided_by=self.finance, reason=" ")
        expense = void_expense(expense, voided_by=self.finance, reason="Double")
        self.assertEqual((expense.status, expense.voided_by, expense.void_reason), ("void", self.finance, "Double"))
        with self.refused("already void"):
            void_expense(expense, voided_by=self.finance, reason="x")
        with self.refused("This expense is void", PaymentRefused):
            record_payment(expense, amount=Decimal("1"), recorded_by=self.finance)


class ReportTests(AccountingTestCase):
    """Income minus expenses: billed without tax, or the money that moved."""

    def invoice(self, day, net, paid=None, status="unpaid"):
        customer = Customer.objects.get_or_create(name="Acme")[0]
        quote = Quote.objects.create(customer=customer, status="accepted")
        invoice = Invoice.objects.create(customer=customer, quote=quote, total=net * Decimal("1.1"), tax_rate=10, issue_date=day, status=status)
        InvoiceLine.objects.create(invoice=invoice, description="Work", quantity=1, unit_price=net)
        if paid:
            record_payment(invoice, amount=invoice.total, recorded_by=None, paid_on=paid)
        return invoice

    def figures(self, year, start_month, basis):
        data = yearly(year, start_month, basis)
        return {f"{row['month']:%Y-%m}": (row["income"], row["expenses"], row["result"]) for row in data["rows"] if row["income"] or row["expenses"]}, data

    def test_fiscal_years(self):
        self.assertEqual([fiscal_year_of(date(2026, m, 1), 4) for m in (3, 4)], [2025, 2026])
        self.assertEqual((fiscal_year_of(date(2026, 1, 1), 1), year_label(2026, 1), year_label(2099, 4)), (2026, "2026", "2099/00"))
        self.assertEqual((months_of(2025, 4)[0], months_of(2025, 4)[-1]), (date(2025, 4, 1), date(2026, 3, 1)))

    def test_billed_and_cash_are_different_questions(self):
        self.invoice(date(2025, 5, 31), Decimal("1000"), paid=date(2025, 6, 1))
        self.invoice(date(2025, 5, 2), Decimal("500"), status="void")
        self.add(total="110", tax="10", issue_date=date(2025, 5, 5))
        self.add(total="55", tax="5", issue_date=date(2025, 7, 1), paid=True, category=ExpenseCategory.objects.get(name="Travel"))
        void_expense(self.add(total="999", issue_date=date(2025, 5, 5)), voided_by=self.finance, reason="x")
        billed, data = self.figures(2025, 1, "billed")
        self.assertEqual(billed, {"2025-05": (1000, 100, 900), "2025-07": (0, 50, -50)})
        self.assertEqual(data["total"], {"income": 1000, "expenses": 150, "result": 850})
        self.assertEqual(data["categories"], [("Rent", 100), ("Travel", 50)])
        cash, data = self.figures(2025, 1, "cash")
        self.assertEqual(cash, {"2025-06": (1100, 0, 1100), "2025-07": (0, 55, -55)})
        self.assertEqual(data["categories"], [("Travel", 55)])

    def test_a_fiscal_year_starts_and_ends_on_the_right_day(self):
        for day in (date(2025, 3, 31), date(2025, 4, 1), date(2026, 3, 31), date(2026, 4, 1)):
            self.invoice(day, Decimal("10"), paid=day)
        for basis in ("billed", "cash"):
            self.assertEqual(set(self.figures(2025, 4, basis)[0]), {"2025-04", "2026-03"}, basis)

    def test_report_page(self):
        CompanyProfile.objects.update_or_create(pk=1, defaults={"fiscal_year_start_month": 4})
        self.invoice(date(2024, 5, 1), Decimal("10"))
        self.add(total="25", tax="0", issue_date=date(2024, 5, 1))
        self.client.force_login(self.looker)
        url = reverse("accounting:report")
        page = self.client.get(url, {"year": "2024"})
        self.assertContains(page, "Result 2024/25")
        self.assertContains(page, "-15.00")
        text = self.client.get(url, {"year": "2024", "export": "csv"}).content.decode()
        self.assertIn("2024-05,10.00,25.00,-15.00", text)
        current = fiscal_year_of(timezone.localdate(), 4)
        for odd in ("1", "9999", "abc"):
            self.assertEqual(self.client.get(url, {"year": odd, "basis": odd}).context["year"], current, odd)
        self.client.force_login(self.make_user("clerk", ["view_expense", "add_expense"]))
        self.assertEqual(self.client.get(url).status_code, 403)


class ExpensePageTests(AccountingTestCase):
    def form(self, **data):
        return {"description": "Paper", "category": self.rent.pk, "issue_date": timezone.localdate().isoformat(), "total": "110", "tax": "10", **data}

    def test_finance_enters_a_bill_for_an_order_and_pays_it(self):
        order = self.order()
        self.client.force_login(self.finance)
        url = reverse("accounting:expense_create")
        self.assertContains(self.client.get(url, {"order": order.pk}), 'value="110.00"')
        self.client.post(url, self.form(purchase_order=order.pk, reference="A1"))
        expense = Expense.objects.get()
        self.assertEqual((expense.supplier, expense.created_by), (self.supplier, self.finance))
        self.assertTrue(AuditLog.objects.filter(model_name="Expense", action="created", user=self.finance).exists())
        self.assertContains(self.client.post(url, self.form(supplier=self.supplier.pk, reference="A1")), "already entered")
        self.assertContains(self.client.post(url, self.form(purchase_order=order.pk, reference="A2", total="5", tax="0"), follow=True), "add up to 115.00")
        self.assertContains(self.post("expense_pay", expense, amount="110", paid_on=timezone.localdate().isoformat(), method="cash"), "Payment recorded")
        self.assertContains(self.post("payment_reverse", expense.payments.get(), reason="Bounced"), "Why: Bounced")
        self.assertContains(self.post("expense_void", expense, reason="Wrong order"), "Why: Wrong order")
        self.finance.user_permissions.add(Permission.objects.get(codename="view_purchaseorder"))
        page = self.client.get(reverse("purchasing:order_detail", args=[order.pk]))
        self.assertNotContains(page, expense.number)  # void
        self.assertContains(page, Expense.objects.get(reference="A2").number)
        self.assertContains(page, "Enter the bill")

    def test_the_form_refuses_mistakes(self):
        self.client.force_login(self.finance)
        url, tomorrow = reverse("accounting:expense_create"), (timezone.localdate() + timedelta(days=1)).isoformat()
        for data, text in (({"issue_date": tomorrow}, "in the future"), ({"due_date": "2020-01-01"}, "before the date"),
                           ({"tax": "111"}, "more than the amount"), ({"total": "0"}, "greater than or equal to 0.01")):
            self.assertContains(self.client.post(url, self.form(**data)), text)
        ExpenseCategory.objects.update(is_active=False)
        self.assertContains(self.client.post(url, self.form()), "Select a valid choice")
        self.assertEqual(Expense.objects.count(), 0)

    def test_viewers_only_look_and_changes_are_post_only(self):
        expense = self.add(paid=True)
        payment = expense.payments.get()
        self.client.force_login(self.looker)
        page = self.client.get(reverse("accounting:expense_detail", args=[expense.pk]))
        self.assertNotContains(page, "Reverse this payment")
        for name, record in (("expense_pay", expense), ("expense_void", expense), ("payment_reverse", payment)):
            self.assertEqual(self.post(name, record, reason="x").status_code, 403, name)
        self.assertEqual(ExpensePayment.objects.count(), 1)
        self.client.force_login(self.finance)
        for name, record in (("expense_pay", expense), ("expense_void", expense), ("payment_reverse", payment)):
            self.assertEqual(self.client.get(reverse(f"accounting:{name}", args=[record.pk])).status_code, 405, name)

    def test_lists_dashboard_and_without_purchasing(self):
        old = self.add(issue_date=date(2025, 1, 1), due_date=date(2025, 2, 1))
        self.add(paid=True, issue_date=date(2025, 1, 1), due_date=date(2025, 2, 1))
        self.client.force_login(self.finance)
        url = reverse("accounting:expense_list")
        for query, n in (({}, 2), ({"status": "overdue"}, 1), ({"status": "paid"}, 1), ({"q": old.number}, 1), ({"category": self.rent.pk}, 2), ({"category": "99999"}, 0)):
            self.assertEqual(len(self.client.get(url, query).context["expenses"]), n, query)
        self.assertIn(old.number, self.client.get(url, {"export": "csv"}).content.decode())
        self.assertEqual(self.client.get(reverse("core:dashboard")).context["accounting_stats"], {"unpaid": 1, "owed": 110, "overdue": 1})
        self.assertContains(self.client.get(reverse("accounting:expense_create")), 'name="supplier"')
        company = CompanyProfile.load()
        company.modules_off = ["purchasing"]
        company.save()
        self.assertNotContains(self.client.get(reverse("accounting:expense_create")), 'name="supplier"')
        self.assertEqual(self.client.post(reverse("accounting:expense_create"), self.form()).status_code, 302)


class SeededAccountingTests(TestCase):
    def test_demo_expenses_are_added_once(self):
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(sorted(Expense.objects.values_list("status", flat=True)), ["paid", "paid", "paid", "unpaid", "unpaid"])
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual((Expense.objects.count(), ExpensePayment.objects.count()), (5, 3))
