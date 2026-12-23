# Reconstructed migration (already applied in database)
from django.db import migrations, models


def copy_invoice_number(apps, schema_editor):
    TransportationDetails = apps.get_model('marania_invoice_app', 'TransportationDetails')
    for row in TransportationDetails.objects.all():
        if getattr(row, 'invoice_id', None):
            row.invoice_number = row.invoice_id
            row.save(update_fields=['invoice_number'])


def copy_invoice_number_back(apps, schema_editor):
    TransportationDetails = apps.get_model('marania_invoice_app', 'TransportationDetails')
    for row in TransportationDetails.objects.all():
        if row.invoice_number:
            row.invoice_id = row.invoice_number
            row.save(update_fields=['invoice_id'])


class Migration(migrations.Migration):

    dependencies = [
        ('marania_invoice_app', '0122_transportation_details'),
    ]

    operations = [
        migrations.AddField(
            model_name='transportationdetails',
            name='invoice_number',
            field=models.CharField(blank=True, db_index=True, max_length=50, null=True),
        ),
        migrations.RunPython(copy_invoice_number, copy_invoice_number_back),
        migrations.RemoveField(
            model_name='transportationdetails',
            name='invoice',
        ),
    ]
