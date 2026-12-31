from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.urls import reverse, reverse_lazy
from django.views.generic import DetailView, ListView, TemplateView

from accounts.models import User
from attendance.models import Attendance
from bobbins.models import BobbinTransaction
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from core.utils import paginate_queryset
from core.views import (
    AuditedCreateView,
    AuditedDeleteView,
    AuditedUpdateView,
)
from employees.forms import DepartmentForm, EmployeeForm
from employees.models import Department, Employee
from machines.models import MachineAssignment, MachineOperation
from mending.models import MendingActivity


class EmployeeListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.STAFF)
    model = Employee
    template_name = "employees/employee_list.html"
    context_object_name = "employees"

    def get_queryset(self):
        queryset = Employee.objects.select_related("department")
        q = self.request.GET.get("q", "").strip()
        department = self.request.GET.get("department", "").strip()
        status = self.request.GET.get("status", "").strip()

        if q:
            queryset = queryset.filter(
                Q(employee_id__icontains=q)
                | Q(first_name__icontains=q)
                | Q(last_name__icontains=q)
                | Q(phone__icontains=q)
                | Q(email__icontains=q)
                | Q(designation__icontains=q)
            )
        if department and department.isdigit():
            queryset = queryset.filter(department_id=department)
        if status:
            queryset = queryset.filter(status=status)
        return queryset.order_by("employee_id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base = Employee.objects.all()
        q = self.request.GET.get("q", "").strip()
        department = self.request.GET.get("department", "").strip()
        if q:
            base = base.filter(
                Q(employee_id__icontains=q)
                | Q(first_name__icontains=q)
                | Q(last_name__icontains=q)
                | Q(phone__icontains=q)
                | Q(email__icontains=q)
                | Q(designation__icontains=q)
            )
        if department and department.isdigit():
            base = base.filter(department_id=department)

        context.update(
            {
                "page_obj": paginate_queryset(context["employees"], self.request),
                "total_employees": Employee.objects.count(),
                "filtered_total": base.count(),
                "active_count": base.filter(status=Employee.Status.ACTIVE).count(),
                "on_leave_count": base.filter(status=Employee.Status.ON_LEAVE).count(),
                "departments": Department.objects.order_by("name"),
                "status_choices": Employee.Status.choices,
                "filters": {
                    "q": q,
                    "department": department,
                    "status": self.request.GET.get("status", ""),
                },
            }
        )
        return context


class EmployeeDetailView(RoleRequiredMixin, DetailView):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.STAFF)
    model = Employee
    template_name = "employees/employee_detail.html"
    context_object_name = "employee"

    def get_queryset(self):
        return Employee.objects.select_related("department", "user_account")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        employee = self.object

        attendance = list(
            Attendance.objects.filter(employee=employee)
            .prefetch_related("punches")
            .order_by("-date")[:10]
        )
        context.update(
            {
                "attendances": attendance,
                "attendance_totals": {
                    "records": Attendance.objects.filter(employee=employee).count(),
                    "present": Attendance.objects.filter(
                        employee=employee,
                        status__in=[
                            Attendance.Status.PRESENT,
                            Attendance.Status.LATE,
                            Attendance.Status.HALF_DAY,
                        ],
                    ).count(),
                },
                "assignments": MachineAssignment.objects.filter(operator=employee)
                .select_related("machine")
                .order_by("-assigned_date")[:10],
                "operations": MachineOperation.objects.filter(operator=employee)
                .select_related("machine")
                .order_by("-date")[:10],
                "bobbin_transactions": BobbinTransaction.objects.filter(employee=employee)
                .select_related("machine")
                .order_by("-transaction_date", "-id")[:10],
                "mending_activities": MendingActivity.objects.filter(assigned_to=employee)
                .order_by("-work_date", "-id")[:10],
                "activity_history": AuditLog.objects.filter(
                    model_name="Employee", object_id=str(employee.pk)
                ).select_related("user")[:15],
                "bobbin_outstanding": BobbinTransaction.outstanding_for(employee.pk),
            }
        )
        return context


