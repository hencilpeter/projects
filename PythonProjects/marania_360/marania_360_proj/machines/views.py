from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Prefetch, Q, Sum
from django.shortcuts import get_object_or_404
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.generic import DetailView, ListView

from accounts.models import User
from core.mixins import RoleRequiredMixin
from core.utils import get_date_range, paginate_queryset
from core.views import AuditedCreateView, AuditedDeleteView, AuditedUpdateView
from employees.models import Employee
from machines.forms import MachineAssignmentForm, MachineForm, MachineOperationForm
from machines.models import Machine, MachineAssignment, MachineOperation
from machines.services import (
    assigned_machine_ids,
    current_assignments_queryset,
    is_operator_only,
)


# ---------------------------------------------------------------------------
# Machines
# ---------------------------------------------------------------------------
class MachineListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.OPERATOR)
    model = Machine
    template_name = "machines/machine_list.html"
    context_object_name = "machines"

    def _base_queryset(self):
        queryset = Machine.objects.all()
        if is_operator_only(self.request.user):
            queryset = queryset.filter(pk__in=assigned_machine_ids(self.request.user))
        return queryset

    def get_queryset(self):
        queryset = self._base_queryset().prefetch_related(
            Prefetch(
                "assignments",
                queryset=current_assignments_queryset(),
                to_attr="current_assignments",
            )
        )
        q = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        machine_type = self.request.GET.get("machine_type", "").strip()
        if q:
            queryset = queryset.filter(
                Q(machine_number__icontains=q)
                | Q(name__icontains=q)
                | Q(machine_type__icontains=q)
                | Q(manufacturer__icontains=q)
                | Q(location__icontains=q)
            )
        if status:
            queryset = queryset.filter(status=status)
        if machine_type:
            queryset = queryset.filter(machine_type=machine_type)
        return queryset.order_by("machine_number")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base = self._base_queryset()
        stats = base.aggregate(
            total=Count("id"),
            operational=Count("id", filter=Q(status=Machine.Status.OPERATIONAL)),
            maintenance=Count("id", filter=Q(status=Machine.Status.MAINTENANCE)),
            out_of_order=Count("id", filter=Q(status=Machine.Status.OUT_OF_ORDER)),
            idle=Count("id", filter=Q(status=Machine.Status.IDLE)),
        )
        operator_mode = is_operator_only(self.request.user)
        context.update(
            {
                "page_obj": paginate_queryset(context["machines"], self.request),
                "stats": stats,
                "can_record_operation": (
                    bool(stats["total"])
                    if operator_mode
                    else self.request.user.has_any_role(User.Role.SUPERVISOR)
                ),
                "status_choices": Machine.Status.choices,
                "machine_types": Machine.objects.exclude(machine_type="")
                .values_list("machine_type", flat=True)
                .distinct()
                .order_by("machine_type"),
                "filters": {
                    "q": self.request.GET.get("q", ""),
                    "status": self.request.GET.get("status", ""),
                    "machine_type": self.request.GET.get("machine_type", ""),
                },
                "is_operator": is_operator_only(self.request.user),
                "can_manage": self.request.user.has_any_role(User.Role.SUPERVISOR),
                "has_linked_employee": bool(getattr(self.request.user, "employee_id", None)),
            }
        )
        return context


