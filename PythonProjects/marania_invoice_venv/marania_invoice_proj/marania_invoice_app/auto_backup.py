"""Automatic backup change tracking and backup helpers."""
import os
import re
import threading

from django.apps import apps
from django.conf import settings as django_settings
from django.db.models import F
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.utils import timezone

# Backup bookkeeping and login/audit logs are not counted as business changes.
EXCLUDED_CHANGE_MODELS = {"BackupState", "AuditLog", "BackupSettings"}

DEFAULT_BACKUP_LOCATION = "uploads"
DEFAULT_JSON_FILENAME_FORMAT = "marania_backup_json_{timestamp}"
DEFAULT_CSV_FILENAME_FORMAT = "marania_backup_csv_{timestamp}"
DEFAULT_TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S"

_backup_lock = threading.RLock()


def get_backup_state():
    from .models import BackupState

    state, _created = BackupState.objects.get_or_create(pk=1)
    return state


def get_backup_settings():
    from .models import BackupSettings

    obj, _created = BackupSettings.objects.get_or_create(pk=1)
    return obj


def resolve_backup_location(backup_settings_obj=None):
    cfg = backup_settings_obj or get_backup_settings()
    location = (cfg.backup_location or DEFAULT_BACKUP_LOCATION).strip() or DEFAULT_BACKUP_LOCATION
    if not os.path.isabs(location):
        location = os.path.join(django_settings.BASE_DIR, location)
    return os.path.abspath(location)


def render_backup_filename(fmt, export_format, timestamp_format=None, backup_type="", dt=None):
    dt = dt or timezone.localtime()
    tf = timestamp_format or DEFAULT_TIMESTAMP_FORMAT
    try:
        timestamp = dt.strftime(tf)
    except Exception:
        timestamp = dt.strftime(DEFAULT_TIMESTAMP_FORMAT)
    context = {
        "timestamp": timestamp,
        "date": dt.strftime("%Y%m%d"),
        "time": dt.strftime("%H%M%S"),
        "format": export_format,
        "type": backup_type or "",
    }
    try:
        name = str(fmt or "").format(**context)
    except Exception:
        name = f"marania_backup_{export_format}_{timestamp}"
    name = name.strip()
    if name.lower().endswith(".zip"):
        name = name[:-4]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    if not name:
        name = f"marania_backup_{export_format}_{timestamp}"
    return name


def validate_filename_format(fmt, export_format, timestamp_format):
    """Validate filename format; returns (cleaned_without_zip, error_message)."""
    if not (fmt or "").strip():
        return None, f"{export_format.upper()} filename format is required."
    dt = timezone.localtime()
    tf = (timestamp_format or "").strip() or DEFAULT_TIMESTAMP_FORMAT
    try:
        timestamp = dt.strftime(tf)
    except Exception as exc:
        return None, f"Invalid timestamp format: {exc}"
    context = {
        "timestamp": timestamp,
        "date": dt.strftime("%Y%m%d"),
        "time": dt.strftime("%H%M%S"),
        "format": export_format,
        "type": "",
    }
    try:
        raw = fmt.format(**context)
    except KeyError as exc:
        return None, f"Unknown token {exc}. Allowed tokens: {{timestamp}}, {{date}}, {{time}}, {{format}}, {{type}}."
    except Exception as exc:
        return None, f"Invalid {export_format.upper()} filename format: {exc}"
    if any(ch in '<>:"/\\|?*' for ch in raw) or any(ord(ch) < 32 for ch in raw):
        return None, f"{export_format.upper()} filename format produces invalid filename characters."
    cleaned = raw.strip()
    if cleaned.lower().endswith(".zip"):
        cleaned = cleaned[:-4]
    cleaned = cleaned.strip(" .")
    if not cleaned:
        return None, f"{export_format.upper()} filename format produces an empty filename."
    return cleaned, None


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
                filename, path = _build_full_backup_zip(fmt, backup_type=backup_type)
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
        backup_settings_obj = get_backup_settings()
        if not backup_settings_obj.auto_backup_enabled:
            return None
    except Exception:
        pass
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
