"""Bulk attendance for one employee and one month.

Upload lines look like ``DD-MM-YYYY/check-in/check-out`` (for example
``01-12-2026/07:00 AM/06:30 PM``). Several lines for the same date become
several check-in/check-out intervals on that day.
"""
import calendar
import math
import re
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from attendance.models import (
    Attendance,
    AttendancePunch,
    calculate_overtime,
    calculate_worked_hours,
)
from core.forms import parse_flexible_time

MAX_UPLOAD_BYTES = 200 * 1024
LINE_PATTERN = re.compile(
    r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\s*[/,|;\t]\s*([^/,|;\t]+?)\s*[/,|;\t]\s*([^/,|;\t]+?)$"
)
MONTH_PATTERN = re.compile(r"^(\d{4})-(\d{1,2})$")
FORMAT_HELP = "Use DD-MM-YYYY/check-in/check-out, for example 01-12-2026/07:00 AM/06:30 PM"
ZERO = Decimal("0.00")


@dataclass(frozen=True)
class BulkInterval:
    check_in: time
    check_out: time
    line: int


def month_range(value=None):
    """(first day, last day, 'YYYY-MM') for a month value; defaults to the current month."""
    today = timezone.localdate()
    match = MONTH_PATTERN.match(str(value or "").strip())
    year, month = today.year, today.month
    if match and 1 <= int(match.group(2)) <= 12:
        year, month = int(match.group(1)), int(match.group(2))
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day), f"{year:04d}-{month:02d}"


def parse_bulk_text(text, month_start, month_end):
    """Parse uploaded lines.

    Returns ``(days, errors)`` where ``days`` maps each date to its intervals,
    sorted by check-in, and ``errors`` lists every problem found. Nothing should
    be saved while ``errors`` is not empty.
    """
    today = timezone.localdate()
    grouped = {}
    errors = []

    for number, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line or line.lower().startswith(("date", "#")):
            continue

        match = LINE_PATTERN.match(line)
        if not match:
            errors.append(f"Line {number}: {FORMAT_HELP}.")
            continue

        day_part, month_part, year_part, in_text, out_text = match.groups()
        try:
            day = date(int(year_part), int(month_part), int(day_part))
        except ValueError:
            errors.append(f"Line {number}: {day_part}-{month_part}-{year_part} is not a valid date.")
            continue
        if not month_start <= day <= month_end:
            errors.append(
                f"Line {number}: {day:%d-%m-%Y} is outside the selected month "
                f"({month_start:%B %Y})."
            )
            continue
        if day > today:
            errors.append(f"Line {number}: {day:%d-%m-%Y} is in the future.")
            continue

        try:
            check_in = parse_flexible_time(in_text)
            check_out = parse_flexible_time(out_text)
        except ValidationError as exc:
            errors.append(f"Line {number}: {exc.messages[0]}")
            continue
        if check_out <= check_in:
            errors.append(
                f"Line {number}: check-out must be later than check-in. Overnight "
                "intervals need separate days."
            )
            continue

        grouped.setdefault(day, []).append(BulkInterval(check_in, check_out, number))

    days = {}
    for day in sorted(grouped):
        intervals = sorted(grouped[day], key=lambda item: item.check_in)
        for previous, current in zip(intervals, intervals[1:]):
            if previous.check_out > current.check_in:
                errors.append(
                    f"Line {current.line}: {day:%d-%m-%Y} {current.check_in:%H:%M} overlaps "
                    f"the interval on line {previous.line}."
                )
        days[day] = intervals
    return days, errors


def round_up_hours(worked_hours, grace_minutes=0):
    """Round worked hours up to the next full hour.

    ``grace_minutes`` is how many minutes past a full hour are still treated as
    that hour (for example worked 8h 10m with grace 15 rounds to 8h; 8h 20m
    rounds to 9h). A value of 0 rounds any partial hour up.
    """
    minutes = int(
        (Decimal(str(worked_hours or 0)) * 60).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )
    if minutes <= 0:
        return ZERO
    grace = max(0, min(120, int(grace_minutes or 0)))
    rounded_minutes = int(math.ceil((minutes - grace) / 60)) * 60
    return (Decimal(max(0, rounded_minutes)) / Decimal(60)).quantize(Decimal("0.01"))


def summarize_intervals(intervals):
    """Worked hours and overtime for a day's intervals, using the attendance rules."""
    worked = sum(
        (calculate_worked_hours(item.check_in, item.check_out) for item in intervals),
        ZERO,
    )
    worked = Decimal(worked).quantize(Decimal("0.01"))
    return worked, calculate_overtime(Attendance.Status.PRESENT, worked)


@transaction.atomic
def apply_bulk_days(employee, days, replace_existing):
    """Create one attendance day per date. Returns counts of what happened."""
    existing = {
        record.date: record
        for record in Attendance.objects.filter(employee=employee, date__in=list(days))
    }
    counts = {"created": 0, "replaced": 0, "skipped": 0}
    for day, intervals in days.items():
        record = existing.get(day)
        if record and not replace_existing:
            counts["skipped"] += 1
            continue
        if record:
            record.delete()
            counts["replaced"] += 1
        else:
            counts["created"] += 1

        attendance = Attendance.objects.create(
            employee=employee,
            date=day,
            status=Attendance.Status.PRESENT,
            remarks="Bulk upload",
        )
        for item in intervals:
            AttendancePunch.objects.create(
                attendance=attendance, check_in=item.check_in, check_out=item.check_out
            )
        attendance.recalculate_hours(commit=True)
    return counts


def clear_attendance(employee, month_start, month_end, ids=None):
    """Delete attendance days (and their intervals) for one month. ``ids`` limits it."""
    queryset = Attendance.objects.filter(employee=employee, date__range=(month_start, month_end))
    if ids is not None:
        queryset = queryset.filter(pk__in=ids)
    count = queryset.count()
    queryset.delete()
    return count
