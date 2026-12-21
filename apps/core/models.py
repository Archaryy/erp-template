import calendar

from django.db import models
from django.conf import settings


class ModuleAccess(models.Model):
    """Holds permissions only. It never creates a database table."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("access_hrd", "Can open the HRD module"),
            ("access_sales", "Can open the Sales module"),
            ("access_marketing", "Can open the Marketing module"),
            ("manage_users", "Can manage users and roles"),
        ]


class CompanyProfile(models.Model):
    """One row only: the company using this ERP."""

    name = models.CharField(max_length=200, default="My Company")
    currency = models.CharField(max_length=3, default="USD", help_text="3-letter code, e.g. USD, IDR, EUR")
    timezone = models.CharField(max_length=50, default="UTC", help_text="e.g. Asia/Jakarta, Europe/London")
    fiscal_year_start_month = models.PositiveSmallIntegerField(
        default=1,
        choices=[(i, calendar.month_name[i]) for i in range(1, 13)],
    )
    allow_self_approval = models.BooleanField(
        default=False,
        help_text="Let approvers approve their own leave (for very small companies).",
    )
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1  # always the same single row
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return self.name
    
class AuditLog(models.Model):
    """One row per change: who did what, to which record, and what changed."""

    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"
    ACTION_CHOICES = [(CREATED, "Created"), (UPDATED, "Updated"), (DELETED, "Deleted")]

    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    model_name = models.CharField(max_length=100)
    object_id = models.CharField(max_length=64)
    object_repr = models.CharField(max_length=200)
    changes = models.JSONField(default=dict, blank=True)  # {"field": [old, new]}

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.action} {self.model_name} {self.object_repr}"


class Notification(models.Model):
    """One message for one person. Unread until read_at is filled in."""

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    text = models.CharField(max_length=200)
    url = models.CharField(max_length=200, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    @property
    def is_read(self):
        return self.read_at is not None

    def __str__(self):
        return f"{self.recipient}: {self.text}"
