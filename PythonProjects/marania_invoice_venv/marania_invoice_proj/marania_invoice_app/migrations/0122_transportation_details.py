# Reconstructed migration (already applied in database)
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('marania_invoice_app', '0121_ewaybill_config_all_parameters'),
    ]

    operations = [
        migrations.CreateModel(
            name='TransportationDetails',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('transportation_type', models.CharField(choices=[('COMPANY', 'Company to Transporter'), ('MAIN', 'Main Transportation'), ('LOCAL', 'Transporter to Customer')], help_text='Transportation Type (mandatory)', max_length=10)),
                ('transporter_gst', models.CharField(blank=True, max_length=15, null=True)),
                ('delivery_place', models.CharField(blank=True, max_length=255, null=True)),
                ('vehicle_type', models.CharField(blank=True, max_length=50, null=True)),
                ('vehicle_number', models.CharField(blank=True, max_length=20, null=True)),
                ('invoice', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='transportation_details', to='marania_invoice_app.invoice', to_field='invoice_number')),
            ],
            options={
                'ordering': ['id'],
            },
        ),
    ]
