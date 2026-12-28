"""Extra access for one person, for a while. Django asks ExtraAccessBackend next to the roles,
so every has_perm() and every page lock counts it without knowing about it."""
from datetime import timedelta

from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from .management.commands.seed_roles import find_key
from .models import ExtraAccess
from .notifications import notify
from .role_keys import KEYS, complete, warnings
from .roles import NeedsConfirming, RoleRefused

ADMIN_KEY = "core.manage_users"
LONGEST = 366  # days


def counting_now():
    """Every extra access that counts today."""
    today = timezone.localdate()
    return ExtraAccess.objects.filter(stopped_at=None, starts_on__lte=today, ends_on__gte=today)


class ExtraAccessBackend(BaseBackend):
    """Only answers "may this person do that?". Logging in stays with Django's own backend."""

    def get_user_permissions(self, user_obj, obj=None):
        if not user_obj.is_active or user_obj.is_anonymous or obj is not None:
            return set()
        if not hasattr(user_obj, "_extra_access_keys"):  # one query per page, like Django does for roles
            user_obj._extra_access_keys = {
                f"{app}.{codename}" for app, codename in
                counting_now().filter(user=user_obj).values_list("permissions__content_type__app_label", "permissions__codename")
            }
        return user_obj._extra_access_keys


@transaction.atomic
def give(user_pk, ticked, *, reason, starts_on, ends_on, by, confirmed=()):
    user = User.objects.select_for_update().get(pk=user_pk)
    today = timezone.localdate()
    if user.is_superuser:
        raise RoleRefused("A superuser may already do everything.")
    if not user.is_active:
        raise RoleRefused("This login is disabled.")
    ticked = set(ticked) & KEYS
    if ADMIN_KEY in ticked:
        # The last admin could otherwise disappear by itself when the end date passes.
        raise RoleRefused("Managing users cannot be given for a while. Give an admin role instead.")
    keys = complete(ticked)
    new = keys - user.get_all_permissions()
    if not new & KEYS:
        raise RoleRefused("Tick at least one thing this person may not do yet.")
    if not reason.strip():
        raise RoleRefused("Say why this person needs it.")
    if starts_on < today:
        raise RoleRefused("It cannot start in the past.")
    if ends_on < starts_on:
        raise RoleRefused("The last day is before the first day.")
    if (ends_on - starts_on) >= timedelta(days=LONGEST):
        raise RoleRefused("A year is the longest. For something permanent, change the role.")
    reasons = warnings(new)
    if set(reasons) - set(confirmed):
        raise NeedsConfirming(reasons)
    extra = ExtraAccess.objects.create(user=user, reason=reason.strip(), starts_on=starts_on, ends_on=ends_on, given_by=by)
    # With the "View" keys the role may give already, so it keeps working if the role changes meanwhile.
    extra.permissions.set([find_key(key, user.username) for key in keys])
    when = f"from {date_format(starts_on, 'j M Y')} " if starts_on > today else ""
    notify(user, f"You have extra access {when}until {date_format(ends_on, 'j M Y')}.", reverse("core:dashboard"))
    return extra


@transaction.atomic
def stop(extra_pk, *, by):
    extra = ExtraAccess.objects.select_for_update().get(pk=extra_pk)
    if extra.stopped_at or extra.ends_on < timezone.localdate():
        raise RoleRefused("This extra access has already ended.")
    extra.stopped_at, extra.stopped_by = timezone.now(), by
    extra.save(update_fields=["stopped_at", "stopped_by"])
    notify(extra.user, "Your extra access has ended.", reverse("core:dashboard"))
    return extra
