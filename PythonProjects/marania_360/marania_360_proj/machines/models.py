from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from employees.models import Employee


class Machine(models.Model):
    class Status(models.TextChoices):
        OPERATIONAL = "OPERATIONAL", "Operational"
        MAINTENANCE = "MAINTENANCE", "Under Maintenance"
        OUT_OF_ORDER = "OUT_OF_ORDER", "Out of Order"
        IDLE = "IDLE", "Idle / Standby"

    machine_number = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    machine_type = models.CharField(max_length=100)
    manufacturer = models.CharField(max_length=120, blank=True)
    model_number = models.CharField(max_length=80, blank=True)
    location = models.CharField(max_length=120, blank=True)
    capacity_per_hour = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Rated capacity per hour (optional).",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.OPERATIONAL, db_index=True
    )
    installation_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["machine_number"]

    def __str__(self):
        return f"{self.machine_number} – {self.name}"

    def save(self, *args, **kwargs):
        self.machine_number = (self.machine_number or "").strip().upper()
        super().save(*args, **kwargs)

    @property
    def status_css(self):
        return {
            self.Status.OPERATIONAL: "success",
            self.Status.MAINTENANCE: "warning",
            self.Status.OUT_OF_ORDER: "danger",
            self.Status.IDLE: "neutral",
        }.get(self.status, "neutral")

    def clean(self):
        errors = {}
        today = timezone.localdate()
        if self.installation_date and self.installation_date > today:
            errors["installation_date"] = "Installation date cannot be in the future."
        if errors:
            raise ValidationError(errors)


class MachineAssignment(models.Model):
    class Shift(models.TextChoices):
        DAY = "DAY", "Day Shift"
        NIGHT = "NIGHT", "Night Shift"
        GENERAL = "GENERAL", "General Shift"

    machine = models.ForeignKey(
        Machine, on_delete=models.PROTECT, related_name="assignments"
    )
    operator = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="machine_assignments"
    )
    assigned_date = models.DateField(default=timezone.localdate)
    end_date = models.DateField(null=True, blank=True)
    shift = models.CharField(max_length=20, choices=Shift.choices, default=Shift.DAY)
    remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-assigned_date", "-id"]
        indexes = [
            models.Index(fields=["machine", "shift", "end_date"]),
            models.Index(fields=["operator", "end_date"]),
        ]

    def __str__(self):
        return f"{self.machine.machine_number} · {self.operator.full_name} · {self.get_shift_display()}"

    @property
    def is_current(self):
        today = timezone.localdate()
        if self.assigned_date > today:
            return False
        return self.end_date is None or self.end_date >= today

    @property
    def status_label(self):
        if self.is_current:
            return "Active"
        if self.assigned_date > timezone.localdate():
            return "Scheduled"
        return "Ended"

    @property
    def status_css(self):
        return {"Active": "success", "Scheduled": "info", "Ended": "neutral"}.get(
            self.status_label, "neutral"
        )

    def _overlap_queryset(self, **filters):
        """Assignments overlapping this assignment's date interval, same shift rules."""
        queryset = MachineAssignment.objects.exclude(pk=self.pk).filter(**filters)
        if self.shift == self.Shift.GENERAL:
            shift_filter = Q()
        else:
            shift_filter = Q(shift=self.shift) | Q(shift=self.Shift.GENERAL)
        queryset = queryset.filter(shift_filter)
        queryset = queryset.filter(
            Q(end_date__isnull=True) | Q(end_date__gte=self.assigned_date)
        )
        if self.end_date:
            queryset = queryset.filter(assigned_date__lte=self.end_date)
        return queryset

    def clean(self):
        errors = {}
        if self.end_date and self.assigned_date and self.end_date < self.assigned_date:
            errors["end_date"] = "End date cannot be earlier than the assigned date."
        if not errors and self.machine_id and self.operator_id and self.assigned_date:
            if self._overlap_queryset(machine_id=self.machine_id).exists():
                errors["shift"] = (
                    "This machine already has an operator assigned for an overlapping "
                    "period on this shift."
                )
            elif self._overlap_queryset(operator_id=self.operator_id).exists():
                errors["operator"] = (
                    "This operator is already assigned to another machine for an "
                    "overlapping period on this shift."
                )
        if errors:
            raise ValidationError(errors)


class MachineOperation(models.Model):
    class Shift(models.TextChoices):
        DAY = "DAY", "Day Shift"
        NIGHT = "NIGHT", "Night Shift"
        GENERAL = "GENERAL", "General Shift"

    class OutputUnit(models.TextChoices):
        PIECES = "PIECES", "Pieces"
        METERS = "METERS", "Meters"
        KILOGRAMS = "KILOGRAMS", "Kilograms"
        ROLLS = "ROLLS", "Rolls"
        UNITS = "UNITS", "Units"

    machine = models.ForeignKey(
        Machine, on_delete=models.PROTECT, related_name="operations"
    )
    operator = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="machine_operations"
    )
    date = models.DateField(default=timezone.localdate, db_index=True)
    shift = models.CharField(max_length=20, choices=Shift.choices, default=Shift.DAY)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    operating_hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(Decimal("0"))],
    )
    downtime_hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(Decimal("0"))],
    )
    production_output = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(Decimal("0"))],
    )
    output_unit = models.CharField(
        max_length=20, choices=OutputUnit.choices, default=OutputUnit.PIECES
    )
    downtime_reason = models.CharField(max_length=255, blank=True)
    remarks = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recorded_operations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "machine__machine_number", "shift"]
        constraints = [
            models.UniqueConstraint(
                fields=["machine", "date", "shift"],
                name="unique_machine_operation_per_shift",
                violation_error_message=(
                    "An operation record already exists for this machine, date and shift."
                ),
            ),
            models.CheckConstraint(
                check=Q(operating_hours__gte=0), name="operation_operating_hours_gte_0"
            ),
            models.CheckConstraint(
                check=Q(downtime_hours__gte=0), name="operation_downtime_hours_gte_0"
            ),
            models.CheckConstraint(
                check=Q(production_output__gte=0), name="operation_output_gte_0"
            ),
        ]
        indexes = [
            models.Index(fields=["date", "machine"]),
            models.Index(fields=["date", "operator"]),
        ]

    def __str__(self):
        return f"{self.machine.machine_number} · {self.date:%d %b %Y} · {self.get_shift_display()}"

    @property
    def shift_css(self):
        return {
            self.Shift.DAY: "warning",
            self.Shift.NIGHT: "purple",
            self.Shift.GENERAL: "info",
        }.get(self.shift, "neutral")

    @property
    def total_hours(self):
        return (self.operating_hours or Decimal("0")) + (self.downtime_hours or Decimal("0"))

    def clean(self):
        errors = {}
        today = timezone.localdate()
        if self.date and self.date > today:
            errors["date"] = "Machine operations cannot be recorded for a future date."

        operating = self.operating_hours or Decimal("0")
        downtime = self.downtime_hours or Decimal("0")
        if operating + downtime > Decimal("24"):
            errors["operating_hours"] = (
                "Operating hours plus downtime hours cannot exceed 24 hours for a day."
            )

        if self.start_time and self.end_time:
            start = self.start_time.hour * 60 + self.start_time.minute
            end = self.end_time.hour * 60 + self.end_time.minute
            if end <= start:
                errors["end_time"] = "End time must be later than start time."
        elif bool(self.start_time) != bool(self.end_time):
            errors["end_time"] = "Enter both start and end time, or leave both blank."

        if errors:
            raise ValidationError(errors)
