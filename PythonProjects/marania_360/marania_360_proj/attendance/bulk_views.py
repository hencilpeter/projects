from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User
from attendance.bulk import (
    MAX_UPLOAD_BYTES,
    apply_bulk_days,
    clear_attendance,
    month_range,
    parse_bulk_text,
    round_up_hours,
    summarize_intervals,
)
from attendance.models import Attendance
from core.audit import log_activity
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from employees.models import Employee

ALLOWED_ROLES = (User.Role.SUPERVISOR, User.Role.STAFF)


def _employee_id(value):
    value = str(value or "").strip()
    return int(value) if value.isdigit() else None


def _round_minutes(value):
    try:
        minutes = int(str(value or "0").strip() or 0)
    except (TypeError, ValueError):
        minutes = 0
    return max(0, min(120, minutes))


def _bulk_url(employee_id, month_value, round_minutes=0):
    query = {"month": month_value}
    if employee_id:
        query["employee"] = employee_id
    if round_minutes:
        query["round"] = round_minutes
    return f"{reverse('attendance:attendance_bulk')}?{urlencode(query)}"


def _read_upload(request):
    """Return (text, error) from an uploaded file or the pasted text box."""
    upload = request.FILES.get("file")
    if upload:
        if upload.size > MAX_UPLOAD_BYTES:
            return "", "The file is larger than 200 KB. Split it into smaller files."
        raw = upload.read()
        try:
            return raw.decode("utf-8-sig"), ""
        except UnicodeDecodeError:
            return raw.decode("latin-1"), ""
    return request.POST.get("text", ""), ""


class BulkAttendanceView(RoleRequiredMixin, TemplateView):
    allowed_roles = ALLOWED_ROLES
    template_name = "attendance/bulk.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        start, end, month_value = month_range(self.request.GET.get("month"))
        employee_id = _employee_id(self.request.GET.get("employee"))
        employee = Employee.objects.filter(pk=employee_id).first() if employee_id else None
        round_minutes = _round_minutes(self.request.GET.get("round"))

        records = []
        summary = None
        if employee:
            records = list(
                Attendance.objects.filter(employee=employee, date__range=(start, end))
                .prefetch_related("punches")
                .order_by("date")
            )
            for record in records:
                record.rounded_hours = round_up_hours(record.worked_hours, round_minutes)
            today = timezone.localdate()
            elapsed = (min(end, today) - start).days + 1 if today >= start else 0
            summary = {
                "recorded": len(records),
                "without": max(0, elapsed - len(records)),
                "worked": sum((record.worked_hours for record in records), Decimal("0.00")),
                "rounded": sum((record.rounded_hours for record in records), Decimal("0.00")),
                "overtime": sum((record.overtime_hours for record in records), Decimal("0.00")),
            }

        context.update(
            {
                "employees": Employee.objects.order_by("employee_id"),
                "employee": employee,
                "month_value": month_value,
                "month_label": f"{start:%B %Y}",
                "month_start": start,
                "month_end": end,
                "prev_month": f"{(start - timedelta(days=1)):%Y-%m}",
                "next_month": f"{(end + timedelta(days=1)):%Y-%m}",
                "round_minutes": round_minutes,
                "records": records,
                "summary": summary,
                "can_clear": self.request.user.has_any_role(User.Role.SUPERVISOR),
                "max_upload_kb": MAX_UPLOAD_BYTES // 1024,
            }
        )
        return context


