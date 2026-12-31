from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from employees.models import Employee


TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value):
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def calculate_worked_hours(check_in, check_out):
    """Worked hours for one check-in/check-out interval.

    The unpaid break is deducted only when this interval is longer than
    ``BREAK_THRESHOLD_HOURS`` (default: 6 hours). Gaps between separate
    intervals (for example a lunch break between two punches) are already
    unpaid, so no additional break is deducted from those intervals.
    """
    if not check_in or not check_out:
        return ZERO

    start_minutes = check_in.hour * 60 + check_in.minute
    end_minutes = check_out.hour * 60 + check_out.minute
    if end_minutes <= start_minutes:
        return ZERO

    duration = Decimal(end_minutes - start_minutes) / Decimal(60)
    threshold = Decimal(str(getattr(settings, "BREAK_THRESHOLD_HOURS", 6)))
    break_hours = Decimal(str(getattr(settings, "BREAK_HOURS", 1)))
    if duration > threshold:
        duration -= break_hours
    return _q2(max(Decimal("0.00"), duration))


def calculate_overtime(status, worked_hours):
    """Overtime is daily worked time above the standard shift on working days."""
    if status in {Attendance.Status.PRESENT, Attendance.Status.LATE}:
        standard = Decimal(str(getattr(settings, "STANDARD_WORK_HOURS", 8)))
        return _q2(max(Decimal("0.00"), Decimal(worked_hours or 0) - standard))
    return ZERO


class Attendance(models.Model):
    """One attendance day per employee.

    An employee can check in and out several times on the same day. Each
    interval is stored as an ``AttendancePunch`` row; daily worked hours are
    the sum of interval hours and overtime is calculated on the daily total.
    """

    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        LATE = "LATE", "Late"
        HALF_DAY = "HALF_DAY", "Half Day"
        ON_LEAVE = "ON_LEAVE", "On Leave"
        ABSENT = "ABSENT", "Absent"

    employee = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="attendances"
    )
    date = models.DateField(default=timezone.localdate, db_index=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PRESENT
    )
    worked_hours = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    overtime_hours = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "employee__employee_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee", "date"], name="unique_attendance_employee_date"
            )
        ]
        indexes = [
            models.Index(fields=["date", "status"]),
        ]

    def __str__(self):
        return f"{self.employee.employee_id} · {self.date:%d %b %Y} · {self.get_status_display()}"

    @property
    def status_css(self):
        return {
            self.Status.PRESENT: "success",
            self.Status.LATE: "warning",
            self.Status.HALF_DAY: "info",
            self.Status.ON_LEAVE: "purple",
            self.Status.ABSENT: "danger",
        }.get(self.status, "neutral")

    @property
    def is_working_day(self):
        return self.status in {
            self.Status.PRESENT,
            self.Status.LATE,
            self.Status.HALF_DAY,
        }

    # -- punch helpers used by lists, dashboards and reports ----------------
    @property
    def first_check_in(self):
        punches = list(self.punches.all())
        return punches[0].check_in if punches else None

    @property
    def last_check_out(self):
        punches = list(self.punches.all())
        return punches[-1].check_out if punches else None

    @property
    def punch_count(self):
        return len(list(self.punches.all()))

    @property
    def has_open_punch(self):
        return any(punch.check_out is None for punch in self.punches.all())

    @property
    def interval_summary(self):
        """Readable list of intervals, e.g. ``09:00–13:00 · 14:00–18:00``."""
        punches = list(self.punches.all())
        if not punches:
            return "—"
        parts = []
        for punch in punches:
            check_out = punch.check_out.strftime("%H:%M") if punch.check_out else "open"
            parts.append(f"{punch.check_in.strftime('%H:%M')}–{check_out}")
        return " · ".join(parts)

    def clean(self):
        errors = {}
        today = timezone.localdate()
        if self.date and self.date > today:
            errors["date"] = "Attendance cannot be recorded for a future date."
        if errors:
            raise ValidationError(errors)

    def recalculate_hours(self, commit=True):
        """Recompute daily worked hours and overtime from all saved punches."""
        if self.pk and self.is_working_day:
            total = sum(
                (punch.worked_hours for punch in AttendancePunch.objects.filter(attendance_id=self.pk)),
                ZERO,
            )
        else:
            total = ZERO

        self.worked_hours = _q2(total)
        self.overtime_hours = (
            calculate_overtime(self.status, self.worked_hours)
            if self.is_working_day
            else ZERO
        )
        if commit and self.pk:
            self.updated_at = timezone.now()
            Attendance.objects.filter(pk=self.pk).update(
                worked_hours=self.worked_hours,
                overtime_hours=self.overtime_hours,
                updated_at=self.updated_at,
            )

    def save(self, *args, **kwargs):
        self.recalculate_hours(commit=False)
        super().save(*args, **kwargs)


class AttendancePunch(models.Model):
    """A single check-in/check-out interval belonging to an attendance day."""

    attendance = models.ForeignKey(
        Attendance, on_delete=models.CASCADE, related_name="punches"
    )
    check_in = models.TimeField()
    check_out = models.TimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["check_in", "id"]

    def __str__(self):
        check_out = self.check_out.strftime("%H:%M") if self.check_out else "open"
        return (
            f"{self.attendance.employee.employee_id} · {self.attendance.date:%d %b %Y} · "
            f"{self.check_in:%H:%M}–{check_out}"
        )

    @property
    def worked_hours(self):
        return calculate_worked_hours(self.check_in, self.check_out)

    @property
    def is_open(self):
        return self.check_out is None

    def clean(self):
        errors = {}
        if not self.check_in:
            errors["check_in"] = "Check-in time is required."
        if self.check_in and self.check_out:
            start = self.check_in.hour * 60 + self.check_in.minute
            end = self.check_out.hour * 60 + self.check_out.minute
            if end <= start:
                errors["check_out"] = (
                    "Check-out must be later than check-in. Overnight intervals crossing "
                    "midnight should be recorded as separate attendance days."
                )
        if errors:
            raise ValidationError(errors)
