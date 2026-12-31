from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Immutable trail of user activity and record modifications."""

    class Action(models.TextChoices):
        CREATE = "CREATE", "Created"
        UPDATE = "UPDATE", "Updated"
        DELETE = "DELETE", "Deleted"
        LOGIN = "LOGIN", "Signed in"
        LOGOUT = "LOGOUT", "Signed out"
        EXPORT = "EXPORT", "Exported"
        BACKUP = "BACKUP", "Backup"
        OTHER = "OTHER", "Other"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=20, choices=Action.choices, db_index=True)
    model_name = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    object_repr = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "activity log entry"
        verbose_name_plural = "activity log"

    def __str__(self):
        actor = self.user.get_username() if self.user else "System"
        return f"{actor} {self.get_action_display().lower()} {self.object_repr or self.model_name}".strip()

    @property
    def action_css(self):
        return {
            "CREATE": "success",
            "UPDATE": "info",
            "DELETE": "danger",
            "LOGIN": "neutral",
            "LOGOUT": "neutral",
            "EXPORT": "purple",
            "BACKUP": "warning",
        }.get(self.action, "neutral")
