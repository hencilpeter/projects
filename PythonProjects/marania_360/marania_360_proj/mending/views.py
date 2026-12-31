from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import DetailView, ListView

from accounts.models import User
from core.audit import log_activity
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from core.utils import get_date_range, paginate_queryset
from core.views import AuditedCreateView, AuditedDeleteView, AuditedUpdateView
from employees.models import Employee
from mending.forms import MendingActivityForm
from mending.models import MendingActivity


def _safe_next(request, default_url):
    candidate = request.POST.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return default_url


class MendingListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MendingActivity
    template_name = "mending/mending_list.html"
    context_object_name = "activities"

    def get_queryset(self):
        queryset = MendingActivity.objects.select_related("assigned_to", "created_by")
        q = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        employee = self.request.GET.get("employee", "").strip()
        date_from, date_to = get_date_range(self.request, default_days=30)

        if q:
            queryset = queryset.filter(
                Q(lot_number__icontains=q)
                | Q(description__icontains=q)
                | Q(notes__icontains=q)
                | Q(assigned_to__first_name__icontains=q)
                | Q(assigned_to__last_name__icontains=q)
                | Q(assigned_to__employee_id__icontains=q)
            )
        if status:
            queryset = queryset.filter(status=status)
        if employee and employee.isdigit():
            queryset = queryset.filter(assigned_to_id=employee)
        if date_from:
            queryset = queryset.filter(work_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(work_date__lte=date_to)

        self._date_from = date_from
        self._date_to = date_to
        return queryset.order_by("-work_date", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = context["activities"]
        summary = queryset.aggregate(
            total=Count("id"),
            pending=Count("id", filter=Q(status=MendingActivity.Status.PENDING)),
            in_progress=Count("id", filter=Q(status=MendingActivity.Status.IN_PROGRESS)),
            completed=Count("id", filter=Q(status=MendingActivity.Status.COMPLETED)),
            cancelled=Count("id", filter=Q(status=MendingActivity.Status.CANCELLED)),
            quantity_assigned=Sum("quantity_assigned"),
            quantity_completed=Sum("quantity_completed"),
        )
        for key in ("quantity_assigned", "quantity_completed"):
            summary[key] = summary[key] or 0
        summary["completion_rate"] = (
            round(summary["completed"] / summary["total"] * 100, 1) if summary["total"] else 0
        )

        context.update(
            {
                "page_obj": paginate_queryset(queryset, self.request),
                "summary": summary,
                "employees": Employee.objects.order_by("employee_id"),
                "status_choices": MendingActivity.Status.choices,
                "filters": {
                    "q": self.request.GET.get("q", ""),
                    "status": self.request.GET.get("status", ""),
                    "employee": self.request.GET.get("employee", ""),
                    "date_from": self._date_from,
                    "date_to": self._date_to,
                },
            }
        )
        return context


class MendingDetailView(RoleRequiredMixin, DetailView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MendingActivity
    template_name = "mending/mending_detail.html"
    context_object_name = "activity"

    def get_queryset(self):
        return MendingActivity.objects.select_related("assigned_to", "created_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["history"] = AuditLog.objects.filter(
            model_name=MendingActivity._meta.verbose_name.title(),
            object_id=str(self.object.pk),
        ).select_related("user")
        return context


class MendingCreateView(AuditedCreateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MendingActivity
    form_class = MendingActivityForm
    template_name = "mending/mending_form.html"
    audit_label = "mending activity"
    extra_context = {
        "form_title": "Assign mending work",
        "form_subtitle": "Record the mending activity, assign it to an employee and track its progress.",
    }

    def get_success_url(self):
        return reverse("mending:mending_detail", args=[self.object.pk])

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, "Mending activity created successfully.")
        return response


class MendingUpdateView(AuditedUpdateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MendingActivity
    form_class = MendingActivityForm
    template_name = "mending/mending_form.html"
    audit_label = "mending activity"
    success_message = "Mending activity updated successfully."
    extra_context = {
        "form_title": "Edit mending activity",
        "form_subtitle": "Update assignment, status, timestamps, quantities or notes.",
    }

    def get_success_url(self):
        return reverse("mending:mending_detail", args=[self.object.pk])


class MendingDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MendingActivity
    success_url = reverse_lazy("mending:mending_list")
    cancel_url_name = "mending:mending_list"
    audit_label = "mending activity"
    success_message = "Mending activity deleted successfully."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Delete mending activity"
        context["delete_message"] = (
            f"Delete the mending activity for {self.object.assigned_to} on "
            f"{self.object.work_date:%d %b %Y}? This cannot be undone."
        )
        return context

    def get_success_url(self):
        return reverse("mending:mending_list")


class MendingStartView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.SUPERVISOR,)

    def post(self, request, pk, *args, **kwargs):
        activity = get_object_or_404(MendingActivity, pk=pk)
        default_url = reverse("mending:mending_detail", args=[activity.pk])
        if activity.status != MendingActivity.Status.PENDING:
            messages.info(request, "Only pending mending work can be started.")
            return redirect(_safe_next(request, default_url))

        activity.status = MendingActivity.Status.IN_PROGRESS
        activity.started_at = activity.started_at or timezone.now()
        activity.save(update_fields=["status", "started_at", "updated_at"])
        log_activity(
            request,
            AuditLog.Action.UPDATE,
            obj=activity,
            description=f"Started mending activity {activity}",
            changes={"status": {"from": "PENDING", "to": "IN_PROGRESS"}},
        )
        messages.success(request, "Mending work marked as In Progress.")
        return redirect(_safe_next(request, default_url))


class MendingCompleteView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.SUPERVISOR,)

    def post(self, request, pk, *args, **kwargs):
        activity = get_object_or_404(MendingActivity, pk=pk)
        default_url = reverse("mending:mending_detail", args=[activity.pk])
        if activity.status == MendingActivity.Status.COMPLETED:
            messages.info(request, "This mending work is already completed.")
            return redirect(_safe_next(request, default_url))
        if activity.status == MendingActivity.Status.CANCELLED:
            messages.error(request, "Cancelled mending work cannot be completed.")
            return redirect(_safe_next(request, default_url))

        now = timezone.now()
        previous_status = activity.status
        activity.status = MendingActivity.Status.COMPLETED
        activity.started_at = activity.started_at or now
        activity.completed_at = now
        activity.quantity_completed = activity.quantity_assigned
        activity.save(
            update_fields=[
                "status",
                "started_at",
                "completed_at",
                "quantity_completed",
                "updated_at",
            ]
        )
        log_activity(
            request,
            AuditLog.Action.UPDATE,
            obj=activity,
            description=f"Completed mending activity {activity}",
            changes={"status": {"from": previous_status, "to": "COMPLETED"}},
        )
        messages.success(request, "Mending work marked as Completed.")
        return redirect(_safe_next(request, default_url))
