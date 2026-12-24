from django.db import migrations

PAY_FIELDS = {"base_salary", "allowances", "deductions", "note"}


def hide_old_pay(apps, schema_editor):
    """Payslip entries written before pay was hidden still show the figures. This can't be undone."""
    AuditLog = apps.get_model("core", "AuditLog")
    for log in AuditLog.objects.filter(model_name="Payslip").iterator():
        found = PAY_FIELDS & log.changes.keys()
        if found:
            log.changes.update({field: ["***", "***"] for field in found})
            log.save(update_fields=["changes"])


class Migration(migrations.Migration):

    dependencies = [
        ("hrd", "0017_payslip_database_checks"),
        ("core", "0003_auditlog"),
    ]

    operations = [
        migrations.RunPython(hide_old_pay, migrations.RunPython.noop),
    ]
