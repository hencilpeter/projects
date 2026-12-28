from django.apps import AppConfig


class MaraniaInvoiceAppConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'marania_invoice_app'

    def ready(self):
        from . import auto_backup

        auto_backup.register_change_tracking()
