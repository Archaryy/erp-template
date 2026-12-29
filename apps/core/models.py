import calendar
import os
import uuid

from django.db import models
from django.conf import settings
from django.core.validators import RegexValidator
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType

from . import branding, clock


class ModuleAccess(models.Model):
    """Holds permissions only. It never creates a database table."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("access_hrd", "Can open the HRD module"),
            ("access_sales", "Can open the Sales module"),
            ("access_marketing", "Can open the Marketing module"),
            ("access_stock", "Can open the Stock module"),
            ("access_purchasing", "Can open the Purchasing module"),
            ("access_accounting", "Can open the Accounting module"),
            ("manage_users", "Can manage users and roles"),
        ]


class RoleStandard(models.Model):
    """What seed_roles last gave a role. Comparing the next list with this one shows what is new
    in the template, so changes made on the Roles page survive an update."""

    role = models.OneToOneField("auth.Group", on_delete=models.CASCADE, related_name="standard")
    keys = models.JSONField(default=list, blank=True)
    own = models.BooleanField(default=False, help_text="Made on the Roles page. seed_roles never touches it.")

    def __str__(self):
        return str(self.role)


class ExtraAccess(models.Model):
    """Something one person may do on top of their role, for a while. It counts by date, so it ends
    by itself. Never edited: stop it and give a new one, so the history stays true."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="extra_access")
    permissions = models.ManyToManyField("auth.Permission", related_name="+")
    reason = models.CharField(max_length=200)
    starts_on = models.DateField()
    ends_on = models.DateField(help_text="The last day it counts.")
    given_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    stopped_at = models.DateTimeField(null=True, blank=True)
    stopped_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-ends_on", "-pk"]
        verbose_name_plural = "extra access"
        constraints = [
            models.CheckConstraint(condition=models.Q(ends_on__gte=models.F("starts_on")), name="extra_access_ends_after_it_starts"),
        ]

    def __str__(self):
        return f"{self.user}: extra access {self.starts_on} to {self.ends_on}"


class CompanyProfile(models.Model):
    """One row only: the company using this ERP."""

    name = models.CharField(max_length=200, default="My Company")
    currency = models.CharField(max_length=3, default="USD", help_text="3-letter code, e.g. USD, IDR, EUR",
                                validators=[RegexValidator(r"^[A-Z]{3}\Z", "Use a 3-letter code, e.g. USD, IDR, EUR.")])
    timezone = models.CharField(max_length=50, default=clock.default_timezone, validators=[clock.validate_timezone],
                                help_text="Decides what \"today\" is and how times are shown, e.g. for attendance.")
    # Used by the yearly report in Accounting.
    fiscal_year_start_month = models.PositiveSmallIntegerField(
        default=1,
        choices=[(i, calendar.month_name[i]) for i in range(1, 13)],
    )
    allow_self_approval = models.BooleanField(
        default=False,
        help_text="Let approvers approve their own leave (for very small companies).",
    )
    logo = models.FileField(
        upload_to=branding.logo_path, blank=True,
        help_text="PNG or JPEG, up to 1 MB. Shown in the top bar, on the login page and on printed documents.",
    )
    setup_done = models.BooleanField(
        default=False, help_text="Set when an admin finishes the setup wizard. Until then, admins land on it after logging in.",
    )
    is_demo = models.BooleanField(
        default=False, editable=False,
        help_text="This whole database is a public demo and is wiped every night. Only reset_demo sets it, and only on an empty database.",
    )
    modules_off = models.JSONField(default=list, blank=True, help_text="Keys of switched-off modules, e.g. [\"marketing\"].")
    brand_colour = models.CharField(
        max_length=7, blank=True, validators=[branding.validate_brand_colour],
        help_text="Top bar colour, e.g. #1e3a8a. Must be dark enough for white text. Leave empty for the default.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def logo_filename(self):
        return os.path.basename(self.logo.name) if self.logo else ""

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


def _attachment_path(instance, filename):
    """A random name on disk: nobody can guess it, and two "cv.pdf" files never collide."""
    return f"attachments/{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()}"


class Attachment(models.Model):
    """A file attached to any record (an employee, a candidate, ...). Downloaded only through
    the attachment views, which check that you may see the record it belongs to."""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    record = GenericForeignKey("content_type", "object_id")
    file = models.FileField(upload_to=_attachment_path)
    original_name = models.CharField(max_length=255)
    size = models.PositiveIntegerField()  # bytes
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return self.original_name


class TemporaryPassword(models.Model):
    """This person's password was chosen by someone else (an admin or HR).
    While this row exists they must pick their own before using the app.
    Changing the password through the Password page deletes it."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="temporary_password")
    set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user}: must choose a new password"
