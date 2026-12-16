"""Fill a fresh install with realistic sample HR data, so every screen has something to click.

    python manage.py seed_demo                 sample departments, positions, people, leave
    python manage.py seed_demo --with-logins   ...plus a login per key role (development only)

Safe to run again: it looks each row up first and only creates what is missing.
Demo people use employee numbers DEMO-001, DEMO-002, ... so they never clash with real ones.
"""
from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.hrd.models import Department, Employee, LeaveRequest, LeaveType, Position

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
    "DEMO-002": "HR Manager",
    "DEMO-007": "HR Staff",
    "DEMO-003": "Sales Manager",
    "DEMO-009": "Sales Rep",
    "DEMO-004": "Marketing Manager",
    "DEMO-011": "Marketing Staff",
    "DEMO-005": "Finance",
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


class Command(BaseCommand):
    help = "Create realistic sample HR data (safe to run many times)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--with-logins", action="store_true",
            help="Also create a login for key roles (development only; password is printed).",
        )

    def handle(self, *args, **options):
        if options["with_logins"] and not settings.DEBUG:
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
                name=name, defaults={"days_per_year": days, "is_paid": paid},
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

        today = date.today()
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
            call_command("seed_roles", verbosity=0)  # the login roles must exist first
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
                    user.set_password(DEMO_PASSWORD)
                    user.save()
                    user.groups.add(Group.objects.get(name=role))
                    employee.user = user
                    employee.save(update_fields=["user"])
                    logins.append((username, role))
                    note("logins", True)

        for label, n in counts.items():
            self.stdout.write(f"{label}: {n} new")
        if not any(counts.values()):
            self.stdout.write("Nothing new: the demo data is already there.")
        if options["with_logins"] and counts.get("logins"):
            self.stdout.write(f"\nDemo logins (password for all: {DEMO_PASSWORD}):")
            for username, role in logins:
                self.stdout.write(f"  {username:22} {role}")
