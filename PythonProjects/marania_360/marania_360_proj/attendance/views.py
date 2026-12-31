from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.forms.models import model_to_dict
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import ListView

from accounts.models import User
from attendance.forms import AttendanceForm, AttendancePunchFormSet
from attendance.models import Attendance, AttendancePunch
from core.audit import compute_changes, log_activity
from core.forms import TIME_OPTIONS
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from core.utils import get_date_range, paginate_queryset, parse_date
from core.views import AuditedDeleteView
from employees.models import Department


def _punch_payload(attendance):
    """JSON-friendly snapshot of an attendance day's punches for the audit log."""
    return [
        {
            "check_in": punch.check_in.isoformat() if punch.check_in else "",
            "check_out": punch.check_out.isoformat() if punch.check_out else "",
        }
        for punch in AttendancePunch.objects.filter(attendance=attendance).order_by(
            "check_in", "id"
        )
    ]


def _existing_record(employee_id, day):
    """The attendance day for this employee and date, if one already exists."""
    if not day or not str(employee_id or "").isdigit():
        return None
    return Attendance.objects.filter(employee_id=int(employee_id), date=day).first()


def _edit_url(record):
    return f"{reverse('attendance:attendance_update', args=[record.pk])}?existing=1"


def _form_context(instance, form, formset, editing):
    return {
        "object": instance if getattr(instance, "pk", None) else None,
        "form": form,
        "formset": formset,
        "time_options": TIME_OPTIONS,
        "form_title": "Edit attendance" if editing else "Record attendance",
        "form_subtitle": (
            "Update the day's status, intervals or remarks. Working hours and overtime "
            "are recalculated from all intervals."
            if editing
            else "Add one or more check-in/check-out intervals for the day. Working hours "
            "and overtime are calculated automatically."
        ),
        "standard_work_hours": settings.STANDARD_WORK_HOURS,
        "break_hours": settings.BREAK_HOURS,
        "break_threshold_hours": settings.BREAK_THRESHOLD_HOURS,
    }


class AttendanceListView(RoleRequiredMixin, ListView):
    """Daily attendance register. Machine operators only see their own records."""

    model = Attendance
    template_name = "attendance/attendance_list.html"
    context_object_name = "attendances"

    def get_queryset(self):
        # prefetch_related("punches") is also added by get_context_data's queryset copy
        # when the first page is rendered; include it here for all pages.
        queryset = (
            Attendance.objects.select_related("employee", "employee__department")
            .prefetch_related("punches")
        )
        user = self.request.user

        if not user.has_any_role(User.Role.SUPERVISOR, User.Role.STAFF):
            # Machine Operator: own attendance only.
            queryset = queryset.filter(employee_id=getattr(user, "employee_id", None))

        q = self.request.GET.get("q", "").strip()
        department = self.request.GET.get("department", "").strip()
        status = self.request.GET.get("status", "").strip()
        date_from, date_to = get_date_range(self.request, default_month=True)

        if q:
            queryset = queryset.filter(
                Q(employee__employee_id__icontains=q)
                | Q(employee__first_name__icontains=q)
                | Q(employee__last_name__icontains=q)
                | Q(remarks__icontains=q)
            )
        if department and department.isdigit():
            queryset = queryset.filter(employee__department_id=department)
        if status:
            queryset = queryset.filter(status=status)
        if date_from:
            queryset = queryset.filter(date__gte=date_from)
        if date_to:
            queryset = queryset.filter(date__lte=date_to)

        self._date_from = date_from
        self._date_to = date_to
        return queryset.order_by("-date", "employee__employee_id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = context["attendances"]
        summary = queryset.aggregate(
            records=Count("id"),
            present=Count("id", filter=Q(status=Attendance.Status.PRESENT)),
            late=Count("id", filter=Q(status=Attendance.Status.LATE)),
            half_day=Count("id", filter=Q(status=Attendance.Status.HALF_DAY)),
            on_leave=Count("id", filter=Q(status=Attendance.Status.ON_LEAVE)),
            absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
            worked=Sum("worked_hours"),
            overtime=Sum("overtime_hours"),
        )
        summary["worked"] = summary["worked"] or 0
        summary["overtime"] = summary["overtime"] or 0

        user = self.request.user
        has_full_access = user.has_any_role(User.Role.SUPERVISOR, User.Role.STAFF)
        context.update(
            {
                "page_obj": paginate_queryset(queryset, self.request),
                "summary": summary,
                "departments": Department.objects.order_by("name"),
                "status_choices": Attendance.Status.choices,
                "filters": {
                    "q": self.request.GET.get("q", ""),
                    "department": self.request.GET.get("department", ""),
                    "status": self.request.GET.get("status", ""),
                    "date_from": self._date_from,
                    "date_to": self._date_to,
                },
                "can_manage": has_full_access,
                "can_delete": user.has_any_role(User.Role.SUPERVISOR),
                "is_scoped": not has_full_access,
                "has_linked_employee": bool(getattr(user, "employee_id", None)),
                "standard_work_hours": settings.STANDARD_WORK_HOURS,
                "break_hours": settings.BREAK_HOURS,
                "break_threshold_hours": settings.BREAK_THRESHOLD_HOURS,
            }
        )
        return context


class AttendanceLookupView(RoleRequiredMixin, View):
    """Tells the create page whether an employee already has a record for a date."""

    allowed_roles = (User.Role.SUPERVISOR, User.Role.STAFF)

    def get(self, request, *args, **kwargs):
        record = _existing_record(request.GET.get("employee"), parse_date(request.GET.get("date")))
        if record is None:
            return JsonResponse({"exists": False})
        return JsonResponse({"exists": True, "url": _edit_url(record)})


class AttendanceCreateView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.STAFF)
    template_name = "attendance/attendance_form.html"

    def get(self, request, *args, **kwargs):
        employee_id = request.GET.get("employee")
        day = parse_date(request.GET.get("date"))
        existing = _existing_record(employee_id, day)
        if existing:
            return redirect(_edit_url(existing))

        instance = Attendance(status=Attendance.Status.PRESENT)
        if str(employee_id or "").isdigit():
            instance.employee_id = int(employee_id)
        if day:
            instance.date = day
        form = AttendanceForm(instance=instance)
        formset = AttendancePunchFormSet(instance=instance, prefix="punches")
        return render(
            request, self.template_name, _form_context(instance, form, formset, editing=False)
        )

    def post(self, request, *args, **kwargs):
        existing = _existing_record(request.POST.get("employee"), parse_date(request.POST.get("date")))
        if existing:
            # Never create a duplicate day; open the existing record instead.
            return redirect(_edit_url(existing))

        form = AttendanceForm(request.POST)
        if form.is_valid():
            instance = form.save(commit=False)
            formset = AttendancePunchFormSet(request.POST, instance=instance, prefix="punches")
            if formset.is_valid():
                with transaction.atomic():
                    instance.save()
                    formset.instance = instance
                    formset.save()
                    instance.recalculate_hours(commit=True)
                log_activity(
                    request,
                    AuditLog.Action.CREATE,
                    obj=instance,
                    description=f"Created attendance record: {instance}",
                    changes={"punches": {"from": [], "to": _punch_payload(instance)}},
                )
                messages.success(request, "Attendance recorded successfully.")
                return redirect("attendance:attendance_list")
        else:
            instance = Attendance(
                status=request.POST.get("status") or Attendance.Status.PRESENT
            )
            formset = AttendancePunchFormSet(request.POST, instance=instance, prefix="punches")
        return render(
            request, self.template_name, _form_context(instance, form, formset, editing=False)
        )


