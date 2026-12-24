from django.db import migrations
from django.db.models import Q


def turn_off_leaver_logins(apps, schema_editor):
    """People who left before this version still had a working login. Admins are left alone, as in the app."""
    User = apps.get_model("auth", "User")
    left = User.objects.filter(is_active=True, employee__status__in=["resigned", "terminated"])
    admins = User.objects.filter(
        Q(is_superuser=True) | Q(groups__permissions__codename="manage_users") | Q(user_permissions__codename="manage_users")
    )
    User.objects.filter(pk__in=list(left.exclude(pk__in=admins).values_list("pk", flat=True))).update(is_active=False)


class Migration(migrations.Migration):

    dependencies = [
        ("hrd", "0014_candidate_employee"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(turn_off_leaver_logins, migrations.RunPython.noop),
    ]
