"""Sending messages to people. Any module can use it:

    from apps.core.notifications import notify
    notify(employee.user, "Your leave was approved.", reverse("hrd:my_leave"))
"""
from django.utils import timezone

from .models import Notification


def notify(user, text, url=""):
    """Send one message. Someone without a login has no bell, so nothing happens for them."""
    if user is None:
        return None
    return Notification.objects.create(recipient=user, text=text[:200], url=url)


def withdraw(user, url):
    """Take back messages whose page is no longer open to that person."""
    if user is not None:
        Notification.objects.filter(recipient=user, url=url).delete()


def mark_read(notifications):
    """Fill in read_at, once. Uses update(), so reading a message is not written to the audit log."""
    return notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
