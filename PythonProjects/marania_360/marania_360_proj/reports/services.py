"""Report catalogue and data builders.

Every report is produced as a ``ReportResult`` containing columns, rows and a
summary. The same result feeds the HTML view, the Excel exporter and the PDF
exporter, so numbers are always consistent across formats.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance
from bobbins.models import BobbinTransaction
from employees.models import Department, Employee
from machines.models import Machine, MachineOperation
from machines.services import assigned_machine_ids
from mending.models import MendingActivity

ZERO = Decimal("0")
TWO = Decimal("0.01")


def col(label, numeric=False):
    return {"label": label, "numeric": numeric}


@dataclass
class ReportResult:
    key: str
    title: str
    description: str
    columns: list[dict]
    rows: list[list[Any]]
    summary: list[tuple[str, Any]] = field(default_factory=list)
    period_label: str = ""
    subtitle: str = ""
    notes: list[str] = field(default_factory=list)
    generated_at: datetime = field(default_factory=timezone.now)
    filters_spec: list[str] = field(default_factory=list)

    @property
    def row_count(self):
        return len(self.rows)

    @property
    def summary_dict(self):
        return dict(self.summary)


REPORT_CATALOG = [
    {
        "key": "attendance",
        "title": "Attendance Register",
        "short": "Daily attendance",
        "description": "Day-by-day attendance with check-in/out times, worked hours and overtime.",
        "category": "Workforce",
        "icon": "calendar",
        "filters": ["dates", "employee", "department"],
    },
    {
        "key": "attendance_monthly",
        "title": "Attendance Summary by Employee",
        "short": "Monthly attendance",
        "description": "Attendance, leave, absence, worked hours and overtime totals per employee for any period.",
        "category": "Workforce",
        "icon": "clock",
        "filters": ["dates", "employee", "department"],
    },
    {
        "key": "production_employee",
        "title": "Employee-wise Production",
        "short": "Operator production",
        "description": "Output, operating hours and downtime recorded by each operator.",
        "category": "Production",
        "icon": "users",
        "filters": ["dates", "employee", "department"],
    },
    {
        "key": "production_machine",
        "title": "Machine-wise Production",
        "short": "Machine production",
        "description": "Output, operating hours and downtime for each machine.",
        "category": "Production",
        "icon": "cog",
        "filters": ["dates", "machine"],
    },
    {
        "key": "machine_utilisation",
        "title": "Machine Utilisation & Downtime",
        "short": "Utilisation",
        "description": "Operating hours versus available hours, downtime share and output per machine.",
        "category": "Production",
        "icon": "activity",
        "filters": ["dates", "machine"],
    },
    {
        "key": "bobbin",
        "title": "Bobbin Movement Report",
        "short": "Bobbin issue & return",
        "description": "Issues, returns and condition breakdown (good, damaged, missing, unused) with outstanding balances.",
        "category": "Operations",
        "icon": "layers",
        "filters": ["dates", "employee", "department"],
    },
    {
        "key": "mending",
        "title": "Mending Work & Completion",
        "short": "Mending status",
        "description": "Assigned mending work, progress, completion times and notes.",
        "category": "Operations",
        "icon": "tool",
        "filters": ["dates", "employee", "department", "status"],
    },
    {
        "key": "operations_summary",
        "title": "Operational Summary",
        "short": "Daily / weekly / monthly",
        "description": "One consolidated view of attendance, machine operations, production, bobbins and mending by day, week or month.",
        "category": "Analytics",
        "icon": "chart",
        "filters": ["dates", "granularity"],
    },
]

REPORT_BY_KEY = {item["key"]: item for item in REPORT_CATALOG}
ALL_REPORT_KEYS = [item["key"] for item in REPORT_CATALOG]
STAFF_REPORT_KEYS = {"attendance", "attendance_monthly"}
OPERATOR_REPORT_KEYS = {"production_employee", "production_machine", "machine_utilisation"}


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------
def allowed_report_keys(user):
    if user.has_any_role(User.Role.SUPERVISOR):
        return list(ALL_REPORT_KEYS)
    if user.role == User.Role.STAFF:
        return [key for key in ALL_REPORT_KEYS if key in STAFF_REPORT_KEYS]
    if user.role == User.Role.OPERATOR:
        return [key for key in ALL_REPORT_KEYS if key in OPERATOR_REPORT_KEYS]
    return []


def report_catalog_for_user(user):
    allowed = set(allowed_report_keys(user))
    return [item for item in REPORT_CATALOG if item["key"] in allowed]


# ---------------------------------------------------------------------------
# Formatting helpers (shared with templates/exporters via custom filter)
# ---------------------------------------------------------------------------
def dec(value):
    if value is None:
        return ZERO
    return value if isinstance(value, Decimal) else Decimal(str(value))


def q2(value):
    return dec(value).quantize(TWO, rounding=ROUND_HALF_UP)


def pct(numerator, denominator, digits=1):
    if not denominator:
        return 0.0
    return round(float(dec(numerator) / dec(denominator) * 100), digits)


def fdate(value, pattern="%d %b %Y"):
    if not value:
        return "—"
    return value.strftime(pattern)


def ftime(value):
    if not value:
        return "—"
    return value.strftime("%H:%M")


def fdatetime(value, pattern="%d %b %Y %H:%M"):
    if not value:
        return "—"
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime(pattern)


def fmt_number(value, decimals=2):
    if value is None or value == "":
        return "—"
    number = dec(value)
    if decimals == 0:
        return f"{int(number):,}"
    return f"{number:,.{decimals}f}"


def unit_display(value):
    return dict(MachineOperation.OutputUnit.choices).get(value, value)


def outputs_summary(outputs):
    """Format ``{unit: total}`` as a readable, joined string."""
    if not outputs:
        return "—"
    parts = []
    for unit, total in outputs.items():
        if dec(total) == 0:
            continue
        parts.append(f"{fmt_number(total)} {unit_display(unit)}")
    return " · ".join(parts) if parts else "—"


def _employee_label(employee_id):
    employee = Employee.objects.filter(pk=employee_id).only("employee_id", "first_name", "last_name").first()
    if not employee:
        return None
    return f"{employee.employee_id} – {employee.full_name}"


def _machine_label(machine_id):
    machine = Machine.objects.filter(pk=machine_id).only("machine_number", "name").first()
    if not machine:
        return None
    return f"{machine.machine_number} – {machine.name}"


def _department_label(department_id):
    department = Department.objects.filter(pk=department_id).only("name").first()
    return department.name if department else None


def _subtitle(date_from, date_to, employee_id=None, machine_id=None, department_id=None, extra=None):
    parts = [f"Period: {fdate(date_from)} – {fdate(date_to)}"]
    if employee_id:
        label = _employee_label(employee_id)
        if label:
            parts.append(f"Employee: {label}")
    if department_id:
        label = _department_label(department_id)
        if label:
            parts.append(f"Department: {label}")
    if machine_id:
        label = _machine_label(machine_id)
        if label:
            parts.append(f"Machine: {label}")
    if extra:
        parts.extend(extra)
    return " · ".join(parts)


def _unit_outputs(queryset):
    totals = {}
    for row in queryset.values("output_unit").annotate(total=Sum("production_output")):
        totals[row["output_unit"]] = dec(row["total"])
    return totals


# ---------------------------------------------------------------------------
# Report builders
# ---------------------------------------------------------------------------
def _attendance_report(filters, date_from, date_to):
    qs = (
        Attendance.objects.select_related("employee", "employee__department")
        .prefetch_related("punches")
        .filter(date__range=(date_from, date_to))
    )
    if filters.get("employee_id"):
        qs = qs.filter(employee_id=filters["employee_id"])
    if filters.get("department_id"):
        qs = qs.filter(employee__department_id=filters["department_id"])
    qs = qs.order_by("-date", "employee__employee_id")

    rows = []
    for record in qs:
        rows.append(
            [
                fdate(record.date),
                record.employee.employee_id,
                record.employee.full_name,
                record.employee.department.name,
                record.get_status_display(),
                record.interval_summary,
                record.worked_hours,
                record.overtime_hours,
                record.remarks or "—",
            ]
        )

    totals = qs.aggregate(
        present=Count("id", filter=Q(status=Attendance.Status.PRESENT)),
        late=Count("id", filter=Q(status=Attendance.Status.LATE)),
        half_day=Count("id", filter=Q(status=Attendance.Status.HALF_DAY)),
        on_leave=Count("id", filter=Q(status=Attendance.Status.ON_LEAVE)),
        absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
        worked=Sum("worked_hours"),
        overtime=Sum("overtime_hours"),
    )
    result = ReportResult(
        key="attendance",
        title=REPORT_BY_KEY["attendance"]["title"],
        description=REPORT_BY_KEY["attendance"]["description"],
        columns=[
            col("Date"), col("Employee ID"), col("Employee"), col("Department"),
            col("Status"), col("Check-in / Check-out Intervals"),
            col("Worked Hrs", True), col("Overtime Hrs", True), col("Remarks"),
        ],
        rows=rows,
        summary=[
            ("Records", qs.count()),
            ("Present", totals["present"] or 0),
            ("Late", totals["late"] or 0),
            ("Half Day", totals["half_day"] or 0),
            ("On Leave", totals["on_leave"] or 0),
            ("Absent", totals["absent"] or 0),
            ("Total Worked Hours", q2(totals["worked"])),
            ("Total Overtime Hours", q2(totals["overtime"])),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(
            date_from, date_to, filters.get("employee_id"), department_id=filters.get("department_id")
        ),
        notes=[
            "Each day can contain multiple check-in/check-out intervals (shown as HH:MM–HH:MM, separated by ·).",
            "Worked hours deduct the configured unpaid break only for intervals longer than the break threshold; gaps between intervals are already unpaid.",
            "Overtime is calculated on daily worked hours above the standard daily hours for Present and Late records.",
        ],
    )
    return result


def _attendance_monthly_report(filters, date_from, date_to):
    qs = Attendance.objects.filter(date__range=(date_from, date_to))
    if filters.get("employee_id"):
        qs = qs.filter(employee_id=filters["employee_id"])
    if filters.get("department_id"):
        qs = qs.filter(employee__department_id=filters["department_id"])

    grouped = (
        qs.values(
            "employee_id",
            "employee__employee_id",
            "employee__first_name",
            "employee__last_name",
            "employee__department__name",
        )
        .annotate(
            days=Count("id"),
            present=Count("id", filter=Q(status=Attendance.Status.PRESENT)),
            late=Count("id", filter=Q(status=Attendance.Status.LATE)),
            half_day=Count("id", filter=Q(status=Attendance.Status.HALF_DAY)),
            on_leave=Count("id", filter=Q(status=Attendance.Status.ON_LEAVE)),
            absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
            worked=Sum("worked_hours"),
            overtime=Sum("overtime_hours"),
        )
        .order_by("employee__employee_id")
    )

    rows = []
    total_days = total_present = 0
    total_worked = ZERO
    total_overtime = ZERO
    for item in grouped:
        days = item["days"] or 0
        attended = (item["present"] or 0) + (item["late"] or 0) + (item["half_day"] or 0)
        total_days += days
        total_present += attended
        total_worked += dec(item["worked"])
        total_overtime += dec(item["overtime"])
        rows.append(
            [
                item["employee__employee_id"],
                f"{item['employee__first_name']} {item['employee__last_name']}".strip(),
                item["employee__department__name"],
                days,
                item["present"] or 0,
                item["late"] or 0,
                item["half_day"] or 0,
                item["on_leave"] or 0,
                item["absent"] or 0,
                q2(item["worked"]),
                q2(item["overtime"]),
                pct(attended, days),
            ]
        )

    result = ReportResult(
        key="attendance_monthly",
        title=REPORT_BY_KEY["attendance_monthly"]["title"],
        description=REPORT_BY_KEY["attendance_monthly"]["description"],
        columns=[
            col("Employee ID"), col("Employee"), col("Department"), col("Days Recorded", True),
            col("Present", True), col("Late", True), col("Half Day", True), col("On Leave", True),
            col("Absent", True), col("Worked Hrs", True), col("Overtime Hrs", True),
            col("Attendance %", True),
        ],
        rows=rows,
        summary=[
            ("Employees", len(rows)),
            ("Days Recorded", total_days),
            ("Attended Days", total_present),
            ("Total Worked Hours", q2(total_worked)),
            ("Total Overtime Hours", q2(total_overtime)),
            ("Overall Attendance %", pct(total_present, total_days)),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(
            date_from, date_to, filters.get("employee_id"), department_id=filters.get("department_id")
        ),
        notes=[
            "Attendance % = (Present + Late + Half Day records) ÷ Days Recorded × 100.",
            "Days Recorded counts attendance entries in the selected period; it is not calendar working days.",
        ],
    )
    return result


def _production_employee_report(filters, date_from, date_to):
    qs = MachineOperation.objects.filter(date__range=(date_from, date_to))
    if filters.get("employee_id"):
        qs = qs.filter(operator_id=filters["employee_id"])
    if filters.get("department_id"):
        qs = qs.filter(operator__department_id=filters["department_id"])

    grouped = (
        qs.values(
            "operator_id",
            "operator__employee_id",
            "operator__first_name",
            "operator__last_name",
            "operator__department__name",
            "output_unit",
        )
        .annotate(
            operations=Count("id"),
            operating=Sum("operating_hours"),
            downtime=Sum("downtime_hours"),
            output=Sum("production_output"),
        )
        .order_by("operator__employee_id", "output_unit")
    )

    rows = []
    total_operations = 0
    total_operating = ZERO
    total_downtime = ZERO
    total_output = ZERO
    for item in grouped:
        operating = dec(item["operating"])
        output = dec(item["output"])
        total_operations += item["operations"] or 0
        total_operating += operating
        total_downtime += dec(item["downtime"])
        total_output += output
        rows.append(
            [
                item["operator__employee_id"],
                f"{item['operator__first_name']} {item['operator__last_name']}".strip(),
                item["operator__department__name"],
                unit_display(item["output_unit"]),
                item["operations"] or 0,
                q2(operating),
                q2(item["downtime"]),
                q2(output),
                q2(output / operating) if operating > 0 else ZERO,
            ]
        )

    result = ReportResult(
        key="production_employee",
        title=REPORT_BY_KEY["production_employee"]["title"],
        description=REPORT_BY_KEY["production_employee"]["description"],
        columns=[
            col("Employee ID"), col("Operator"), col("Department"), col("Output Unit"),
            col("Operations", True), col("Operating Hrs", True), col("Downtime Hrs", True),
            col("Production Output", True), col("Avg Output / Op Hr", True),
        ],
        rows=rows,
        summary=[
            ("Operators", len({row[0] for row in rows})),
            ("Operations", total_operations),
            ("Operating Hours", q2(total_operating)),
            ("Downtime Hours", q2(total_downtime)),
            ("Total Output", outputs_summary(_unit_outputs(qs))),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(
            date_from, date_to, filters.get("employee_id"), department_id=filters.get("department_id")
        ),
        notes=[
            "Output is grouped by output unit so different units are never added together.",
            "Avg Output / Op Hr = Production Output ÷ Operating Hours for the same output unit.",
        ],
    )
    return result


def _production_machine_report(filters, date_from, date_to):
    qs = MachineOperation.objects.filter(date__range=(date_from, date_to))
    if filters.get("machine_id"):
        qs = qs.filter(machine_id=filters["machine_id"])

    grouped = (
        qs.values(
            "machine_id",
            "machine__machine_number",
            "machine__name",
            "machine__machine_type",
            "machine__location",
            "output_unit",
        )
        .annotate(
            operations=Count("id"),
            operating=Sum("operating_hours"),
            downtime=Sum("downtime_hours"),
            output=Sum("production_output"),
        )
        .order_by("machine__machine_number", "output_unit")
    )

    rows = []
    total_operations = 0
    total_operating = ZERO
    total_downtime = ZERO
    for item in grouped:
        operating = dec(item["operating"])
        output = dec(item["output"])
        total_operations += item["operations"] or 0
        total_operating += operating
        total_downtime += dec(item["downtime"])
        rows.append(
            [
                item["machine__machine_number"],
                item["machine__name"],
                item["machine__machine_type"],
                item["machine__location"] or "—",
                unit_display(item["output_unit"]),
                item["operations"] or 0,
                q2(operating),
                q2(item["downtime"]),
                q2(output),
                q2(output / operating) if operating > 0 else ZERO,
            ]
        )

    result = ReportResult(
        key="production_machine",
        title=REPORT_BY_KEY["production_machine"]["title"],
        description=REPORT_BY_KEY["production_machine"]["description"],
        columns=[
            col("Machine No."), col("Machine"), col("Type"), col("Location"), col("Output Unit"),
            col("Operations", True), col("Operating Hrs", True), col("Downtime Hrs", True),
            col("Production Output", True), col("Avg Output / Op Hr", True),
        ],
        rows=rows,
        summary=[
            ("Machines", len({row[0] for row in rows})),
            ("Operations", total_operations),
            ("Operating Hours", q2(total_operating)),
            ("Downtime Hours", q2(total_downtime)),
            ("Total Output", outputs_summary(_unit_outputs(qs))),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(date_from, date_to, machine_id=filters.get("machine_id")),
        notes=[
            "Output is grouped by output unit so different units are never added together.",
        ],
    )
    return result


def _machine_utilisation_report(filters, date_from, date_to):
    period_days = (date_to - date_from).days + 1
    available_per_machine = Decimal(period_days) * Decimal("24")

    machines = Machine.objects.all().order_by("machine_number")
    if filters.get("allowed_machine_ids") is not None:
        machines = machines.filter(pk__in=filters["allowed_machine_ids"])
    if filters.get("machine_id"):
        machines = machines.filter(pk=filters["machine_id"])

    grouped = (
        MachineOperation.objects.filter(date__range=(date_from, date_to))
        .values("machine_id", "output_unit")
        .annotate(
            operating=Sum("operating_hours"),
            downtime=Sum("downtime_hours"),
            output=Sum("production_output"),
        )
    )
    by_machine = {}
    for item in grouped:
        entry = by_machine.setdefault(
            item["machine_id"], {"operating": ZERO, "downtime": ZERO, "outputs": {}}
        )
        entry["operating"] += dec(item["operating"])
        entry["downtime"] += dec(item["downtime"])
        entry["outputs"][item["output_unit"]] = entry["outputs"].get(item["output_unit"], ZERO) + dec(item["output"])

    rows = []
    total_available = ZERO
    total_operating = ZERO
    total_downtime = ZERO
    utilisation_values = []
    downtime_values = []
    for machine in machines:
        entry = by_machine.get(
            machine.pk, {"operating": ZERO, "downtime": ZERO, "outputs": {}}
        )
        operating = entry["operating"]
        downtime = entry["downtime"]
        utilisation = pct(operating, available_per_machine)
        downtime_pct = pct(downtime, available_per_machine)
        utilisation_values.append(utilisation)
        downtime_values.append(downtime_pct)
        total_available += available_per_machine
        total_operating += operating
        total_downtime += downtime
        rows.append(
            [
                machine.machine_number,
                machine.name,
                machine.get_status_display(),
                period_days,
                q2(available_per_machine),
                q2(operating),
                q2(downtime),
                utilisation,
                downtime_pct,
                outputs_summary(entry["outputs"]),
            ]
        )

    avg_util = round(sum(utilisation_values) / len(utilisation_values), 1) if utilisation_values else 0.0
    avg_down = round(sum(downtime_values) / len(downtime_values), 1) if downtime_values else 0.0
    result = ReportResult(
        key="machine_utilisation",
        title=REPORT_BY_KEY["machine_utilisation"]["title"],
        description=REPORT_BY_KEY["machine_utilisation"]["description"],
        columns=[
            col("Machine No."), col("Machine"), col("Status"), col("Days", True),
            col("Available Hrs", True), col("Operating Hrs", True), col("Downtime Hrs", True),
            col("Utilisation %", True), col("Downtime %", True), col("Production Output"),
        ],
        rows=rows,
        summary=[
            ("Machines", len(rows)),
            ("Period Days", period_days),
            ("Available Hours", q2(total_available)),
            ("Operating Hours", q2(total_operating)),
            ("Downtime Hours", q2(total_downtime)),
            ("Average Utilisation %", avg_util),
            ("Average Downtime %", avg_down),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(date_from, date_to, machine_id=filters.get("machine_id")),
        notes=[
            "Available hours = period days × 24 hours per machine (continuous calendar basis).",
            "Utilisation % = Operating Hours ÷ Available Hours × 100. Downtime % = Downtime Hours ÷ Available Hours × 100.",
            "Production output is shown per unit and is not added across different units.",
        ],
    )
    return result


def _bobbin_report(filters, date_from, date_to):
    qs = BobbinTransaction.objects.select_related(
        "employee", "employee__department", "machine"
    ).filter(transaction_date__range=(date_from, date_to))
    if filters.get("employee_id"):
        qs = qs.filter(employee_id=filters["employee_id"])
    if filters.get("department_id"):
        qs = qs.filter(employee__department_id=filters["department_id"])
    qs = qs.order_by("-transaction_date", "-id")

    rows = []
    for txn in qs:
        is_return = txn.transaction_type == BobbinTransaction.Type.RETURN
        rows.append(
            [
                fdate(txn.transaction_date),
                txn.get_transaction_type_display(),
                txn.employee.employee_id,
                txn.employee.full_name,
                txn.employee.department.name,
                txn.machine.machine_number if txn.machine else "—",
                txn.bobbin_type,
                txn.quantity,
                txn.good_quantity if is_return else "—",
                txn.damaged_quantity if is_return else "—",
                txn.missing_quantity if is_return else "—",
                txn.unused_quantity if is_return else "—",
                txn.status_label,
                txn.remarks or "—",
            ]
        )

    totals = qs.aggregate(
        issued=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.ISSUE)),
        returned=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.RETURN)),
        good=Sum("good_quantity"),
        damaged=Sum("damaged_quantity"),
        missing=Sum("missing_quantity"),
        unused=Sum("unused_quantity"),
    )

    outstanding_qs = BobbinTransaction.objects.all()
    if filters.get("employee_id"):
        outstanding_qs = outstanding_qs.filter(employee_id=filters["employee_id"])
    elif filters.get("department_id"):
        outstanding_qs = outstanding_qs.filter(employee__department_id=filters["department_id"])
    outstanding = (
        dec(
            outstanding_qs.filter(transaction_type=BobbinTransaction.Type.ISSUE).aggregate(
                total=Sum("quantity")
            )["total"]
        )
        - dec(
            outstanding_qs.filter(transaction_type=BobbinTransaction.Type.RETURN).aggregate(
                total=Sum("quantity")
            )["total"]
        )
    )

    result = ReportResult(
        key="bobbin",
        title=REPORT_BY_KEY["bobbin"]["title"],
        description=REPORT_BY_KEY["bobbin"]["description"],
        columns=[
            col("Date"), col("Type"), col("Employee ID"), col("Employee"), col("Department"),
            col("Machine"), col("Bobbin Type"), col("Qty", True), col("Good", True),
            col("Damaged", True), col("Missing", True), col("Unused", True), col("Status"), col("Remarks"),
        ],
        rows=rows,
        summary=[
            ("Issued Quantity", totals["issued"] or 0),
            ("Returned / Accounted Quantity", totals["returned"] or 0),
            ("Good", totals["good"] or 0),
            ("Damaged", totals["damaged"] or 0),
            ("Missing", totals["missing"] or 0),
            ("Unused", totals["unused"] or 0),
            ("Current Outstanding Balance", outstanding),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(
            date_from, date_to, filters.get("employee_id"), department_id=filters.get("department_id")
        ),
        notes=[
            "Current outstanding balance = all issues minus all returns to date (not limited to the selected period).",
            "For returns, Qty is the total accounted for and equals Good + Damaged + Missing + Unused.",
        ],
    )
    return result


def _mending_report(filters, date_from, date_to):
    qs = MendingActivity.objects.select_related("assigned_to", "assigned_to__department").filter(
        work_date__range=(date_from, date_to)
    )
    if filters.get("employee_id"):
        qs = qs.filter(assigned_to_id=filters["employee_id"])
    if filters.get("department_id"):
        qs = qs.filter(assigned_to__department_id=filters["department_id"])
    if filters.get("status"):
        qs = qs.filter(status=filters["status"])
    qs = qs.order_by("-work_date", "-id")

    rows = []
    for activity in qs:
        rows.append(
            [
                fdate(activity.work_date),
                activity.lot_number or "—",
                activity.description,
                activity.assigned_to.full_name,
                activity.assigned_to.department.name,
                activity.quantity_assigned,
                activity.quantity_completed,
                activity.get_status_display(),
                fdatetime(activity.started_at),
                fdatetime(activity.completed_at),
                activity.notes or "—",
            ]
        )

    totals = qs.aggregate(
        pending=Count("id", filter=Q(status=MendingActivity.Status.PENDING)),
        in_progress=Count("id", filter=Q(status=MendingActivity.Status.IN_PROGRESS)),
        completed=Count("id", filter=Q(status=MendingActivity.Status.COMPLETED)),
        cancelled=Count("id", filter=Q(status=MendingActivity.Status.CANCELLED)),
        assigned=Sum("quantity_assigned"),
        completed_qty=Sum("quantity_completed"),
    )
    total = qs.count()
    completed = totals["completed"] or 0
    status_extra = None
    if filters.get("status"):
        status_extra = f"Status: {dict(MendingActivity.Status.choices).get(filters['status'], filters['status'])}"
    extra = [status_extra] if status_extra else None

    result = ReportResult(
        key="mending",
        title=REPORT_BY_KEY["mending"]["title"],
        description=REPORT_BY_KEY["mending"]["description"],
        columns=[
            col("Work Date"), col("Lot / Ref"), col("Description"), col("Assigned To"),
            col("Department"), col("Qty Assigned", True), col("Qty Completed", True), col("Status"),
            col("Started"), col("Completed"), col("Notes"),
        ],
        rows=rows,
        summary=[
            ("Total Jobs", total),
            ("Pending", totals["pending"] or 0),
            ("In Progress", totals["in_progress"] or 0),
            ("Completed", completed),
            ("Cancelled", totals["cancelled"] or 0),
            ("Completion Rate %", pct(completed, total)),
            ("Quantity Assigned", totals["assigned"] or 0),
            ("Quantity Completed", totals["completed_qty"] or 0),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(
            date_from,
            date_to,
            filters.get("employee_id"),
            department_id=filters.get("department_id"),
            extra=extra,
        ),
        notes=[
            "Jobs are grouped by work date. Completion Rate % = Completed jobs ÷ Total jobs in the selected filters × 100.",
        ],
    )
    return result


# ---------------------------------------------------------------------------
# Consolidated operational summary
# ---------------------------------------------------------------------------
def _period_start(value, granularity):
    if granularity == "weekly":
        return value - timedelta(days=value.weekday())
    if granularity == "monthly":
        return value.replace(day=1)
    return value


def _next_period(start, granularity):
    if granularity == "weekly":
        return start + timedelta(days=7)
    if granularity == "monthly":
        if start.month == 12:
            return start.replace(year=start.year + 1, month=1, day=1)
        return start.replace(month=start.month + 1, day=1)
    return start + timedelta(days=1)


def _period_label(start, granularity, date_from, date_to):
    if granularity == "daily":
        return fdate(start)
    if granularity == "weekly":
        end = min(start + timedelta(days=6), date_to)
        if start.year == end.year and start.month == end.month:
            return f"{start.day:02d}–{end.day:02d} {start:%b %Y}"
        if start.year == end.year:
            return f"{start.day:02d} {start:%b} – {end.day:02d} {end:%b %Y}"
        return f"{start.day:02d} {start:%b %Y} – {end.day:02d} {end:%b %Y}"
    return f"{start:%b %Y}"


def _operations_summary_report(filters, date_from, date_to):
    granularity = filters.get("granularity") or "daily"
    if granularity not in {"daily", "weekly", "monthly"}:
        granularity = "daily"

    periods = {}
    order = []
    cursor = _period_start(date_from, granularity)
    while cursor <= date_to:
        order.append(cursor)
        periods[cursor] = {
            "attendance_records": 0,
            "present_days": 0,
            "worked": ZERO,
            "overtime": ZERO,
            "operations": 0,
            "operating": ZERO,
            "downtime": ZERO,
            "outputs": {},
            "mending_completed": 0,
            "bobbin_issued": 0,
            "bobbin_returned": 0,
        }
        cursor = _next_period(cursor, granularity)

    def bucket(day):
        return periods.get(_period_start(day, granularity))

    for item in Attendance.objects.filter(date__range=(date_from, date_to)).values(
        "date", "status", "worked_hours", "overtime_hours"
    ):
        target = bucket(item["date"])
        if target is None:
            continue
        target["attendance_records"] += 1
        if item["status"] in {
            Attendance.Status.PRESENT,
            Attendance.Status.LATE,
            Attendance.Status.HALF_DAY,
        }:
            target["present_days"] += 1
        target["worked"] += dec(item["worked_hours"])
        target["overtime"] += dec(item["overtime_hours"])

    for item in MachineOperation.objects.filter(date__range=(date_from, date_to)).values(
        "date", "operating_hours", "downtime_hours", "production_output", "output_unit"
    ):
        target = bucket(item["date"])
        if target is None:
            continue
        target["operations"] += 1
        target["operating"] += dec(item["operating_hours"])
        target["downtime"] += dec(item["downtime_hours"])
        unit = item["output_unit"]
        target["outputs"][unit] = target["outputs"].get(unit, ZERO) + dec(item["production_output"])

    for item in BobbinTransaction.objects.filter(
        transaction_date__range=(date_from, date_to)
    ).values("transaction_date", "transaction_type", "quantity"):
        target = bucket(item["transaction_date"])
        if target is None:
            continue
        if item["transaction_type"] == BobbinTransaction.Type.ISSUE:
            target["bobbin_issued"] += item["quantity"] or 0
        else:
            target["bobbin_returned"] += item["quantity"] or 0

    for item in (
        MendingActivity.objects.filter(
            status=MendingActivity.Status.COMPLETED,
            completed_at__date__range=(date_from, date_to),
        )
        .values("completed_at__date")
        .annotate(total=Count("id"))
    ):
        day = item["completed_at__date"]
        target = bucket(day)
        if target is not None:
            target["mending_completed"] += item["total"] or 0

    rows = []
    grand = {
        "attendance_records": 0,
        "present_days": 0,
        "worked": ZERO,
        "overtime": ZERO,
        "operations": 0,
        "operating": ZERO,
        "downtime": ZERO,
        "outputs": {},
        "mending_completed": 0,
        "bobbin_issued": 0,
        "bobbin_returned": 0,
    }
    for start in order:
        item = periods[start]
        for key in (
            "attendance_records", "present_days", "worked", "overtime", "operations",
            "operating", "downtime", "mending_completed", "bobbin_issued", "bobbin_returned",
        ):
            grand[key] += item[key]
        for unit, total in item["outputs"].items():
            grand["outputs"][unit] = grand["outputs"].get(unit, ZERO) + total
        rows.append(
            [
                _period_label(start, granularity, date_from, date_to),
                item["attendance_records"],
                item["present_days"],
                q2(item["worked"]),
                q2(item["overtime"]),
                item["operations"],
                q2(item["operating"]),
                q2(item["downtime"]),
                outputs_summary(item["outputs"]),
                item["mending_completed"],
                item["bobbin_issued"],
                item["bobbin_returned"],
            ]
        )

    granularity_label = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly"}[granularity]
    result = ReportResult(
        key="operations_summary",
        title=REPORT_BY_KEY["operations_summary"]["title"],
        description=REPORT_BY_KEY["operations_summary"]["description"],
        columns=[
            col("Period"), col("Att. Records", True), col("Present Days", True),
            col("Worked Hrs", True), col("Overtime Hrs", True), col("Machine Ops", True),
            col("Operating Hrs", True), col("Downtime Hrs", True), col("Production Output"),
            col("Mending Done", True), col("Bobbins Issued", True), col("Bobbins Returned", True),
        ],
        rows=rows,
        summary=[
            ("Granularity", f"{granularity_label} ({len(rows)} periods)"),
            ("Attendance Records", grand["attendance_records"]),
            ("Present Days", grand["present_days"]),
            ("Worked Hours", q2(grand["worked"])),
            ("Overtime Hours", q2(grand["overtime"])),
            ("Machine Operations", grand["operations"]),
            ("Operating Hours", q2(grand["operating"])),
            ("Downtime Hours", q2(grand["downtime"])),
            ("Production Output", outputs_summary(grand["outputs"])),
            ("Mending Completed", grand["mending_completed"]),
            ("Bobbins Issued", grand["bobbin_issued"]),
            ("Bobbins Returned", grand["bobbin_returned"]),
        ],
        period_label=f"{fdate(date_from)} – {fdate(date_to)}",
        subtitle=_subtitle(date_from, date_to, extra=[f"Grouped: {granularity_label.lower()}"]),
        notes=[
            "Production output is listed per output unit and is never combined across different units.",
            "Attendance and machine operations are bucketed by their record date; mending is counted on its completion date; bobbin movements use the transaction date.",
            "Weekly periods run Monday to Sunday.",
        ],
    )
    return result


BUILDERS = {
    "attendance": _attendance_report,
    "attendance_monthly": _attendance_monthly_report,
    "production_employee": _production_employee_report,
    "production_machine": _production_machine_report,
    "machine_utilisation": _machine_utilisation_report,
    "bobbin": _bobbin_report,
    "mending": _mending_report,
    "operations_summary": _operations_summary_report,
}


def normalize_dates(date_from=None, date_to=None):
    today = timezone.localdate()
    date_from = date_from or today.replace(day=1)
    date_to = date_to or today
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    return date_from, date_to


def build_report(report_key, user, filters=None):
    """Build a report for ``user``; enforces report-level role scoping."""
    if report_key not in REPORT_BY_KEY:
        raise ValueError(f"Unknown report '{report_key}'.")
    if report_key not in allowed_report_keys(user):
        raise PermissionDenied("Your role does not have access to this report.")

    filters = dict(filters or {})
    date_from, date_to = normalize_dates(filters.get("date_from"), filters.get("date_to"))
    filters["date_from"] = date_from
    filters["date_to"] = date_to

    # Role scoping of filters.
    if not user.has_any_role(User.Role.SUPERVISOR) and user.role == User.Role.OPERATOR:
        filters.pop("department_id", None)
        if report_key == "production_employee":
            filters["employee_id"] = getattr(user, "employee_id", None) or -1
        elif report_key in {"production_machine", "machine_utilisation"}:
            allowed_ids = assigned_machine_ids(user)
            requested_machine = filters.get("machine_id")
            if requested_machine and requested_machine not in allowed_ids:
                raise PermissionDenied("You can only report on machines assigned to you.")
            filters["allowed_machine_ids"] = allowed_ids
        else:
            filters["employee_id"] = -1

    result = BUILDERS[report_key](filters, date_from, date_to)
    result.filters_spec = list(REPORT_BY_KEY[report_key]["filters"])
    if not user.has_any_role(User.Role.SUPERVISOR) and user.role == User.Role.OPERATOR:
        result.filters_spec = [item for item in result.filters_spec if item not in {"employee", "department"}]
    return result
