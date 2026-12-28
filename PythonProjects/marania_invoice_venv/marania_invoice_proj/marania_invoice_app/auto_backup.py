"""Automatic backup change tracking and backup helpers."""
import os
import threading

from django.apps import apps
from django.db.models import F
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.utils import timezone

# Backup bookkeeping and login/audit logs are not counted as business changes.
EXCLUDED_CHANGE_MODELS = {"BackupState", "AuditLog"}

_backup_lock = threading.RLock()


def get_backup_state():
    from .models import BackupState

    state, _created = BackupState.objects.get_or_create(pk=1)
    return state


def bump_pending_changes():
    from .models import BackupState

    updated = BackupState.objects.filter(pk=1).update(
        pending_changes=F("pending_changes") + 1
    )
    if not updated:
        BackupState.objects.get_or_create(pk=1)
        BackupState.objects.filter(pk=1).update(
            pending_changes=F("pending_changes") + 1
        )


def _on_model_change(sender, **kwargs):
    try:
        if sender._meta.app_label != "marania_invoice_app":
            return
        if sender.__name__ in EXCLUDED_CHANGE_MODELS:
            return
        if kwargs.get("raw"):
            return
        bump_pending_changes()
    except Exception:
        # Tracking must never break normal application writes.
        pass


def _on_m2m_change(sender, instance, action, **kwargs):
    try:
        if action not in ("post_add", "post_remove", "post_clear"):
            return
        if instance._meta.app_label != "marania_invoice_app":
            return
        if instance.__class__.__name__ in EXCLUDED_CHANGE_MODELS:
            return
        bump_pending_changes()
    except Exception:
        pass


def register_change_tracking():
    """Connect change-tracking signals once for every business model."""
    for model in apps.get_app_config("marania_invoice_app").get_models():
        if model.__name__ in EXCLUDED_CHANGE_MODELS:
            continue
        post_save.connect(
            _on_model_change,
            sender=model,
            dispatch_uid=f"auto_backup_post_save_{model._meta.label_lower}",
        )
        post_delete.connect(
            _on_model_change,
            sender=model,
            dispatch_uid=f"auto_backup_post_delete_{model._meta.label_lower}",
        )
    m2m_changed.connect(
        _on_m2m_change,
        dispatch_uid="auto_backup_m2m_changed",
        weak=False,
    )


def create_full_backup(user=None, backup_type="manual"):
    """Create verified full JSON + CSV backups and reset pending changes."""
    with _backup_lock:
        from .views import _build_full_backup_zip

        backup_files = []
        try:
            for fmt in ("json", "csv"):
                filename, path = _build_full_backup_zip(fmt)
                backup_files.append((filename, path))
            for filename, path in backup_files:
                if not os.path.exists(path) or os.path.getsize(path) <= 0:
                    raise RuntimeError(f"Backup file {filename} was not created correctly.")
        except Exception:
            for _filename, path in backup_files:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass
            raise

        filenames = [fn for fn, _path in backup_files]
        now = timezone.now()
        try:
            username = user.get_username() if user is not None and getattr(user, "is_authenticated", False) else ""
        except Exception:
            username = ""
        update_values = {
            "pending_changes": 0,
            "last_backup_at": now,
            "last_backup_filename": ", ".join(filenames),
            "last_backup_by": username,
            "last_backup_type": backup_type,
            "updated_at": now,
        }
        if backup_type == "auto":
            update_values["last_auto_backup_date"] = timezone.localdate()
        from .models import BackupState

        BackupState.objects.get_or_create(pk=1)
        BackupState.objects.filter(pk=1).update(**update_values)
        return filenames


def maybe_run_daily_backup(request):
    """Run at most one automatic backup per day when pending changes exist."""
    try:
        state = get_backup_state()
    except Exception:
        return None
    if state.pending_changes <= 0:
        return None
    today = timezone.localdate()
    if state.last_auto_backup_date == today:
        return None
    if not _backup_lock.acquire(blocking=False):
        return None
    try:
        from .models import BackupState

        state.refresh_from_db()
        if state.pending_changes <= 0 or state.last_auto_backup_date == today:
            return None
        try:
            filenames = create_full_backup(
                user=getattr(request, "user", None), backup_type="auto"
            )
            try:
                from django.contrib import messages

                messages.success(
                    request,
                    f"Automatic daily backup completed ({', '.join(filenames)}).",
                )
            except Exception:
                pass
            return filenames
        except Exception as exc:
            # Avoid retrying on every request all day after a failure.
            BackupState.objects.filter(pk=1).update(last_auto_backup_date=today)
            try:
                from django.contrib import messages

                messages.warning(
                    request,
                    f"Automatic daily backup failed: {exc}. Pending changes were kept.",
                )
            except Exception:
                pass
            return None
    finally:
        _backup_lock.release()