class AttendanceUpdateView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.SUPERVISOR, User.Role.STAFF)
    template_name = "attendance/attendance_form.html"

    def get_object(self, pk):
        return get_object_or_404(Attendance.objects.prefetch_related("punches"), pk=pk)

    def get(self, request, pk, *args, **kwargs):
        instance = self.get_object(pk)
        if request.GET.get("existing"):
            messages.info(
                request,
                f"An attendance record already exists for {instance.employee} on "
                f"{instance.date:%d %b %Y}. It is open for editing below.",
            )
        form = AttendanceForm(instance=instance)
        formset = AttendancePunchFormSet(instance=instance, prefix="punches")
        return render(
            request, self.template_name, _form_context(instance, form, formset, editing=True)
        )

    def post(self, request, pk, *args, **kwargs):
        instance = self.get_object(pk)
        old_snapshot = model_to_dict(instance)
        old_punches = _punch_payload(instance)

        form = AttendanceForm(request.POST, instance=instance)
        if form.is_valid():
            updated = form.save(commit=False)
            formset = AttendancePunchFormSet(request.POST, instance=updated, prefix="punches")
            if formset.is_valid():
                with transaction.atomic():
                    updated.save()
                    formset.instance = updated
                    formset.save()
                    updated.recalculate_hours(commit=True)
                changes = compute_changes(old_snapshot, form.cleaned_data)
                new_punches = _punch_payload(updated)
                if old_punches != new_punches:
                    changes["punches"] = {"from": old_punches, "to": new_punches}
                log_activity(
                    request,
                    AuditLog.Action.UPDATE,
                    obj=updated,
                    description=f"Updated attendance record: {updated}",
                    changes=changes,
                )
                messages.success(request, "Attendance updated successfully.")
                return redirect("attendance:attendance_list")
        else:
            formset = AttendancePunchFormSet(request.POST, instance=instance, prefix="punches")
        return render(
            request, self.template_name, _form_context(instance, form, formset, editing=True)
        )


class AttendanceDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = Attendance
    success_url = reverse_lazy("attendance:attendance_list")
    cancel_url_name = "attendance:attendance_list"
    audit_label = "attendance record"
    success_message = "Attendance record deleted successfully."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Delete attendance record"
        context["delete_message"] = (
            f"Delete the attendance record for {self.object.employee} on "
            f"{self.object.date:%d %b %Y}, including all check-in/check-out intervals?"
        )
        return context
