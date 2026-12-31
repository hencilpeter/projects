"""Dashboard context builders, tailored to each role."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance
from bobbins.models import BobbinTransaction
from core.models import AuditLog
from employees.models import Employee
from machines.models import Machine, MachineOperation
from machines.services import assigned_machine_ids, current_assignments_queryset
from mending.models import MendingActivity

ZERO = Decimal("0")
PRESENT_STATUSES = [
    Attendance.Status.PRESENT,
    Attendance.Status.LATE,
    Attendance.Status.HALF_DAY,
]
OPEN_MENDING = [MendingActivity.Status.PENDING, MendingActivity.Status.IN_PROGRESS]


def _sum(queryset, field):
    value = queryset.aggregate(total=Sum(field))["total"]
    return value if value is not None else ZERO


def _rate(numerator, denominator):
    if not denominator:
        return 0.0
    return round(float(numerator) / float(denominator) * 100, 1)


def _outputs(queryset):
    return [
        {"unit": dict(MachineOperation.OutputUnit.choices).get(row["output_unit"], row["output_unit"]), "total": row["total"] or ZERO}
        for row in queryset.values("output_unit")
        .annotate(total=Sum("production_output"))
        .order_by("output_unit")
    ]


def _attendance_trend(days=7, employee_id=None):
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    queryset = Attendance.objects.filter(date__range=(start, today))
    if employee_id is not None:
        queryset = queryset.filter(employee_id=employee_id)
    grouped = {
        row["date"]: row
        for row in queryset.values("date").annotate(
            total=Count("id"),
            present=Count("id", filter=Q(status__in=PRESENT_STATUSES)),
            absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
            on_leave=Count("id", filter=Q(status=Attendance.Status.ON_LEAVE)),
        )
    }
    max_total = max([row["total"] for row in grouped.values()] or [0])
    trend = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        row = grouped.get(day, {"total": 0, "present": 0, "absent": 0, "on_leave": 0})
        total = row["total"] or 0
        trend.append(
            {
                "date": day,
                "label": day.strftime("%a"),
                "day": day.strftime("%d %b"),
                "total": total,
                "present": row["present"] or 0,
                "absent": row["absent"] or 0,
                "on_leave": row["on_leave"] or 0,
                "bar_height": round(total / max_total * 100, 1) if max_total else 0,
                "present_share": round((row["present"] or 0) / total * 100, 1) if total else 0,
                "absent_share": round((row["absent"] or 0) / total * 100, 1) if total else 0,
                "leave_share": round((row["on_leave"] or 0) / total * 100, 1) if total else 0,
            }
        )
    return trend


def _production_trend(days=7, machine_ids=None, employee_id=None):
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    queryset = MachineOperation.objects.filter(date__range=(start, today))
    if machine_ids is not None:
        queryset = queryset.filter(machine_id__in=machine_ids)
    if employee_id is not None:
        queryset = queryset.filter(operator_id=employee_id)
    grouped = {
        row["date"]: row
        for row in queryset.values("date").annotate(
            output=Sum("production_output"),
            operating=Sum("operating_hours"),
            entries=Count("id"),
        )
    }
    max_output = max([float(row["output"] or 0) for row in grouped.values()] or [0])
    trend = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        row = grouped.get(day, {"output": ZERO, "operating": ZERO, "entries": 0})
        output = row["output"] or ZERO
        trend.append(
            {
                "date": day,
                "label": day.strftime("%a"),
                "day": day.strftime("%d %b"),
                "output": output,
                "operating": row["operating"] or ZERO,
                "entries": row["entries"] or 0,
                "bar_height": round(float(output) / max_output * 100, 1) if max_output else 0,
            }
        )
    return trend


def _bobbin_outstanding():
    issued = _sum(BobbinTransaction.objects.filter(transaction_type=BobbinTransaction.Type.ISSUE), "quantity")
    returned = _sum(BobbinTransaction.objects.filter(transaction_type=BobbinTransaction.Type.RETURN), "quantity")
    return int(issued - returned)


def _org_dashboard(today):
    month_start = today.replace(day=1)
    employee_stats = Employee.objects.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(status=Employee.Status.ACTIVE)),
        on_leave=Count("id", filter=Q(status=Employee.Status.ON_LEAVE)),
        new_this_month=Count("id", filter=Q(joining_date__gte=month_start)),
    )
    attendance_today = Attendance.objects.filter(date=today).aggregate(
        records=Count("id"),
        present=Count("id", filter=Q(status__in=PRESENT_STATUSES)),
        absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
        on_leave=Count("id", filter=Q(status=Attendance.Status.ON_LEAVE)),
    )
    attendance_month = Attendance.objects.filter(date__range=(month_start, today)).aggregate(
        records=Count("id"),
        present=Count("id", filter=Q(status__in=PRESENT_STATUSES)),
        worked=Sum("worked_hours"),
        overtime=Sum("overtime_hours"),
    )

    machine_stats = Machine.objects.aggregate(
        total=Count("id"),
        operational=Count("id", filter=Q(status=Machine.Status.OPERATIONAL)),
        maintenance=Count("id", filter=Q(status=Machine.Status.MAINTENANCE)),
        out_of_order=Count("id", filter=Q(status=Machine.Status.OUT_OF_ORDER)),
        idle=Count("id", filter=Q(status=Machine.Status.IDLE)),
    )
    ops_today_qs = MachineOperation.objects.filter(date=today)
    ops_month_qs = MachineOperation.objects.filter(date__range=(month_start, today))
    ops_today = ops_today_qs.aggregate(
        entries=Count("id"), operating=Sum("operating_hours"), downtime=Sum("downtime_hours")
    )
    ops_month = ops_month_qs.aggregate(
        entries=Count("id"), operating=Sum("operating_hours"), downtime=Sum("downtime_hours")
    )

    top_machines = list(
        ops_month_qs.values("machine__machine_number", "machine__name")
        .annotate(operating=Sum("operating_hours"), downtime=Sum("downtime_hours"))
        .order_by("-operating")[:5]
    )
    max_operating = max([float(row["operating"] or 0) for row in top_machines] or [0])
    for row in top_machines:
        row["operating"] = row["operating"] or ZERO
        row["downtime"] = row["downtime"] or ZERO
        row["bar_width"] = (
            round(float(row["operating"]) / max_operating * 100, 1) if max_operating else 0
        )

    mending_stats = MendingActivity.objects.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status=MendingActivity.Status.PENDING)),
        in_progress=Count("id", filter=Q(status=MendingActivity.Status.IN_PROGRESS)),
        completed=Count("id", filter=Q(status=MendingActivity.Status.COMPLETED)),
        cancelled=Count("id", filter=Q(status=MendingActivity.Status.CANCELLED)),
    )
    mending_stats["open"] = mending_stats["pending"] + mending_stats["in_progress"]
    mending_stats["completed_this_month"] = MendingActivity.objects.filter(
        status=MendingActivity.Status.COMPLETED, completed_at__date__range=(month_start, today)
    ).count()
    mending_total = mending_stats["total"] or 0
    mending_stats["completion_rate"] = _rate(mending_stats["completed"], mending_total)

    bobbin_month_qs = BobbinTransaction.objects.filter(transaction_date__range=(month_start, today))
    bobbin_month = bobbin_month_qs.aggregate(
        issued=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.ISSUE)),
        returned=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.RETURN)),
        damaged=Sum("damaged_quantity"),
        missing=Sum("missing_quantity"),
    )
    for key in ("issued", "returned", "damaged", "missing"):
        bobbin_month[key] = bobbin_month[key] or 0

    return {
        "dashboard_scope": "org",
        "employee_stats": employee_stats,
        "attendance_today": attendance_today,
        "attendance_rate_today": _rate(attendance_today["present"], attendance_today["records"]),
        "attendance_month": {
            **attendance_month,
            "worked": attendance_month["worked"] or ZERO,
            "overtime": attendance_month["overtime"] or ZERO,
            "attendance_rate": _rate(attendance_month["present"], attendance_month["records"]),
        },
        "machine_stats": machine_stats,
        "ops_today": {
            "entries": ops_today["entries"] or 0,
            "operating": ops_today["operating"] or ZERO,
            "downtime": ops_today["downtime"] or ZERO,
        },
        "ops_month": {
            "entries": ops_month["entries"] or 0,
            "operating": ops_month["operating"] or ZERO,
            "downtime": ops_month["downtime"] or ZERO,
        },
        "outputs_today": _outputs(ops_today_qs),
        "outputs_month": _outputs(ops_month_qs),
        "top_machines": top_machines,
        "mending_stats": mending_stats,
        "bobbin_outstanding": _bobbin_outstanding(),
        "bobbin_month": bobbin_month,
        "attendance_trend": _attendance_trend(),
        "production_trend": _production_trend(),
        "recent_activity": AuditLog.objects.select_related("user")[:7],
        "month_start": month_start,
    }


def _staff_dashboard(today):
    month_start = today.replace(day=1)
    employee_stats = Employee.objects.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(status=Employee.Status.ACTIVE)),
        on_leave=Count("id", filter=Q(status=Employee.Status.ON_LEAVE)),
        new_this_month=Count("id", filter=Q(joining_date__gte=month_start)),
    )
    attendance_today_qs = (
        Attendance.objects.filter(date=today)
        .select_related("employee")
        .prefetch_related("punches")
    )
    attendance_today = attendance_today_qs.aggregate(
        records=Count("id"),
        present=Count("id", filter=Q(status__in=PRESENT_STATUSES)),
        absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
        on_leave=Count("id", filter=Q(status=Attendance.Status.ON_LEAVE)),
    )
    attendance_month = Attendance.objects.filter(date__range=(month_start, today)).aggregate(
        records=Count("id"),
        present=Count("id", filter=Q(status__in=PRESENT_STATUSES)),
        worked=Sum("worked_hours"),
        overtime=Sum("overtime_hours"),
    )
    return {
        "dashboard_scope": "staff",
        "employee_stats": employee_stats,
        "attendance_today": attendance_today,
        "attendance_rate_today": _rate(attendance_today["present"], attendance_today["records"]),
        "attendance_month": {
            "records": attendance_month["records"] or 0,
            "present": attendance_month["present"] or 0,
            "worked": attendance_month["worked"] or ZERO,
            "overtime": attendance_month["overtime"] or ZERO,
            "attendance_rate": _rate(attendance_month["present"], attendance_month["records"]),
        },
        "today_attendance_records": attendance_today_qs.order_by("employee__employee_id")[:8],
        "attendance_trend": _attendance_trend(),
        "month_start": month_start,
    }


def _operator_dashboard(user, today):
    employee = getattr(user, "employee", None)
    machine_ids = assigned_machine_ids(user) if employee else []
    month_start = today.replace(day=1)
    machines = list(
        Machine.objects.filter(pk__in=machine_ids).order_by("machine_number")
    )
    active_assignments = []
    if employee and machine_ids:
        active_assignments = list(
            current_assignments_queryset(today)
            .filter(operator=employee, machine_id__in=machine_ids)
            .order_by("machine__machine_number")
        )

    scoped_ops_today = MachineOperation.objects.filter(date=today, machine_id__in=machine_ids)
    scoped_ops_month = MachineOperation.objects.filter(
        date__range=(month_start, today), machine_id__in=machine_ids
    )
    own_ops_month = scoped_ops_month.filter(operator=employee) if employee else MachineOperation.objects.none()

    own_attendance_today = (
        Attendance.objects.filter(employee=employee, date=today).first() if employee else None
    )
    own_attendance_month = (
        Attendance.objects.filter(employee=employee, date__range=(month_start, today)).aggregate(
            records=Count("id"),
            present=Count("id", filter=Q(status__in=PRESENT_STATUSES)),
            worked=Sum("worked_hours"),
            overtime=Sum("overtime_hours"),
        )
        if employee
        else {"records": 0, "present": 0, "worked": ZERO, "overtime": ZERO}
    )
    own_ops_today = (
        scoped_ops_today.filter(operator=employee) if employee else MachineOperation.objects.none()
    )

    return {
        "dashboard_scope": "operator",
        "operator_employee": employee,
        "assigned_machines": machines,
        "active_assignments": active_assignments,
        "assigned_machine_count": len(machine_ids),
        "scoped_ops_today": {
            "entries": scoped_ops_today.count(),
            "operating": _sum(scoped_ops_today, "operating_hours"),
            "downtime": _sum(scoped_ops_today, "downtime_hours"),
        },
        "scoped_outputs_today": _outputs(scoped_ops_today),
        "own_ops_month": {
            "entries": own_ops_month.count(),
            "operating": _sum(own_ops_month, "operating_hours"),
            "downtime": _sum(own_ops_month, "downtime_hours"),
        },
        "own_outputs_month": _outputs(own_ops_month),
        "own_attendance_today": own_attendance_today,
        "own_attendance_month": {
            "records": own_attendance_month["records"] or 0,
            "present": own_attendance_month["present"] or 0,
            "worked": own_attendance_month["worked"] or ZERO,
            "overtime": own_attendance_month["overtime"] or ZERO,
        },
        "own_ops_today": list(
            own_ops_today.select_related("machine").order_by("-date", "shift")[:5]
        ),
        "recent_operations": list(
            MachineOperation.objects.filter(machine_id__in=machine_ids)
            .select_related("machine", "operator")
            .order_by("-date", "-id")[:8]
        ),
        "production_trend": _production_trend(days=7, machine_ids=machine_ids),
        "month_start": month_start,
    }


def build_dashboard_context(user):
    today = timezone.localdate()
    if user.is_admin_role or user.role == User.Role.SUPERVISOR:
        return _org_dashboard(today)
    if user.role == User.Role.STAFF:
        return _staff_dashboard(today)
    return _operator_dashboard(user, today)
