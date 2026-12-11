from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

HRD_MODELS = ["department", "position", "employee", "leavetype", "leaverequest"]  # add every new HRD model here
HRD_VIEW = [f"hrd.view_{m}" for m in HRD_MODELS]
HRD_EDIT = HRD_VIEW + [f"hrd.{a}_{m}" for m in HRD_MODELS for a in ("add", "change")]
HRD_ALL = HRD_EDIT + [f"hrd.delete_{m}" for m in HRD_MODELS]

SALES_MODELS = ["customer", "contact"]  # add every new Sales model here
SALES_VIEW = [f"sales.view_{m}" for m in SALES_MODELS]
SALES_EDIT = SALES_VIEW + [f"sales.{a}_{m}" for m in SALES_MODELS for a in ("add", "change")]
# view_all_customer lifts the row rule: see every customer, not just your own.
SALES_ALL = SALES_EDIT + [f"sales.delete_{m}" for m in SALES_MODELS] + ["sales.view_all_customer"]

# role name -> list of "app.key"
ROLES = {
        "Super Admin": ["core.access_hrd", "core.access_sales", "core.access_marketing", "core.manage_users", "hrd.approve_leaverequest", "hrd.create_employee_login"] + HRD_ALL + SALES_ALL,
    "Company Admin": ["core.access_hrd", "core.access_sales", "core.access_marketing"] + HRD_VIEW + SALES_VIEW + ["sales.view_all_customer"],
    "HR Manager": ["core.access_hrd", "hrd.approve_leaverequest", "hrd.create_employee_login"] + HRD_ALL,
    "HR Staff": ["core.access_hrd"] + HRD_EDIT,
    "Sales Manager": ["core.access_sales", "core.access_marketing"] + SALES_ALL,
    "Sales Rep": ["core.access_sales", "core.access_marketing"] + SALES_EDIT,
    "Marketing Manager": ["core.access_marketing", "core.access_sales"],
    "Marketing Staff": ["core.access_marketing"],
    "Finance": ["core.access_hrd", "core.access_sales", "core.access_marketing"] + HRD_VIEW + SALES_VIEW + ["sales.view_all_customer"],
    "Employee": [],
}


class Command(BaseCommand):
    help = "Create the default roles (safe to run many times)."

    def handle(self, *args, **options):
        for role_name, keys in ROLES.items():
            group, created = Group.objects.get_or_create(name=role_name)
            perms = []
            for key in keys:
                app_label, codename = key.split(".")
                perms.append(
                    Permission.objects.get(
                        content_type__app_label=app_label, codename=codename
                    )
                )
            group.permissions.set(perms)
            status = "created" if created else "updated"
            self.stdout.write(f"{role_name}: {status} ({len(perms)} keys)")