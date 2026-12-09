from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

# role name -> list of permission "keys"
ROLES = {
    "Super Admin": ["access_hrd", "access_sales", "access_marketing", "manage_users"],
    "Company Admin": ["access_hrd", "access_sales", "access_marketing"],
    "HR Manager": ["access_hrd"],
    "HR Staff": ["access_hrd"],
    "Sales Manager": ["access_sales", "access_marketing"],
    "Sales Rep": ["access_sales", "access_marketing"],
    "Marketing Manager": ["access_marketing", "access_sales"],
    "Marketing Staff": ["access_marketing"],
    "Finance": ["access_hrd", "access_sales", "access_marketing"],
    "Employee": [],
}


class Command(BaseCommand):
    help = "Create the default roles (safe to run many times)."

    def handle(self, *args, **options):
        for role_name, codenames in ROLES.items():
            group, created = Group.objects.get_or_create(name=role_name)
            perms = Permission.objects.filter(
                content_type__app_label="core", codename__in=codenames
            )
            group.permissions.set(perms)
            status = "created" if created else "updated"
            self.stdout.write(f"{role_name}: {status} ({perms.count()} keys)")