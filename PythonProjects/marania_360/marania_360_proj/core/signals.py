from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver

from core.audit import log_activity
from core.models import AuditLog


@receiver(user_logged_in)
def record_login(sender, request, user, **kwargs):
    log_activity(
        request,
        AuditLog.Action.LOGIN,
        user=user,
        model_name="User",
        object_id=user.pk,
        object_repr=user.get_username(),
        description=f"{user.get_username()} signed in",
    )


@receiver(user_logged_out)
def record_logout(sender, request, user, **kwargs):
    if user is None:
        return
    log_activity(
        request,
        AuditLog.Action.LOGOUT,
        user=user,
        model_name="User",
        object_id=user.pk,
        object_repr=user.get_username(),
        description=f"{user.get_username()} signed out",
    )