class EmployeeCreateView(AuditedCreateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = Employee
    form_class = EmployeeForm
    template_name = "employees/employee_form.html"
    audit_label = "employee"
    extra_context = {
        "form_title": "Add employee",
        "form_subtitle": "Create a new employee record with personal and employment details.",
    }

    def get_success_url(self):
        return reverse("employees:employee_detail", args=[self.object.pk])

    def form_valid(self, form):
        response = super().form_valid(form)
        from django.contrib import messages

        messages.success(self.request, f"Employee {self.object} was added successfully.")
        return response


class EmployeeUpdateView(AuditedUpdateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = Employee
    form_class = EmployeeForm
    template_name = "employees/employee_form.html"
    audit_label = "employee"
    extra_context = {
        "form_title": "Edit employee",
        "form_subtitle": "Update personal, contact or employment details.",
    }

    def get_success_url(self):
        return reverse("employees:employee_detail", args=[self.object.pk])

    def form_valid(self, form):
        response = super().form_valid(form)
        from django.contrib import messages

        messages.success(self.request, f"Employee {self.object} was updated successfully.")
        return response


class EmployeeDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.ADMIN,)
    model = Employee
    success_url = reverse_lazy("employees:employee_list")
    cancel_url_name = "employees:employee_list"
    audit_label = "employee"
    success_message = "Employee deleted successfully."
    protected_message = (
        "This employee has attendance, production, bobbin or mending records and "
        "cannot be deleted. Set their employment status to Resigned or Terminated instead."
    )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Delete employee"
        context["delete_message"] = (
            f"Permanently delete {self.object}? Employees with any activity history "
            "are protected and cannot be deleted."
        )
        return context

    def get_success_url(self):
        return reverse("employees:employee_list")


# ---------------------------------------------------------------------------
# Departments (Administrator only)
# ---------------------------------------------------------------------------
class DepartmentListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.ADMIN,)
    model = Department
    template_name = "employees/department_list.html"
    context_object_name = "departments"

    def get_queryset(self):
        queryset = Department.objects.annotate(employee_count=Count("employees"))
        q = self.request.GET.get("q", "").strip()
        if q:
            queryset = queryset.filter(
                Q(name__icontains=q) | Q(code__icontains=q) | Q(description__icontains=q)
            )
        return queryset.order_by("name")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_obj"] = paginate_queryset(context["departments"], self.request)
        context["filters"] = {"q": self.request.GET.get("q", "")}
        return context


class DepartmentCreateView(AuditedCreateView):
    allowed_roles = (User.Role.ADMIN,)
    model = Department
    form_class = DepartmentForm
    template_name = "employees/department_form.html"
    success_url = reverse_lazy("employees:department_list")
    audit_label = "department"
    success_message = "Department created successfully."
    extra_context = {
        "form_title": "Add department",
        "form_subtitle": "Departments group employees for filtering and reporting.",
    }


class DepartmentUpdateView(AuditedUpdateView):
    allowed_roles = (User.Role.ADMIN,)
    model = Department
    form_class = DepartmentForm
    template_name = "employees/department_form.html"
    success_url = reverse_lazy("employees:department_list")
    audit_label = "department"
    success_message = "Department updated successfully."
    extra_context = {
        "form_title": "Edit department",
        "form_subtitle": "Update the department name, code or description.",
    }


class DepartmentDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.ADMIN,)
    model = Department
    success_url = reverse_lazy("employees:department_list")
    cancel_url_name = "employees:department_list"
    audit_label = "department"
    success_message = "Department deleted successfully."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Delete department"
        context["delete_message"] = (
            f"Delete department '{self.object.name}'? Departments with employees cannot be deleted."
        )
        return context

    def get_success_url(self):
        return reverse("employees:department_list")
