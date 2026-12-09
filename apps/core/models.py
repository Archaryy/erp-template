import calendar

from django.db import models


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