class BulkPreviewView(RoleRequiredMixin, View):
    allowed_roles = ALLOWED_ROLES
    template_name = "attendance/bulk_preview.html"

    def post(self, request, *args, **kwargs):
        employee = get_object_or_404(Employee, pk=_employee_id(request.POST.get("employee")))
        start, end, month_value = month_range(request.POST.get("month"))
        replace = request.POST.get("replace") == "1"
        round_minutes = _round_minutes(request.POST.get("round"))

        text, read_error = _read_upload(request)
        if read_error:
            messages.error(request, read_error)
            return redirect(_bulk_url(employee.pk, month_value, round_minutes))

        days, errors = parse_bulk_text(text, start, end)
        if not days and not errors:
            errors.append("No attendance lines found. Paste or upload at least one line.")

        existing = {
            record.date: record
            for record in Attendance.objects.filter(
                employee=employee, date__range=(start, end)
            ).prefetch_related("punches")
        }
        preview = []
        total_worked = Decimal("0.00")
        total_rounded = Decimal("0.00")
        total_overtime = Decimal("0.00")
        for day, intervals in days.items():
            worked, overtime = summarize_intervals(intervals)
            rounded = round_up_hours(worked, round_minutes)
            total_worked += worked
            total_rounded += rounded
            total_overtime += overtime
            record = existing.get(day)
            preview.append(
                {
                    "date": day,
                    "intervals": " · ".join(
                        f"{item.check_in:%H:%M}–{item.check_out:%H:%M}" for item in intervals
                    ),
                    "count": len(intervals),
                    "worked": worked,
                    "rounded": rounded,
                    "overtime": overtime,
                    "existing_intervals": record.punch_count if record else 0,
                    "existing_status": record.get_status_display() if record else "",
                    "existing": record is not None,
                }
            )

        return render(
            request,
            self.template_name,
            {
                "employee": employee,
                "month_value": month_value,
                "month_label": f"{start:%B %Y}",
                "text": text,
                "replace": replace,
                "round_minutes": round_minutes,
                "preview": preview,
                "errors": errors,
                "has_errors": bool(errors),
                "total_days": len(preview),
                "total_worked": total_worked,
                "total_rounded": total_rounded,
                "total_overtime": total_overtime,
                "existing_count": sum(1 for row in preview if row["existing"]),
            },
        )


class BulkImportView(RoleRequiredMixin, View):
    allowed_roles = ALLOWED_ROLES

    def post(self, request, *args, **kwargs):
        employee = get_object_or_404(Employee, pk=_employee_id(request.POST.get("employee")))
        start, end, month_value = month_range(request.POST.get("month"))
        replace = request.POST.get("replace") == "1"
        days, errors = parse_bulk_text(request.POST.get("text", ""), start, end)

        round_minutes = _round_minutes(request.POST.get("round"))
        if errors or not days:
            messages.error(
                request,
                "Nothing was saved. Correct the lines and upload again."
                if errors
                else "No attendance lines found. Nothing was saved.",
            )
            return redirect(_bulk_url(employee.pk, month_value, round_minutes))

        counts = apply_bulk_days(employee, days, replace)
        description = (
            f"Bulk attendance import for {employee} in {start:%B %Y}: "
            f"{counts['created']} day(s) created, {counts['replaced']} replaced, "
            f"{counts['skipped']} skipped."
        )
        log_activity(
            request,
            AuditLog.Action.CREATE,
            model_name="Attendance",
            object_repr=f"{employee.employee_id} {start:%b %Y}",
            description=description,
        )
        messages.success(request, description)
        return redirect(_bulk_url(employee.pk, month_value, round_minutes))


class BulkClearView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.SUPERVISOR,)

    def post(self, request, *args, **kwargs):
        employee = get_object_or_404(Employee, pk=_employee_id(request.POST.get("employee")))
        start, end, month_value = month_range(request.POST.get("month"))
        round_minutes = _round_minutes(request.POST.get("round"))

        if request.POST.get("scope") == "all":
            ids = None
        else:
            ids = [int(value) for value in request.POST.getlist("ids") if str(value).isdigit()]
            if not ids:
                messages.info(request, "Select at least one record to clear.")
                return redirect(_bulk_url(employee.pk, month_value, round_minutes))

        count = clear_attendance(employee, start, end, ids)
        scope = "all attendance" if ids is None else f"{count} selected record(s)"
        description = f"Cleared {scope} for {employee} in {start:%B %Y} ({count} day(s) removed)."
        log_activity(
            request,
            AuditLog.Action.DELETE,
            model_name="Attendance",
            object_repr=f"{employee.employee_id} {start:%b %Y}",
            description=description,
        )
        messages.success(request, description)
        return redirect(_bulk_url(employee.pk, month_value, round_minutes))