class MachineDetailView(RoleRequiredMixin, DetailView):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.OPERATOR)
    model = Machine
    template_name = "machines/machine_detail.html"
    context_object_name = "machine"

    def get_queryset(self):
        queryset = Machine.objects.all()
        if is_operator_only(self.request.user):
            queryset = queryset.filter(pk__in=assigned_machine_ids(self.request.user))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        machine = self.object
        today = timezone.localdate()
        start = today - timedelta(days=29)

        recent_qs = MachineOperation.objects.filter(machine=machine, date__gte=start)
        totals = recent_qs.aggregate(
            operations=Count("id"),
            operating=Sum("operating_hours"),
            downtime=Sum("downtime_hours"),
            output=Sum("production_output"),
        )
        operating = totals["operating"] or Decimal("0")
        downtime = totals["downtime"] or Decimal("0")
        available = Decimal("30") * Decimal("24")
        totals["operating"] = operating
        totals["downtime"] = downtime
        totals["output"] = totals["output"] or Decimal("0")
        totals["utilisation_pct"] = round(float(operating / available * 100), 2) if available else 0
        totals["downtime_pct"] = round(float(downtime / available * 100), 2) if available else 0
        totals["available_hours"] = available
        totals["output_by_unit"] = list(
            recent_qs.values("output_unit")
            .annotate(total=Sum("production_output"))
            .order_by("output_unit")
        )

        context.update(
            {
                "current_assignments": current_assignments_queryset().filter(machine=machine),
                "assignment_history": MachineAssignment.objects.filter(machine=machine)
                .select_related("operator")
                .order_by("-assigned_date")[:12],
                "recent_operations": MachineOperation.objects.filter(machine=machine)
                .select_related("operator")
                .order_by("-date", "-id")[:12],
                "totals": totals,
                "period_start": start,
                "period_end": today,
                "can_manage": self.request.user.has_any_role(User.Role.SUPERVISOR),
                "is_admin": self.request.user.is_admin_role,
                "is_operator": is_operator_only(self.request.user),
            }
        )
        return context


class MachineCreateView(AuditedCreateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = Machine
    form_class = MachineForm
    template_name = "machines/machine_form.html"
    audit_label = "machine"
    extra_context = {
        "form_title": "Add machine",
        "form_subtitle": "Register a machine with its identification, capacity and operating status.",
    }

    def get_success_url(self):
        return reverse("machines:machine_detail", args=[self.object.pk])

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"Machine {self.object.machine_number} was added successfully.")
        return response


class MachineUpdateView(AuditedUpdateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = Machine
    form_class = MachineForm
    template_name = "machines/machine_form.html"
    audit_label = "machine"
    extra_context = {
        "form_title": "Edit machine",
        "form_subtitle": "Update machine details, status or capacity.",
    }

    def get_success_url(self):
        return reverse("machines:machine_detail", args=[self.object.pk])

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"Machine {self.object.machine_number} was updated successfully.")
        return response


class MachineDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.ADMIN,)
    model = Machine
    success_url = reverse_lazy("machines:machine_list")
    cancel_url_name = "machines:machine_list"
    audit_label = "machine"
    success_message = "Machine deleted successfully."
    protected_message = (
        "This machine has assignments or operation records and cannot be deleted. "
        "Change its status to Out of Order or Idle instead."
    )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Delete machine"
        context["delete_message"] = (
            f"Permanently delete {self.object}? Machines with assignments or operations are protected."
        )
        return context

    def get_success_url(self):
        return reverse("machines:machine_list")


