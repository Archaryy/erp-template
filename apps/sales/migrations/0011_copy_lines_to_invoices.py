from django.db import migrations


def copy_lines(apps, schema_editor):
    """Until now an invoice showed its quote's lines and tax rate; from here on it keeps its own."""
    Invoice = apps.get_model("sales", "Invoice")
    InvoiceLine = apps.get_model("sales", "InvoiceLine")
    for invoice in Invoice.objects.select_related("quote").iterator():
        Invoice.objects.filter(pk=invoice.pk).update(tax_rate=invoice.quote.tax_rate)
        InvoiceLine.objects.bulk_create([
            InvoiceLine(
                invoice=invoice, product_id=line.product_id, description=line.description,
                quantity=line.quantity, unit_price=line.unit_price,
            )
            for line in invoice.quote.lines.order_by("id")
        ])


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0010_invoice_lines_and_rebilling"),
    ]

    operations = [
        migrations.RunPython(copy_lines, migrations.RunPython.noop),
    ]
