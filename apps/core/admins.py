"""Who can manage users, and the rule that somebody always must be able to."""
from django.contrib.auth.models import User
from django.db.models import Q

KEY = {"codename": "manage_users", "content_type__app_label": "core"}


def admins():
    """Everyone who can log in and manage users: by role, by a key of their own, or as a superuser."""
    by_role = Q(**{f"groups__permissions__{k}": v for k, v in KEY.items()})
    by_key = Q(**{f"user_permissions__{k}": v for k, v in KEY.items()})
    return User.objects.filter(is_active=True).filter(Q(is_superuser=True) | by_role | by_key).distinct()


def is_admin(user):
    return admins().filter(pk=user.pk).exists()  # asks the database, so never an old answer


def would_lock_everyone_out(user, *, is_active, role):
    """True when this change takes away the last login that can manage users."""
    if not is_admin(user) or admins().exclude(pk=user.pk).exists():
        return False
    stays_admin = is_active and (
        user.is_superuser
        or user.user_permissions.filter(**KEY).exists()
        or (role is not None and role.permissions.filter(**KEY).exists())
    )
    return not stays_admin
