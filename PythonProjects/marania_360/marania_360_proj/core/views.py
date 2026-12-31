import os

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import ProtectedError, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import CreateView, DeleteView, TemplateView, UpdateView

from accounts.models import User
from core.audit import compute_changes, log_activity
from core.backup import create_backup, list_backups, resolve_backup_file
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from core.utils import get_date_range, paginate_queryset


# ---------------------------------------------------------------------------
# Generic audited CRUD base views
# ---------------------------------------------------------------------------
class AuditedCreateView(RoleRequiredMixin, CreateView):
    """CreateView that writes an audit entry and a success message."""

    audit_label = None

    def form_valid(self, form):
        response = super().form_valid(form)
        label = self.audit_label or self.object._meta.verbose_name.title()
        log_activity(
            self.request,
            AuditLog.Action.CREATE,
            obj=self.object,
            description=f"Created {label}: {self.object}",
        )
        return response


class AuditedUpdateView(RoleRequiredMixin, UpdateView):
    """UpdateView that records the changed fields in the audit trail."""

    audit_label = None

    def post(self, request, *args, **kwargs):
        from django.forms.models import model_to_dict

        self._old_snapshot = model_to_dict(self.get_object())
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        changes = compute_changes(getattr(self, "_old_snapshot", {}), form.cleaned_data)
        response = super().form_valid(form)
        label = self.audit_label or self.object._meta.verbose_name.title()
        log_activity(
            self.request,
            AuditLog.Action.UPDATE,
            obj=self.object,
            description=f"Updated {label}: {self.object}",
            changes=changes,
        )
        return response


class AuditedDeleteView(RoleRequiredMixin, DeleteView):
    """DeleteView with audit logging and protection-aware error handling."""

    template_name = "includes/confirm_delete.html"
    cancel_url_name = None
    audit_label = None
    success_message = "Record deleted successfully."
    protected_message = (
        "This record cannot be deleted because other records depend on it."
    )

    def get_cancel_url(self):
        if not self.cancel_url_name:
            raise NotImplementedError("Set cancel_url_name on the delete view.")
        return reverse(self.cancel_url_name)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cancel_url"] = self.get_cancel_url()
        context.setdefault("delete_title", "Delete record")
        context.setdefault(
            "delete_message",
            "Are you sure you want to delete this record? This action cannot be undone.",
        )
        return context

    def validate_delete(self, obj):
        """Override to add business-rule guards. Return (allowed, message)."""
        return True, ""

    def form_valid(self, form):
        obj = self.get_object()
        allowed, error_message = self.validate_delete(obj)
        if not allowed:
            messages.error(self.request, error_message)
            return redirect(self.get_cancel_url())

        object_id = obj.pk
        object_repr = str(obj)
        changes = {"deleted": {"from": object_repr, "to": None}}
        try:
            response = super().form_valid(form)
        except ProtectedError:
            messages.error(self.request, self.protected_message)
            return redirect(self.get_cancel_url())

        label = self.audit_label or obj._meta.verbose_name.title()
        log_activity(
            self.request,
            AuditLog.Action.DELETE,
            model_name=obj._meta.verbose_name.title(),
            object_id=object_id,
            object_repr=object_repr,
            description=f"Deleted {label}: {object_repr}",
            changes=changes,
        )
        messages.success(self.request, self.success_message)
        return response


def health(request):
    """Lightweight liveness probe for load balancers and uptime monitors."""
    return JsonResponse({"status": "ok", "service": "MARANIA 360"})


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------
def permission_denied(request, exception=None):
    context = {"exception": exception}
    return render(request, "403.html", context, status=403)


def page_not_found(request, exception=None):
    context = {"exception": exception}
    return render(request, "404.html", context, status=404)


# ---------------------------------------------------------------------------
# Activity log (Administrator only)
# ---------------------------------------------------------------------------
class AuditLogListView(RoleRequiredMixin, TemplateView):
    allowed_roles = (User.Role.ADMIN,)
    template_name = "core/audit_log_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        logs = AuditLog.objects.select_related("user").all()

        q = self.request.GET.get("q", "").strip()
        action = self.request.GET.get("action", "").strip()
        model_name = self.request.GET.get("model", "").strip()
        user_id = self.request.GET.get("user", "").strip()
        date_from, date_to = get_date_range(self.request, default_month=True)

        if q:
            logs = logs.filter(
                Q(description__icontains=q)
                | Q(object_repr__icontains=q)
                | Q(user__username__icontains=q)
                | Q(user__first_name__icontains=q)
                | Q(user__last_name__icontains=q)
            )
        if action:
            logs = logs.filter(action=action)
        if model_name:
            logs = logs.filter(model_name=model_name)
        if user_id and user_id.isdigit():
            logs = logs.filter(user_id=user_id)
        if date_from:
            logs = logs.filter(created_at__date__gte=date_from)
        if date_to:
            logs = logs.filter(created_at__date__lte=date_to)

        context.update(
            {
                "page_obj": paginate_queryset(logs, self.request),
                "total_logs": logs.count(),
                "actions": AuditLog.Action.choices,
                "models": AuditLog.objects.exclude(model_name="")
                .values_list("model_name", flat=True)
                .distinct()
                .order_by("model_name"),
                "users": User.objects.order_by("username"),
                "filters": {
                    "q": q,
                    "action": action,
                    "model": model_name,
                    "user": user_id,
                    "date_from": date_from,
                    "date_to": date_to,
                },
            }
        )
        return context


# ---------------------------------------------------------------------------
# Backups (Administrator only)
# ---------------------------------------------------------------------------
class BackupListView(RoleRequiredMixin, TemplateView):
    allowed_roles = (User.Role.ADMIN,)
    template_name = "core/backup_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["backups"] = list_backups()
        context["backup_dir"] = str(os.fspath(settings.BACKUP_DIR))
        context["retention_days"] = settings.BACKUP_RETENTION_DAYS
        context["latest"] = context["backups"][0] if context["backups"] else None
        return context


class BackupCreateView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.ADMIN,)

    def post(self, request, *args, **kwargs):
        try:
            path = create_backup()
        except Exception as exc:  # noqa: BLE001 - display the real reason to admin
            messages.error(request, f"Backup failed: {exc}")
        else:
            log_activity(
                request,
                AuditLog.Action.BACKUP,
                model_name="Database",
                object_repr=path.name,
                description=f"Created database backup {path.name}",
            )
            messages.success(request, f"Backup created: {path.name}")
        return redirect("backup_list")


class BackupDownloadView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.ADMIN,)

    def get(self, request, name, *args, **kwargs):
        path = resolve_backup_file(name)
        if path is None:
            raise Http404("Backup not found.")
        return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)


class BackupDeleteView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.ADMIN,)

    def post(self, request, name, *args, **kwargs):
        path = resolve_backup_file(name)
        if path is None:
            raise Http404("Backup not found.")
        path.unlink(missing_ok=True)
        log_activity(
            request,
            AuditLog.Action.DELETE,
            model_name="Database Backup",
            object_repr=name,
            description=f"Deleted database backup {name}",
        )
        messages.success(request, f"Backup removed: {name}")
        return redirect("backup_list")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from core.dashboard import build_dashboard_context

        context.update(build_dashboard_context(self.request.user))
        return context
