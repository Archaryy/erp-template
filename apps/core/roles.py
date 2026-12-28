"""Changing what a role may do, from the Roles page. The rules live here, the page only shows them."""
from django.contrib.auth.models import Group
from django.db import transaction

from .admins import is_admin
from .management.commands.seed_roles import ROLES, find_key, keys_of
from .models import CompanyProfile, RoleStandard
from .role_keys import ACCESS_KEYS, KEYS, complete, warnings


class RoleRefused(Exception):
    """Why this role cannot be changed like that."""


class NeedsConfirming(RoleRefused):
    """The change gives away something serious. `reasons` says what, in plain words."""

    def __init__(self, reasons):
        super().__init__("Please confirm this change.")
        self.reasons = reasons


def is_built_in(role):
    """Comes with the template. The code and seed_roles know it by name, so it cannot be renamed or deleted."""
    return role.name in ROLES and not RoleStandard.objects.filter(role=role, own=True).exists()


def differs(role, keys=None):
    """(what a built-in role may do on top of the standard, what it may do no longer)."""
    keys = keys_of(role) if keys is None else keys
    listed = set(ROLES[role.name])
    return (keys - listed) & KEYS, (listed - keys) & KEYS


def version(keys):
    """Travels with the form, to notice that someone else changed the role in the meantime."""
    return ",".join(str(number) for number, key in enumerate(sorted(KEYS)) if key in keys)


def _one_at_a_time():
    """Two admins taking each other's key at the same moment must not both succeed."""
    CompanyProfile.load()
    CompanyProfile.objects.select_for_update().get(pk=1)


def _check_still_admin(by):
    # Runs after the change, inside the transaction: refusing undoes everything.
    # It also means that somebody can always manage users: the person who made the change.
    if not is_admin(by):
        raise RoleRefused("You would no longer be able to manage users yourself. Ask another admin to make this change.")


def _give(role, keys):
    role.permissions.set([find_key(key, role.name) for key in keys])


@transaction.atomic
def save_role(role_pk, ticked, *, by, seen, confirmed=()):
    """Give the role exactly the ticked keys (and what those need). Returns the keys that were added for them."""
    _one_at_a_time()
    role = Group.objects.select_for_update().get(pk=role_pk)
    now = keys_of(role)
    if version(now) != seen:
        raise RoleRefused("Someone else changed this role in the meantime. Look at it again, then make your change.")
    ticked = set(ticked) & KEYS
    wanted = complete(ticked)
    reasons = warnings(wanted - now)
    if set(reasons) - set(confirmed):  # each one on its own: a yes to pay is not a yes to admin
        raise NeedsConfirming(reasons)
    # Keys that are not on the page (from the admin site, or not used yet) stay as they are.
    not_shown = now - KEYS - set(ACCESS_KEYS)
    if is_built_in(role):
        # Edited before seed_roles ever noted the standard: what it has now is the standard.
        RoleStandard.objects.get_or_create(role=role, defaults={"keys": sorted(now)})
    _give(role, wanted | not_shown)
    _check_still_admin(by)
    return (wanted - ticked) & KEYS


@transaction.atomic
def reset_role(role_pk, *, by):
    """Back to what the template gives this role."""
    _one_at_a_time()
    role = Group.objects.select_for_update().get(pk=role_pk)
    if not is_built_in(role):
        raise RoleRefused("This is your own role, so there is no standard to go back to.")
    _give(role, ROLES[role.name])
    RoleStandard.objects.update_or_create(role=role, defaults={"keys": sorted(set(ROLES[role.name]))})
    _check_still_admin(by)
    return role


@transaction.atomic
def create_role(name, copy_from=None):
    role = Group.objects.create(name=name)
    RoleStandard.objects.create(role=role, own=True)
    if copy_from is not None:
        _give(role, keys_of(copy_from))
    return role


@transaction.atomic
def rename_role(role_pk, name):
    role = Group.objects.select_for_update().get(pk=role_pk)
    if is_built_in(role):
        raise RoleRefused("A built-in role keeps its name. Make a copy if you want another name.")
    role.name = name
    role.save()
    return role


@transaction.atomic
def delete_role(role_pk):
    role = Group.objects.select_for_update().get(pk=role_pk)
    if is_built_in(role):
        raise RoleRefused("A built-in role cannot be deleted. You can take everything away from it instead.")
    people = role.user_set.count()
    if people:
        raise RoleRefused(f"{people} login{'s have' if people > 1 else ' has'} this role. Give them another role first.")
    role.delete()
    return role
