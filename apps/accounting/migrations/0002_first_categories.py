from django.db import migrations

NAMES = ["Goods for sale", "Marketing", "Office", "Other", "Rent", "Salaries", "Tax and fees", "Travel", "Utilities"]


def add_categories(apps, schema_editor):
    """Something to start with. They can be renamed or switched off under Categories."""
    ExpenseCategory = apps.get_model("accounting", "ExpenseCategory")
    for name in NAMES:
        ExpenseCategory.objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(add_categories, migrations.RunPython.noop),
    ]
