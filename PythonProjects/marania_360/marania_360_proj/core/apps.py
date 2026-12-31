from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Core & Audit"

    def ready(self):
        # Register login/logout audit signals.
        from core import signals  # noqa: F401
