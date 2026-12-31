from datetime import timedelta
from urllib.parse import urlencode

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User
from core.audit import log_activity
from core.models import AuditLog
from core.utils import get_date_range
from employees.models import Department, Employee
from machines.models import Machine
from machines.services import assigned_machine_ids, is_operator_only
from mending.models import MendingActivity
from reports.exports import export_pdf, export_xlsx
from reports.services import (
    REPORT_BY_KEY,
    allowed_report_keys,
    build_report,
    normalize_dates,
    report_catalog_for_user,
)

GRANULARITY_CHOICES = [
    ("daily", "Daily"),
    ("weekly", "Weekly"),
    ("monthly", "Monthly"),
]


def _optional_int(value):
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


def _parse_filters(request):
    date_from, date_to = get_date_range(request, default_month=True)
    date_from, date_to = normalize_dates(date_from, date_to)
    granularity = request.GET.get("granularity", "daily")
    if granularity not in {"daily", "weekly", "monthly"}:
        granularity = "daily"
    status = request.GET.get("status", "")
    valid_statuses = {choice[0] for choice in MendingActivity.Status.choices}
    if status not in valid_statuses:
        status = ""
    return {
        "date_from": date_from,
        "date_to": date_to,
        "employee_id": _optional_int(request.GET.get("employee")),
        "machine_id": _optional_int(request.GET.get("machine")),
        "department_id": _optional_int(request.GET.get("department")),
        "granularity": granularity,
        "status": status,
    }


def _filters_to_params(report_key, filters):
    params = {
        "report": report_key,
        "date_from": filters["date_from"].isoformat(),
        "date_to": filters["date_to"].isoformat(),
    }
    if filters.get("employee_id"):
        params["employee"] = filters["employee_id"]
    if filters.get("machine_id"):
        params["machine"] = filters["machine_id"]
    if filters.get("department_id"):
        params["department"] = filters["department_id"]
    if filters.get("status"):
        params["status"] = filters["status"]
    if filters.get("granularity") and filters["granularity"] != "daily":
        params["granularity"] = filters["granularity"]
    return params


class ReportView(LoginRequiredMixin, TemplateView):
    template_name = "reports/report_home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        allowed_keys = allowed_report_keys(user)
        requested = self.request.GET.get("report") or (allowed_keys[0] if allowed_keys else "")
        if requested not in allowed_keys:
            raise PermissionDenied("Your role does not have access to this report.")

        catalog = report_catalog_for_user(user)
        meta = REPORT_BY_KEY[requested]
        raw_filters = _parse_filters(self.request)
        result = build_report(requested, user, raw_filters)

        # Use the normalised dates (this also reflects any role scoping).
        export_params = _filters_to_params(requested, raw_filters)
        export_query = urlencode(export_params)
        filter_params = urlencode(
            {key: value for key, value in export_params.items() if key != "report"}
        )

        # Quick date-range links for the selected report.
        today = timezone.localdate()
        quick_ranges = [
            ("Today", today, today),
            ("Last 7 days", today - timedelta(days=6), today),
            ("This month", today.replace(day=1), today),
            ("Last 30 days", today - timedelta(days=29), today),
            ("This year", today.replace(month=1, day=1), today),
        ]
        quick_links = [
            {
                "label": label,
                "url": "?"
                + urlencode(
                    {
                        "report": requested,
                        "date_from": start.isoformat(),
                        "date_to": end.isoformat(),
                        "filtered": "1",
                    }
                ),
                "active": raw_filters["date_from"] == start and raw_filters["date_to"] == end,
            }
            for label, start, end in quick_ranges
        ]

        catalog_cards = []
        for item in catalog:
            catalog_cards.append(
                {
                    **item,
                    "url": "?" + urlencode({"report": item["key"]}),
                    "is_active": item["key"] == requested,
                }
            )

        operator_scoped = is_operator_only(user)
        employees = []
        machines = []
        departments = []
        if "employee" in result.filters_spec:
            employees = Employee.objects.order_by("employee_id")
        if "machine" in result.filters_spec:
            machines = Machine.objects.order_by("machine_number")
            if operator_scoped:
                machines = machines.filter(pk__in=assigned_machine_ids(user))
        if "department" in result.filters_spec:
            departments = Department.objects.order_by("name")

        is_supervisor = user.has_any_role(User.Role.SUPERVISOR)
        active_filter_count = sum(
            [
                bool(raw_filters.get("employee_id")),
                bool(raw_filters.get("machine_id")),
                bool(raw_filters.get("department_id")),
                bool(raw_filters.get("status")),
                raw_filters.get("granularity") != "daily",
            ]
        )

        context.update(
            {
                "report": result,
                "report_meta": meta,
                "catalog": catalog_cards,
                "selected_report": requested,
                "filters": {
                    "date_from": raw_filters["date_from"],
                    "date_to": raw_filters["date_to"],
                    "employee": raw_filters.get("employee_id") or "",
                    "machine": raw_filters.get("machine_id") or "",
                    "department": raw_filters.get("department_id") or "",
                    "granularity": raw_filters["granularity"],
                    "status": raw_filters.get("status") or "",
                },
                "employees": employees,
                "machines": machines,
                "departments": departments,
                "granularity_choices": GRANULARITY_CHOICES,
                "status_choices": MendingActivity.Status.choices,
                "export_query": export_query,
                "filter_params": filter_params,
                "quick_links": quick_links,
                "operator_scoped": operator_scoped,
                "is_supervisor": is_supervisor,
                "active_filter_count": active_filter_count,
            }
        )
        return context


class ReportExportView(LoginRequiredMixin, View):
    def get(self, request, file_format, *args, **kwargs):
        if file_format not in {"xlsx", "pdf"}:
            raise Http404("Unsupported export format.")

        user = request.user
        allowed_keys = allowed_report_keys(user)
        report_key = request.GET.get("report") or (allowed_keys[0] if allowed_keys else "")
        if report_key not in allowed_keys:
            raise PermissionDenied("Your role does not have access to this report.")

        filters = _parse_filters(request)
        result = build_report(report_key, user, filters)

        if file_format == "xlsx":
            content = export_xlsx(result)
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            content = export_pdf(result)
            content_type = "application/pdf"

        filename = (
            f"marania360_{report_key}_{filters['date_from']:%Y%m%d}_{filters['date_to']:%Y%m%d}."
            f"{file_format}"
        )
        log_activity(
            request,
            AuditLog.Action.EXPORT,
            model_name="Report",
            object_repr=result.title,
            description=(
                f"Exported {result.title} as {file_format.upper()} "
                f"({filters['date_from']:%d %b %Y} – {filters['date_to']:%d %b %Y})"
            ),
        )
        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
