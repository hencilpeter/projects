"""Helpers for writing entries to the central activity log."""
from datetime import date, datetime, time
from decimal import Decimal

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
import json

from core.models import AuditLog


def _json_safe(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, models.Model):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)


def _client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_activity(
    request,
    action,
    obj=None,
    description="",
    changes=None,
    model_name=None,
    object_id=None,
    object_repr=None,
    user=None,
):
    """Create an AuditLog row. Never raises to interrupt the user's action."""
    try:
        if user is None and request is not None:
            candidate = getattr(request, "user", None)
            if candidate is not None and getattr(candidate, "is_authenticated", False):
                user = candidate

        if obj is not None:
            model_name = model_name or obj._meta.verbose_name.title()
            object_id = str(obj.pk)
            object_repr = str(obj)[:255]

        AuditLog.objects.create(
            user=user if getattr(user, "pk", None) else None,
            action=action,
            model_name=model_name or "",
            object_id=str(object_id or ""),
            object_repr=(object_repr or "")[:255],
            description=description,
            changes=_json_safe(changes or {}),
            ip_address=_client_ip(request),
        )
    except Exception:  # pragma: no cover - auditing must never break the request
        pass


def compute_changes(old_values, cleaned_data):
    """Return {field: {from, to}} for fields whose submitted value changed."""
    changes = {}
    for field, new_value in cleaned_data.items():
        if field not in old_values:
            # Non-model form fields (e.g. password) are deliberately omitted.
            continue
        old_value = old_values.get(field)
        # model_to_dict returns a primary key for ForeignKeys while cleaned_data
        # holds the related model instance; compare using the primary key.
        new_comparable = new_value.pk if isinstance(new_value, models.Model) else new_value
        old_comparable = old_value.pk if isinstance(old_value, models.Model) else old_value
        if _json_safe(old_comparable) != _json_safe(new_comparable):
            changes[field] = {"from": _json_safe(old_value), "to": _json_safe(new_comparable)}
    return changes


def pretty_changes(changes):
    """Small helper used by templates for the activity detail panel."""
    try:
        return json.dumps(changes, indent=2, cls=DjangoJSONEncoder)
    except Exception:
        return str(changes)
