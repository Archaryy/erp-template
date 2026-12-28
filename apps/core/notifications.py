"""Sending messages to people. Any module can use it:

    from apps.core.notifications import notify
    notify(employee.user, "Your leave was approved.", reverse("hrd:my_leave"))
"""
from django.contrib.auth.models import Permission, User
from django.db.models import Q
from django.utils import timezone

from .models import Notification


def notify(user, text, url=""):
    """Send one message. Someone without a login has no bell, so nothing happens for them."""
    if user is None:
        return None
    return Notification.objects.create(recipient=user, text=text[:200], url=url)


def people_with(key):
    """Everyone who can log in and holds this key ("app.codename"): by role, personally, or as superuser."""
    app_label, codename = key.split(".")
    permission = Permission.objects.get(content_type__app_label=app_label, codename=codename)
    return User.objects.filter(
        Q(groups__permissions=permission) | Q(user_permissions=permission) | Q(is_superuser=True), is_active=True,
    ).distinct().order_by("username")


def withdraw(user, url):
    """Take back messages whose page is no longer open to that person."""
    if user is not None:
        Notification.objects.filter(recipient=user, url=url).delete()


def mark_read(notifications):
    """Fill in read_at, once. Uses update(), so reading a message is not written to the audit log."""
    return notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
