"""Fill a fresh install with realistic sample HR, billing, stock, purchasing and expense data, so every screen has something to click.

    python manage.py seed_demo                 sample people, leave, attendance, payslips, billing, stock, purchasing, expenses
    python manage.py seed_demo --with-logins   ...plus a login per key role (development only)

Safe to run again: it looks each row up first and only creates what is missing.
Demo people use employee numbers DEMO-001, DEMO-002, ... so they never clash with real ones.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounting.models import Expense, ExpenseCategory
from apps.accounting.services import add_expense
from apps.core.clock import company_zone
from apps.hrd.models import Attendance, Candidate, Department, Employee, JobOpening, LeaveRequest, LeaveType, Payslip, Position
from apps.hrd.services import move_candidate, publish_payslip
from apps.marketing.models import Campaign, ContentItem
from apps.purchasing.models import PurchaseLine, PurchaseOrder, Supplier
from apps.purchasing.services import place_order, receive_goods
from apps.sales.models import Customer, Invoice, Lead, Opportunity, Order, Product, Quote, QuoteLine
from apps.sales.services import cancel_order, create_invoice, create_order, deliver, record_payment, set_expected_date
from apps.stock.models import StockItem
from apps.stock.services import count_stock, move_stock, start_counting

DEMO_PASSWORD = "demo-pass-123"
DEMO_REASON = "Demo: "  # marks the leave requests this command made

DEPARTMENTS = [
    ("Executive", "Company leadership"),
    ("Human Resources", "People, hiring and payroll"),
    ("Sales", "Customers and revenue"),
    ("Marketing", "Brand, campaigns and content"),
    ("Finance", "Accounting and budgets"),
    ("Operations", "Day-to-day delivery"),
]

# (department, title, manager level?)
POSITIONS = [
    ("Executive", "Chief Executive Officer", True),
    ("Human Resources", "HR Manager", True),
    ("Human Resources", "HR Officer", False),
    ("Sales", "Sales Manager", True),
    ("Sales", "Account Executive", False),
    ("Sales", "Sales Representative", False),
    ("Marketing", "Marketing Manager", True),
    ("Marketing", "Content Specialist", False),
    ("Marketing", "Digital Marketer", False),
    ("Finance", "Finance Manager", True),
    ("Finance", "Accountant", False),
    ("Operations", "Operations Manager", True),
    ("Operations", "Operations Staff", False),
]

LEAVE_TYPES = [  # name, days per year, paid?
    ("Annual Leave", 12, True),
    ("Sick Leave", 12, True),
    ("Parental Leave", 90, True),
    ("Unpaid Leave", 30, False),
]

# number, first, last, department, position, manager's number, hired, status
PEOPLE = [
    ("DEMO-001", "Budi", "Santoso", "Executive", "Chief Executive Officer", None, date(2019, 1, 7), "active"),
    ("DEMO-002", "Siti", "Rahma", "Human Resources", "HR Manager", "DEMO-001", date(2020, 3, 2), "active"),
    ("DEMO-003", "Agus", "Wijaya", "Sales", "Sales Manager", "DEMO-001", date(2020, 6, 15), "active"),
    ("DEMO-004", "Maya", "Putri", "Marketing", "Marketing Manager", "DEMO-001", date(2021, 2, 1), "active"),
    ("DEMO-005", "Rudi", "Hartono", "Finance", "Finance Manager", "DEMO-001", date(2020, 9, 7), "active"),
    ("DEMO-006", "Lina", "Kusuma", "Operations", "Operations Manager", "DEMO-001", date(2021, 5, 17), "active"),
    ("DEMO-007", "Dewi", "Lestari", "Human Resources", "HR Officer", "DEMO-002", date(2022, 8, 1), "active"),
    ("DEMO-008", "Andi", "Pratama", "Sales", "Account Executive", "DEMO-003", date(2022, 1, 10), "active"),
    ("DEMO-009", "Rina", "Wulandari", "Sales", "Sales Representative", "DEMO-003", date(2023, 4, 3), "active"),
    ("DEMO-010", "Fajar", "Nugroho", "Sales", "Sales Representative", "DEMO-003", date(2026, 10, 1), "probation"),
    ("DEMO-011", "Citra", "Anggraini", "Marketing", "Content Specialist", "DEMO-004", date(2023, 7, 24), "active"),
    ("DEMO-012", "Dimas", "Prakoso", "Marketing", "Digital Marketer", "DEMO-004", date(2024, 2, 5), "active"),
    ("DEMO-013", "Eka", "Saputra", "Finance", "Accountant", "DEMO-005", date(2022, 11, 14), "active"),
    ("DEMO-014", "Hendra", "Gunawan", "Operations", "Operations Staff", "DEMO-006", date(2023, 9, 4), "active"),
    ("DEMO-015", "Yuni", "Marlina", "Operations", "Operations Staff", "DEMO-006", date(2024, 6, 3), "on_leave"),
    ("DEMO-016", "Bayu", "Setiawan", "Sales", "Sales Representative", "DEMO-003", date(2021, 3, 8), "resigned"),
]

# employee number -> login role (only used with --with-logins)
LOGINS = {
    "DEMO-001": "Company Admin",
    "DEMO-002": "HR Manager",
    "DEMO-007": "HR Staff",
    "DEMO-003": "Sales Manager",
    "DEMO-009": "Sales Rep",
    "DEMO-004": "Marketing Manager",
    "DEMO-011": "Marketing Staff",
    "DEMO-005": "Finance",
    "DEMO-006": "Stock Manager",
    "DEMO-014": "Stock Staff",
    "DEMO-015": "Buyer",
}

# (employee number, leave type, start offset in days from today, length in days, status, reason)
LEAVE = [
    ("DEMO-007", "Annual Leave", 14, 5, "pending", "Family trip"),
    ("DEMO-008", "Annual Leave", 21, 3, "pending", "Long weekend"),
    ("DEMO-009", "Sick Leave", -10, 2, "approved", "Flu"),
    ("DEMO-011", "Annual Leave", -30, 5, "approved", "Holiday"),
    ("DEMO-012", "Unpaid Leave", 40, 10, "rejected", "Extended travel"),
    ("DEMO-015", "Parental Leave", -5, 30, "approved", "New baby"),
    ("DEMO-013", "Sick Leave", 3, 1, "pending", "Dentist"),
]

# name, channel, status, starts in days from today, length in days, budget
CAMPAIGNS = [
    ("Demo: Year-end promotion", "social", "active", -25, 45, 1500),
    ("Demo: Office fit-out webinar", "event", "completed", -90, 30, 800),
    ("Demo: Partner newsletter", "email", "planned", 14, 30, 300),
]
# title, which campaign (or None), channel, status, publish date in days from today
CONTENT = [
    ("Customer story: a bigger office in six weeks", 0, "content", "published", -12),
    ("Promotion teaser video", 0, "social", "scheduled", 1),
    ("Five questions before you buy office chairs", 0, "content", "drafting", 3),
    ("Webinar recording", 1, "content", "published", -58),
    ("First newsletter", 2, "email", "idea", 14),
    ("Behind the scenes photo series", None, "social", "idea", 20),
]
# first name, last name, company, source, which campaign (or None), status
LEADS = [
    ("Sari", "Utami", "Demo Studio Kreatif", "advertising", 0, "new"),
    ("Joko", "Susilo", "Demo Logistik", "website", 0, "contacted"),
    ("Mega", "Safira", "Demo Klinik Sehat", "referral", None, "qualified"),
    ("Rangga", "Putra", "Demo Kopi Group", "event", 1, "converted"),
    ("Wati", "Halim", "", "cold_call", None, "lost"),
]
# title, which customer, stage, value, expected close in days from today, came from the converted lead?, "rep" or "manager"
DEALS = [
    ("Furniture for the new branch", 1, "won", 8500, -20, True, "rep"),
    ("Yearly maintenance", 0, "negotiation", 6200, 10, False, "rep"),
    ("Meeting room upgrade", 0, "proposal", 4800, 25, False, "manager"),
    ("Coffee corner", 1, "proposal", 1900, 30, False, "rep"),
    ("Second warehouse", 2, "qualification", 12000, 60, False, "manager"),
    ("Reception desk", 2, "lost", 2300, -15, False, "rep"),
]

# (department, position, people needed, status, description, candidates)
# Each candidate: first name, last name, the stages they went through after applying
OPENINGS = [
    ("Sales", "Sales Representative", 2, "open", "Two more reps for the new region.", [
        ("Nadia", "Safitri", ["interview", "offer", "hired"]),
        ("Rizky", "Maulana", ["interview", "offer"]),
        ("Putri", "Handayani", ["interview"]),
        ("Yoga", "Permana", []),
        ("Tono", "Subekti", ["rejected"]),
    ]),
    ("Finance", "Accountant", 1, "on_hold", "Waiting for next year's budget.", [
        ("Intan", "Maharani", []),
    ]),
]

# Made-up monthly pay: (base salary, allowances, deductions)
PAY_CHIEF = (6000, 500, 450)
PAY_MANAGER = (3500, 300, 250)
PAY_STAFF = (1800, 150, 100)

CUSTOMERS = [  # name, industry, status
    ("PT Demo Nusantara", "Manufacturing", "active"),
    ("CV Demo Sejahtera", "Retail", "active"),
    ("Demo Kopi Group", "Food and beverage", "prospect"),
]

# (key, customer, quote status, description, quantity, unit price, days ago invoiced, share paid)
# "days ago invoiced" is None for quotes that are not billed.
QUOTES = [
    ("Setup project", "PT Demo Nusantara", "accepted", "Implementation days", 10, 450, 60, 100),
    ("Support plan", "PT Demo Nusantara", "accepted", "Support, one year", 1, 2400, 45, 50),
    ("Training", "CV Demo Sejahtera", "accepted", "Staff training day", 3, 300, 5, 0),
    ("Extra licences", "CV Demo Sejahtera", "sent", "Additional users", 20, 15, None, 0),
    ("Cafe rollout", "Demo Kopi Group", "draft", "Branch setup", 4, 250, None, 0),
    ("New counter", "CV Demo Sejahtera", "accepted", "Counter installation", 2, 800, None, 0),
]

# Orders: quote key, days until the expected delivery, reasons of earlier orders that were cancelled.
ORDERS = [
    ("Training", 7, []),
    ("New counter", 21, ["Wrong delivery address"]),
]

# Products with stock: sku, name, unit, price, minimum, opening stock, then what came in (+) and went out (-).
STOCK = [
    ("DEMO-CHAIR", "Office chair", "pcs", 120, 10, 40, [("Delivery 118", 20), ("Branch setup", -15)]),
    ("DEMO-DESK", "Standing desk", "pcs", 380, 5, 12, [("Branch setup", -8)]),
    ("DEMO-COFFEE", "Coffee beans", "kg", 18, 8, 25, [("Office pantry", -12.5), ("Delivery 121", 10)]),
    ("DEMO-LAMP", "Desk lamp", "pcs", 35, 4, 6, [("Showroom", -6)]),
]

SUPPLIERS = [  # name, contact, email
    ("Demo Office Supply", "Sari Dewanti", "orders@office.example.com"),
    ("Demo Roastery", "Joko Susilo", "hello@roastery.example.com"),
]

# (key, supplier, days ago ordered, days until expected, lines, received of the first line)
# "days ago ordered" is None for a draft. A line is (sku or None, description, quantity, price we pay).
PURCHASES = [
    ("Lamps", "Demo Office Supply", 10, -3, [("DEMO-LAMP", "Desk lamp", 20, 21)], 0),  # late
    ("Coffee", "Demo Roastery", 4, 5, [("DEMO-COFFEE", "Coffee beans", 20, 11)], 8),
    ("Desks", "Demo Office Supply", None, 14, [("DEMO-DESK", "Standing desk", 10, 240), (None, "Assembly", 1, 150)], 0),
]


class Command(BaseCommand):
    help = "Create realistic sample HR, billing, stock, purchasing and expense data (safe to run many times)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--with-logins", action="store_true",
            help="Also create a login for key roles (development only; password is printed).",
        )

    def handle(self, *args, **options):
        with timezone.override(company_zone()):  # "today" as the company sees it, like on the pages
            self.seed(options)

    def seed(self, options):
        # A public demo is fine: there these logins get no password at all (see apps/core/demo.py).
        if options["with_logins"] and not settings.DEBUG and not settings.DEMO:
            raise CommandError("--with-logins creates accounts with a well-known password, so it only runs with DEBUG on.")

        counts = {}

        def note(label, created):
            counts[label] = counts.get(label, 0) + (1 if created else 0)

        departments = {}
        for name, description in DEPARTMENTS:
            departments[name], created = Department.objects.get_or_create(name=name, defaults={"description": description})
            note("departments", created)

        positions = {}
        for dept, title, managerial in POSITIONS:
            positions[(dept, title)], created = Position.objects.get_or_create(
                department=departments[dept], title=title, defaults={"is_managerial": managerial},
            )
            note("positions", created)

        leave_types = {}
        for name, days, paid in LEAVE_TYPES:
            leave_types[name], created = LeaveType.objects.get_or_create(
                name=name, defaults={"days_per_year": days, "is_paid": paid, "over_limit": "block" if name == "Annual Leave" else "warn"},
            )
            note("leave types", created)

        employees = {}
        for number, first, last, dept, title, manager_number, hired, status in PEOPLE:
            employees[number], created = Employee.objects.get_or_create(
                employee_number=number,
                defaults={
                    "first_name": first, "last_name": last,
                    "email": f"{first}.{last}@demo.example.com".lower(),
                    "department": departments[dept], "position": positions[(dept, title)],
                    "hire_date": hired, "status": status,
                },
            )
            note("employees", created)
        # Managers second, so everyone exists before we link them.
        for number, *_rest, manager_number, _hired, _status in PEOPLE:
            if manager_number and employees[number].manager_id is None:
                employees[number].manager = employees[manager_number]
                employees[number].save(update_fields=["manager"])

        today = timezone.localdate()
        for number, kind, offset, length, status, reason in LEAVE:
            start = today + timedelta(days=offset)
            request, created = LeaveRequest.objects.get_or_create(
                employee=employees[number], reason=DEMO_REASON + reason,
                defaults={
                    "leave_type": leave_types[kind], "start_date": start,
                    "end_date": start + timedelta(days=length - 1), "status": status,
                    "reviewed_at": None if status == "pending" else timezone.now(),
                },
            )
            note("leave requests", created)

        if options["with_logins"]:
            call_command("seed_roles", verbosity=0, stdout=self.stdout)  # the login roles must exist first
            logins = []
            for number, role in LOGINS.items():
                employee = employees[number]
                if employee.user_id:
                    continue
                username = f"{employee.first_name}.{employee.last_name}".lower()
                user, created = User.objects.get_or_create(
                    username=username,
                    defaults={"email": employee.email, "first_name": employee.first_name, "last_name": employee.last_name},
                )
                if created:
                    if settings.DEMO:
                        user.set_unusable_password()
                    else:
                        user.set_password(DEMO_PASSWORD)
                    user.save()
                    user.groups.add(Group.objects.get(name=role))
                    employee.user = user
                    employee.save(update_fields=["user"])
                    logins.append((username, role))
                    note("logins", True)

        self.seed_attendance(employees, note)
        self.seed_payslips(employees, note)
        self.seed_recruitment(positions, note)
        self.seed_billing(employees, note)
        self.seed_pipeline(employees, note)
        self.seed_stock(employees, note)
        self.seed_purchasing(employees, note)
        self.seed_delivery(employees, note)
        self.seed_expenses(employees, note)

        for label, n in counts.items():
            self.stdout.write(f"{label}: {n} new")
        if not any(counts.values()):
            self.stdout.write("Nothing new: the demo data is already there.")
        if options["with_logins"] and counts.get("logins"):
            self.stdout.write("\nDemo logins" + (" (no password, use the buttons on the login page):" if settings.DEMO else f" (password for all: {DEMO_PASSWORD}):"))
            for username, role in logins:
                self.stdout.write(f"  {username:22} {role}")

    def seed_payslips(self, employees, note):
        """Last month is published (employees can see it); this month is still in draft."""
        this_month = timezone.localdate().replace(day=1)
        last_month = (this_month - timedelta(days=1)).replace(day=1)
        for employee in employees.values():
            if employee.status in ("resigned", "terminated"):
                continue
            if employee.manager_id is None:
                base, allowances, deductions = PAY_CHIEF
            elif employee.position.is_managerial:
                base, allowances, deductions = PAY_MANAGER
            else:
                base, allowances, deductions = PAY_STAFF
            for month in (last_month, this_month):
                if employee.hire_date >= (month + timedelta(days=32)).replace(day=1):
                    continue  # not hired yet that month
                slip, created = Payslip.objects.get_or_create(
                    employee=employee, month=month,
                    defaults={"base_salary": base, "allowances": allowances, "deductions": deductions},
                )
                note("payslips", created)
                if created and month == last_month:
                    publish_payslip(slip.pk)

    def seed_recruitment(self, positions, note):
        """Openings with candidates in every stage, moved through the same rules as the buttons."""
        for dept, title, headcount, status, description, people in OPENINGS:
            opening, created = JobOpening.objects.get_or_create(
                position=positions[(dept, title)], description=DEMO_REASON + description,
                defaults={"headcount": headcount, "status": status, "opened_on": timezone.localdate() - timedelta(days=21)},
            )
            note("job openings", created)
            if not created:
                continue
            for i, (first, last, stages) in enumerate(people):
                candidate = Candidate.objects.create(
                    opening=opening, first_name=first, last_name=last,
                    email=f"{first}.{last}@demo.example.com".lower(),
                    applied_on=timezone.localdate() - timedelta(days=18 - i * 3),
                )
                note("candidates", True)
                for stage in stages:
                    move_candidate(candidate.pk, stage)

    def seed_billing(self, employees, note):
        """Customers, quotes, invoices and payments, built through the same rules as the screens."""
        # Owned by the demo sales rep when that login exists, so they have something to see.
        rep = employees["DEMO-009"].user
        finance = employees["DEMO-005"].user

        customers = {}
        for name, industry, status in CUSTOMERS:
            customers[name], created = Customer.objects.get_or_create(
                name=name, defaults={"industry": industry, "status": status, "owner": rep},
            )
            note("customers", created)

        for key, customer, status, description, quantity, price, days_ago, percent in QUOTES:
            quote, created = Quote.objects.get_or_create(
                notes=DEMO_REASON + key,
                defaults={"customer": customers[customer], "status": status, "tax_rate": 11, "owner": rep},
            )
            note("quotes", created)
            if not created:
                continue
            QuoteLine.objects.create(quote=quote, description=description, quantity=quantity, unit_price=price)
            if days_ago is None:
                continue
            invoice = create_invoice(quote)
            # Back-date it, so the demo has an overdue invoice to show.
            invoice.issue_date = timezone.localdate() - timedelta(days=days_ago)
            invoice.due_date = invoice.issue_date + timedelta(days=30)
            invoice.save()
            note("invoices", True)
            if percent:
                record_payment(
                    invoice, amount=(invoice.total * percent / 100).quantize(invoice.total),
                    recorded_by=finance, paid_on=invoice.issue_date, reference="DEMO",
                )
                note("payments", True)

        for key, days, cancelled in ORDERS:
            quote = Quote.objects.get(notes=DEMO_REASON + key)
            if quote.status != Quote.Status.ACCEPTED or quote.orders.exists():
                continue
            for reason in cancelled:
                cancel_order(create_order(quote), cancelled_by=rep, reason=reason)
                note("orders", True)
            set_expected_date(create_order(quote), timezone.localdate() + timedelta(days=days))
            note("orders", True)

        # A login added on a later run takes over the unowned demo records.
        if rep:
            names = [name for name, _industry, _status in CUSTOMERS]
            for model, lookup in (
                (Customer, {"name__in": names}),
                (Quote, {"notes__startswith": DEMO_REASON}),
                (Order, {"quote__notes__startswith": DEMO_REASON}),
                (Invoice, {"quote__notes__startswith": DEMO_REASON}),
            ):
                for record in model.objects.filter(owner__isnull=True, **lookup):
                    record.owner = rep
                    record.save()

    def seed_pipeline(self, employees, note):
        """Campaigns, content, leads and deals, so Marketing and the pipeline board have something on them."""
        today = timezone.localdate()
        marketer, writer = employees["DEMO-004"].user, employees["DEMO-011"].user
        sellers = {"rep": employees["DEMO-009"].user, "manager": employees["DEMO-003"].user}

        def add(label, model, person, field="owner", *, defaults, **lookup):
            record, created = model.objects.get_or_create(**lookup, defaults={**defaults, field: person})
            note(label, created)
            if person and getattr(record, field) is None:  # the login was made on a later run
                setattr(record, field, person)
                record.save(update_fields=[field])
            return record

        campaigns = [
            add("campaigns", Campaign, marketer, name=name, defaults={
                "channel": channel, "status": status, "budget": budget,
                "start_date": today + timedelta(days=start), "end_date": today + timedelta(days=start + length),
            }) for name, channel, status, start, length, budget in CAMPAIGNS
        ]
        for title, number, channel, status, days in CONTENT:
            add("content items", ContentItem, writer, "assignee", title=title, notes=DEMO_REASON + "content", defaults={
                "campaign": None if number is None else campaigns[number],
                "channel": channel, "status": status, "publish_date": today + timedelta(days=days),
            })
        converted = None
        for first, last, company, source, number, status in LEADS:
            lead = add("leads", Lead, sellers["rep"], notes=DEMO_REASON + f"{first} {last}", defaults={
                "first_name": first, "last_name": last, "company": company, "source": source, "status": status,
                "campaign": None if number is None else campaigns[number],
            })
            converted = lead if status == Lead.Status.CONVERTED else converted
        for title, number, stage, value, days, from_lead, seller in DEALS:
            add("deals", Opportunity, sellers[seller], notes=DEMO_REASON + title, defaults={
                "title": title, "customer": Customer.objects.get(name=CUSTOMERS[number][0]), "stage": stage, "expected_value": value,
                "expected_close_date": today + timedelta(days=days), "source_lead": converted if from_lead else None,
            })

    def seed_stock(self, employees, note):
        """A few products with some history: fine, low and out of stock."""
        manager, staff = employees["DEMO-006"].user, employees["DEMO-014"].user
        for sku, name, unit, price, minimum, opening, moves in STOCK:
            product, created = Product.objects.get_or_create(
                sku=sku, defaults={"name": name, "unit": unit, "unit_price": price, "category": "Demo"},
            )
            note("products", created)
            if StockItem.objects.filter(product=product).exists():
                continue
            item = start_counting(product, minimum=minimum, opening=opening, recorded_by=manager)
            note("stock items", True)
            for reference, quantity in moves:
                move_stock(item, kind="in" if quantity > 0 else "out", quantity=abs(Decimal(str(quantity))),
                           recorded_by=staff, reference=reference)
            if sku == "DEMO-CHAIR":
                count_stock(item, counted=44, recorded_by=manager, reason="One chair was broken")

    def seed_purchasing(self, employees, note):
        """A late order, one that partly arrived, and a draft."""
        buyer, staff = employees["DEMO-015"].user, employees["DEMO-014"].user
        suppliers = {}
        for name, contact, email in SUPPLIERS:
            suppliers[name], created = Supplier.objects.get_or_create(name=name, defaults={"contact_name": contact, "email": email})
            note("suppliers", created)
        for key, supplier, days_ago, expected, lines, received in PURCHASES:
            order, created = PurchaseOrder.objects.get_or_create(
                notes=DEMO_REASON + key,
                defaults={"supplier": suppliers[supplier], "tax_rate": 11, "created_by": buyer,
                          "expected_date": timezone.localdate() + timedelta(days=expected)},
            )
            note("purchase orders", created)
            if not created:
                continue
            made = [
                PurchaseLine.objects.create(order=order, product=Product.objects.filter(sku=sku).first() if sku else None,
                                            description=description, quantity=quantity, unit_price=price)
                for sku, description, quantity, price in lines
            ]
            if days_ago is None:
                continue
            order = place_order(order)
            order.order_date = timezone.localdate() - timedelta(days=days_ago)
            order.save()
            if received:
                receive_goods(order, {made[0].pk: Decimal(received)}, received_by=staff, reference="Delivery 130")

    def seed_delivery(self, employees, note):
        """An order for real goods, partly delivered."""
        rep, staff = employees["DEMO-009"].user, employees["DEMO-014"].user
        quote, created = Quote.objects.get_or_create(
            notes=DEMO_REASON + "Office chairs",
            defaults={"customer": Customer.objects.get(name="PT Demo Nusantara"), "status": "accepted", "tax_rate": 11, "owner": rep},
        )
        note("quotes", created)
        if not created:
            return
        chair = Product.objects.get(sku="DEMO-CHAIR")
        line = QuoteLine.objects.create(quote=quote, product=chair, description=chair.name, quantity=12, unit_price=chair.unit_price)
        QuoteLine.objects.create(quote=quote, description="Assembly", quantity=1, unit_price=90)
        order = set_expected_date(create_order(quote), timezone.localdate() + timedelta(days=3))
        note("orders", True)
        deliver(order, {order.lines.get(product=line.product).pk: Decimal(5)}, delivered_by=staff)

    def seed_expenses(self, employees, note):
        """Three months of rent, an overdue bill, and the bill for the coffee order."""
        if Expense.objects.filter(description__startswith=DEMO_REASON).exists():
            return
        finance, today = employees["DEMO-005"].user, timezone.localdate()

        def add(what, category, **details):
            category = ExpenseCategory.objects.get_or_create(name=category)[0]
            add_expense(created_by=finance, description=DEMO_REASON + what, category=category, **details)
            note("expenses", True)

        first = today.replace(day=1)
        for _month in range(3):
            add(f"Office rent {first:%B}", "Rent", total=Decimal("1200"), issue_date=first, paid=True)
            first = (first - timedelta(days=1)).replace(day=1)
        add("Electricity", "Utilities", total=Decimal("199.80"), tax=Decimal("19.80"),
            issue_date=today - timedelta(days=40), due_date=today - timedelta(days=10))
        order = PurchaseOrder.objects.get(notes=DEMO_REASON + "Coffee")
        add("Coffee beans", "Goods for sale", purchase_order=order, reference="RB-778", total=order.total, tax=order.tax_amount,
            issue_date=today - timedelta(days=2), due_date=today + timedelta(days=28))

    def seed_attendance(self, employees, note):
        """Two weeks of check-ins for the working staff, with a few gaps and one forgotten check-out."""
        today = timezone.localdate()
        working = [e for e in employees.values() if e.status in ("active", "probation")]
        # The forgotten check-out goes on the latest working day before today (not "yesterday",
        # which would be a weekend on Mondays and leave nothing for the report to flag).
        forgot_back = next(n for n in range(1, 8) if (today - timedelta(days=n)).weekday() < 5)
        for i, employee in enumerate(working):
            for back in range(0, 14):
                day = today - timedelta(days=back)
                if day.weekday() >= 5 or (i % 4 == 3 and back % 3 == 0):
                    continue  # weekends, and a few days off for some people
                start = timezone.make_aware(datetime.combine(day, time(8, 0))) + timedelta(minutes=(i * 7) % 40)
                forgot = (i == 5 and back == forgot_back)
                still_in = (back == 0 and i % 2 == 1)
                _record, created = Attendance.objects.get_or_create(
                    employee=employee, work_date=day,
                    defaults={
                        "check_in": start,
                        "check_out": None if (forgot or still_in) else start + timedelta(hours=8, minutes=(i * 11) % 50),
                    },
                )
                note("attendance days", created)
