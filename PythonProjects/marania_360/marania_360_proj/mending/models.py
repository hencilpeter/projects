from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from employees.models import Employee


class MendingActivity(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    work_date = models.DateField(default=timezone.localdate, db_index=True)
    lot_number = models.CharField(
        max_length=100, blank=True, help_text="Lot, batch, roll or fabric reference (optional)."
    )
    description = models.TextField(help_text="What needs to be mended and any specific instructions.")
    assigned_to = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="mending_activities"
    )
    quantity_assigned = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1)], help_text="Pieces / units assigned."
    )
    quantity_completed = models.PositiveIntegerField(default=0, validators=[MinValueValidator(0)])
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, help_text="Progress notes, inspection remarks or follow-up.")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_mending_activities",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-work_date", "-id"]
        indexes = [
            models.Index(fields=["status", "work_date"]),
            models.Index(fields=["assigned_to", "status"]),
        ]

    def __str__(self):
        reference = self.lot_number or f"#{self.pk or 'new'}"
        return f"Mending {reference} – {self.assigned_to.full_name} – {self.get_status_display()}"

    @property
    def status_css(self):
        return {
            self.Status.PENDING: "warning",
            self.Status.IN_PROGRESS: "info",
            self.Status.COMPLETED: "success",
            self.Status.CANCELLED: "neutral",
        }.get(self.status, "neutral")

    @property
    def is_open(self):
        return self.status in {self.Status.PENDING, self.Status.IN_PROGRESS}

    @property
    def duration_display(self):
        if not self.started_at or not self.completed_at:
            return "—"
        total_seconds = max(0, int((self.completed_at - self.started_at).total_seconds()))
        hours, remainder = divmod(total_seconds, 3600)
        minutes = remainder // 60
        if hours:
            return f"{hours}h {minutes:02d}m"
        return f"{minutes}m"

    def clean(self):
        errors = {}
        assigned = self.quantity_assigned or 0
        completed = self.quantity_completed or 0

        if completed > assigned:
            errors["quantity_completed"] = (
                "Completed quantity cannot be greater than the assigned quantity."
            )

        if self.started_at and self.completed_at and self.completed_at < self.started_at:
            errors["completed_at"] = "Completion time cannot be earlier than the start time."

        if self.status == self.Status.PENDING:
            if self.started_at or self.completed_at:
                errors["status"] = "Pending work cannot have start or completion times."
            if completed:
                errors["quantity_completed"] = "Pending work cannot have a completed quantity."
        elif self.status == self.Status.IN_PROGRESS:
            if not self.started_at:
                errors["started_at"] = "Start time is required for work in progress."
            if self.completed_at:
                errors["completed_at"] = "In-progress work cannot have a completion time."
        elif self.status == self.Status.COMPLETED:
            if not self.started_at:
                errors["started_at"] = "Start time is required for completed work."
            if not self.completed_at:
                errors["completed_at"] = "Completion time is required for completed work."
            if completed != assigned:
                errors["quantity_completed"] = (
                    "Completed quantity must equal the assigned quantity when marking work as completed."
                )
        elif self.status == self.Status.CANCELLED:
            if self.completed_at:
                errors["completed_at"] = "Cancelled work cannot have a completion time."

        if errors:
            raise ValidationError(errors)
