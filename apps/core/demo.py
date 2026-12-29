"""A public demo: visitors look around as a role, without a password, and the data starts fresh every night.

Starting fresh deletes everything, so two things must both be true, always:
  1. DJANGO_DEMO=1 in the settings of this server;
  2. the database itself is marked as a demo, which only an empty database can become.
A real company that switches on (1) by accident keeps its data and its normal login page."""
from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.core.management.color import no_style
from django.db import connection, transaction
from django.shortcuts import redirect

from .management.commands.seed_demo import LOGINS, PEOPLE
from .models import CompanyProfile

# What each button on the login page shows a visitor.
ABOUT = {
    "Company Admin": "Sees every module, changes nothing",
    "HR Manager": "Employees, leave approvals, payslips, recruitment",
    "HR Staff": "Employees and attendance, but no pay",
    "Sales Manager": "The whole pipeline, quotes and orders of the team",
    "Sales Rep": "Only their own customers, deals and quotes",
    "Marketing Manager": "Campaigns, results and own leads",
    "Marketing Staff": "Campaigns and the content calendar",
    "Finance": "Invoices, payments, expenses and the yearly report",
    "Stock Manager": "Stock levels, corrections, receiving goods",
    "Stock Staff": "Stock in and out, deliveries",
    "Buyer": "Suppliers and purchase orders",
}
# The buttons in groups, so a visitor finds the work they know.
AREAS = {
    "The whole company": ("Company Admin",),
    "People": ("HR Manager", "HR Staff"),
    "Customers": ("Sales Manager", "Sales Rep", "Marketing Manager", "Marketing Staff"),
    "Goods": ("Stock Manager", "Stock Staff", "Buyer"),
    "Money": ("Finance",),
}
# Tables that come with the code, not with the data. Everything else is emptied.
KEEP = {"django_migrations", "django_content_type", "auth_permission"}
# Rows a migration puts in a new database, so they are no sign of real use.
FROM_MIGRATIONS = {"accounting.ExpenseCategory"}


class NotADemo(Exception):
    """This database must not be wiped."""


def is_on():
    return settings.DEMO and CompanyProfile.load().is_demo


def is_empty():
    """Nobody can log in and no module has a record."""
    if User.objects.exists():
        return False
    return not any(
        model._default_manager.exists() for model in apps.get_models()
        if model.__module__.startswith("apps.") and model._meta.app_label != "core" and model._meta.label not in FROM_MIGRATIONS
    )


def _usernames():
    """username -> role, for the people of the demo company who can log in."""
    return {f"{first}.{last}".lower(): LOGINS[number] for number, first, last, *_rest in PEOPLE if number in LOGINS}


def visitors():
    """The buttons on the login page."""
    return [{"username": name, "role": role, "about": ABOUT[role]} for name, role in _usernames().items()]


@transaction.atomic
def start_fresh():
    """Empty the database and fill it with the sample company. All of it happens or nothing: visitors never see half."""
    if not settings.DEMO:
        raise NotADemo("DJANGO_DEMO is not 1, so this is not a demo.")
    # Only looking, no load(): PostgreSQL empties no table that was written to a moment earlier.
    if not CompanyProfile.objects.filter(is_demo=True).exists() and not is_empty():
        raise NotADemo("This database has records in it and is not a demo, so nothing was deleted.")
    tables = [name for name in connection.introspection.django_table_names(only_existing=True, include_views=False) if name not in KEEP]
    connection.ops.execute_sql_flush(connection.ops.sql_flush(no_style(), tables, reset_sequences=True))
    import_module("apps.accounting.migrations.0002_first_categories").add_categories(apps, None)
    CompanyProfile.objects.create(name="Demo Company", setup_done=True, is_demo=True)
    call_command("seed_roles", verbosity=0, stdout=_Silent())
    # No visitor makes logins or changes roles: that would lock other visitors out.
    for role in Group.objects.all():
        role.permissions.remove(*Permission.objects.filter(codename__in=("create_employee_login", "manage_users")))
    call_command("seed_demo", "--with-logins", stdout=_Silent())


class _Silent:
    def write(self, text):
        pass


def areas():
    by_role = {visitor["role"]: visitor for visitor in visitors()}
    return [(area, [by_role[role] for role in roles]) for area, roles in AREAS.items()]


def user_for(username):
    """The login behind a button. An earlier visitor may have made this person resign, so role and login are put right first."""
    role = _usernames().get(username)
    user = User.objects.filter(username=username).first()
    if role is None or user is None:
        return None
    if not user.is_active:
        user.is_active = True
        user.save(update_fields=["is_active"])
    user.groups.set([Group.objects.get(name=role)])
    return user


class DemoMiddleware:
    """Uploads and password pages are closed for visitors of a demo. The rest is open: it is wiped tonight anyway."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.DEMO:
            # Looked at before anything reads the request, so a big upload is not even received.
            upload = request.method == "POST" and request.content_type == "multipart/form-data"
            closed = request.path.startswith("/accounts/password") or request.path.startswith("/accounts/reset") or request.path.startswith("/admin/")
            if (upload or closed) and is_on():
                messages.error(request, "Uploads, passwords and the admin site are switched off in this demo.")
                return redirect("core:dashboard")
        return self.get_response(request)