# ---------------------------------------------------------------------------
# Assignments
# ---------------------------------------------------------------------------
class AssignmentListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MachineAssignment
    template_name = "machines/assignment_list.html"
    context_object_name = "assignments"

    def _filters(self):
        return {
            "q": self.request.GET.get("q", "").strip(),
            "shift": self.request.GET.get("shift", "").strip(),
            "status": self.request.GET.get("status", "current").strip() or "current",
        }

    def _base_queryset(self):
        queryset = MachineAssignment.objects.select_related("machine", "operator")
        filters = self._filters()
        q = filters["q"]
        if q:
            queryset = queryset.filter(
                Q(machine__machine_number__icontains=q)
                | Q(machine__name__icontains=q)
                | Q(operator__first_name__icontains=q)
                | Q(operator__last_name__icontains=q)
                | Q(operator__employee_id__icontains=q)
                | Q(remarks__icontains=q)
            )
        if filters["shift"]:
            queryset = queryset.filter(shift=filters["shift"])
        return queryset

    def get_queryset(self):
        queryset = self._base_queryset()
        today = timezone.localdate()
        status = self._filters()["status"]
        if status == "current":
            queryset = queryset.filter(assigned_date__lte=today).filter(
                Q(end_date__isnull=True) | Q(end_date__gte=today)
            )
        elif status == "upcoming":
            queryset = queryset.filter(assigned_date__gt=today)
        elif status == "ended":
            queryset = queryset.filter(end_date__lt=today)
        return queryset.order_by("-assigned_date", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        base = self._base_queryset()
        stats = base.aggregate(
            total=Count("id"),
            current=Count(
                "id",
                filter=Q(assigned_date__lte=today)
                & (Q(end_date__isnull=True) | Q(end_date__gte=today)),
            ),
            upcoming=Count("id", filter=Q(assigned_date__gt=today)),
            ended=Count("id", filter=Q(end_date__lt=today)),
        )
        context.update(
            {
                "page_obj": paginate_queryset(context["assignments"], self.request),
                "stats": stats,
                "filters": self._filters(),
                "shift_choices": MachineAssignment.Shift.choices,
            }
        )
        return context


class AssignmentCreateView(AuditedCreateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MachineAssignment
    form_class = MachineAssignmentForm
    template_name = "machines/assignment_form.html"
    success_url = reverse_lazy("machines:assignment_list")
    audit_label = "machine assignment"
    success_message = "Machine assignment saved successfully."
    extra_context = {
        "form_title": "Assign operator",
        "form_subtitle": "Assign an operator to a machine and shift for a date range.",
    }


class AssignmentUpdateView(AuditedUpdateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MachineAssignment
    form_class = MachineAssignmentForm
    template_name = "machines/assignment_form.html"
    success_url = reverse_lazy("machines:assignment_list")
    audit_label = "machine assignment"
    success_message = "Machine assignment updated successfully."
    extra_context = {
        "form_title": "Edit assignment",
        "form_subtitle": "Update the operator, shift or assignment period.",
    }


class AssignmentDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MachineAssignment
    success_url = reverse_lazy("machines:assignment_list")
    cancel_url_name = "machines:assignment_list"
    audit_label = "machine assignment"
    success_message = "Machine assignment removed successfully."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Remove assignment"
        context["delete_message"] = (
            f"Remove the assignment of {self.object.operator} to "
            f"{self.object.machine.machine_number} ({self.object.get_shift_display()})?"
        )
        return context

    def get_success_url(self):
        return reverse("machines:assignment_list")


# ---------------------------------------------------------------------------
# Machine operations
# ---------------------------------------------------------------------------
class OperationListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.OPERATOR)
    model = MachineOperation
    template_name = "machines/operation_list.html"
    context_object_name = "operations"

    def _role_queryset(self):
        queryset = MachineOperation.objects.select_related(
            "machine", "operator", "operator__department", "recorded_by"
        )
        self._allowed_machine_ids = None
        if is_operator_only(self.request.user):
            self._allowed_machine_ids = assigned_machine_ids(self.request.user)
            queryset = queryset.filter(machine_id__in=self._allowed_machine_ids)
        return queryset

    def get_queryset(self):
        queryset = self._role_queryset()
        q = self.request.GET.get("q", "").strip()
        machine_id = self.request.GET.get("machine", "").strip()
        operator_id = self.request.GET.get("operator", "").strip()
        shift = self.request.GET.get("shift", "").strip()
        date_from, date_to = get_date_range(self.request, default_days=30)

        if q:
            queryset = queryset.filter(
                Q(machine__machine_number__icontains=q)
                | Q(machine__name__icontains=q)
                | Q(operator__first_name__icontains=q)
                | Q(operator__last_name__icontains=q)
                | Q(operator__employee_id__icontains=q)
                | Q(downtime_reason__icontains=q)
                | Q(remarks__icontains=q)
            )
        if machine_id and machine_id.isdigit():
            queryset = queryset.filter(machine_id=machine_id)
        if operator_id and operator_id.isdigit() and not is_operator_only(self.request.user):
            queryset = queryset.filter(operator_id=operator_id)
        if shift:
            queryset = queryset.filter(shift=shift)
        if date_from:
            queryset = queryset.filter(date__gte=date_from)
        if date_to:
            queryset = queryset.filter(date__lte=date_to)

        self._date_from = date_from
        self._date_to = date_to
        return queryset.order_by("-date", "machine__machine_number", "shift")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = context["operations"]
        operator_only = is_operator_only(self.request.user)

        totals = queryset.aggregate(
            entries=Count("id"),
            operating=Sum("operating_hours"),
            downtime=Sum("downtime_hours"),
            output=Sum("production_output"),
        )
        totals["operating"] = totals["operating"] or 0
        totals["downtime"] = totals["downtime"] or 0
        totals["output"] = totals["output"] or 0
        totals["output_by_unit"] = list(
            queryset.values("output_unit")
            .annotate(total=Sum("production_output"))
            .order_by("output_unit")
        )

        machines = Machine.objects.order_by("machine_number")
        if operator_only:
            machines = machines.filter(pk__in=self._allowed_machine_ids or [])

        context.update(
            {
                "page_obj": paginate_queryset(queryset, self.request),
                "totals": totals,
                "machines": machines,
                "operators": Employee.objects.order_by("employee_id"),
                "shift_choices": MachineOperation.Shift.choices,
                "filters": {
                    "q": self.request.GET.get("q", ""),
                    "machine": self.request.GET.get("machine", ""),
                    "operator": self.request.GET.get("operator", ""),
                    "shift": self.request.GET.get("shift", ""),
                    "date_from": self._date_from,
                    "date_to": self._date_to,
                },
                "is_operator": operator_only,
                "has_linked_employee": bool(getattr(self.request.user, "employee_id", None)),
                "assigned_count": len(self._allowed_machine_ids or []) if operator_only else None,
            }
        )
        return context


class OperationFormMixin:
    """Pass the current user to the form and block operators without an employee link."""

    def dispatch(self, request, *args, **kwargs):
        if (
            request.user.is_authenticated
            and is_operator_only(request.user)
            and not getattr(request.user, "employee_id", None)
        ):
            raise PermissionDenied(
                "Your operator account is not linked to an employee record. "
                "Ask an administrator to link it before recording operations."
            )
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs


class OperationCreateView(OperationFormMixin, AuditedCreateView):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.OPERATOR)
    model = MachineOperation
    form_class = MachineOperationForm
    template_name = "machines/operation_form.html"
    success_url = reverse_lazy("machines:operation_list")
    audit_label = "machine operation"
    extra_context = {
        "form_title": "Record machine operation",
        "form_subtitle": "Log operating hours, downtime and production output for a machine and shift.",
    }

    def form_valid(self, form):
        form.instance.recorded_by = self.request.user
        if is_operator_only(self.request.user):
            form.instance.operator = self.request.user.employee
        response = super().form_valid(form)
        messages.success(self.request, "Machine operation recorded successfully.")
        return response


class OperationUpdateView(OperationFormMixin, AuditedUpdateView):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.OPERATOR)
    model = MachineOperation
    form_class = MachineOperationForm
    template_name = "machines/operation_form.html"
    success_url = reverse_lazy("machines:operation_list")
    audit_label = "machine operation"
    success_message = "Machine operation updated successfully."
    extra_context = {
        "form_title": "Edit machine operation",
        "form_subtitle": "Update hours, output, downtime or remarks for this operation record.",
    }

    def get_queryset(self):
        queryset = MachineOperation.objects.all()
        if is_operator_only(self.request.user):
            queryset = queryset.filter(machine_id__in=assigned_machine_ids(self.request.user))
        return queryset

    def form_valid(self, form):
        if is_operator_only(self.request.user):
            form.instance.operator = self.request.user.employee
        return super().form_valid(form)


class OperationDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = MachineOperation
    success_url = reverse_lazy("machines:operation_list")
    cancel_url_name = "machines:operation_list"
    audit_label = "machine operation"
    success_message = "Machine operation deleted successfully."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Delete operation record"
        context["delete_message"] = (
            f"Delete the {self.object.get_shift_display()} operation record for "
            f"{self.object.machine.machine_number} on {self.object.date:%d %b %Y}?"
        )
        return context

    def get_success_url(self):
        return reverse("machines:operation_list")
