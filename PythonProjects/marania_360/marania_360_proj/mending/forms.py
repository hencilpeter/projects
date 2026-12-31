from django import forms
from django.db.models import Q
from django.utils import timezone

from core.forms import StyledFormMixin, date_widget, datetime_widget
from employees.models import Employee
from mending.models import MendingActivity


def _count_widget():
    return forms.NumberInput(attrs={"min": "0", "step": "1"})


class MendingActivityForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = MendingActivity
        fields = (
            "work_date",
            "lot_number",
            "description",
            "assigned_to",
            "quantity_assigned",
            "quantity_completed",
            "status",
            "started_at",
            "completed_at",
            "notes",
        )
        widgets = {
            "work_date": date_widget(),
            "started_at": datetime_widget(),
            "completed_at": datetime_widget(),
            "quantity_assigned": _count_widget(),
            "quantity_completed": _count_widget(),
            "description": forms.Textarea(attrs={"rows": 3}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        employees = Employee.objects.filter(status=Employee.Status.ACTIVE)
        if self.instance.pk and self.instance.assigned_to_id:
            employees = Employee.objects.filter(
                Q(status=Employee.Status.ACTIVE) | Q(pk=self.instance.assigned_to_id)
            )
        self.fields["assigned_to"].queryset = employees.order_by("employee_id")
        self.fields["assigned_to"].empty_label = "Select employee…"
        self.fields["lot_number"].widget.attrs["placeholder"] = "e.g. LOT-2027-014 / Roll 12"
        self.fields["description"].widget.attrs["placeholder"] = (
            "Describe the mending work required..."
        )
        self.fields["notes"].widget.attrs["placeholder"] = (
            "Optional progress or inspection notes..."
        )
        self.fields["started_at"].help_text = (
            "Set automatically when you use Start or when status is In Progress."
        )
        self.fields["completed_at"].help_text = (
            "Set automatically when you use Complete or when status is Completed."
        )
        self.fields["quantity_completed"].required = False
        self.fields["status"].widget.attrs["data-mending-status"] = "1"
        self.fields["started_at"].widget.attrs["data-mending-start"] = "1"
        self.fields["completed_at"].widget.attrs["data-mending-complete"] = "1"
        self.fields["quantity_completed"].widget.attrs["data-mending-qty-done"] = "1"
        self.fields["quantity_assigned"].widget.attrs["data-mending-qty-assigned"] = "1"
        if not self.instance.pk:
            self.fields["work_date"].initial = timezone.localdate()
            self.fields["status"].initial = MendingActivity.Status.PENDING
            self.fields["quantity_assigned"].initial = 1
            self.fields["quantity_completed"].initial = 0

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status")
        started_at = cleaned.get("started_at")
        completed_at = cleaned.get("completed_at")
        assigned = cleaned.get("quantity_assigned")
        completed = cleaned.get("quantity_completed")
        now = timezone.localtime(timezone.now())

        if status == MendingActivity.Status.PENDING:
            cleaned["started_at"] = None
            cleaned["completed_at"] = None
            cleaned["quantity_completed"] = 0
        elif status == MendingActivity.Status.IN_PROGRESS:
            cleaned["started_at"] = started_at or now
            cleaned["completed_at"] = None
            cleaned["quantity_completed"] = completed or 0
        elif status == MendingActivity.Status.COMPLETED:
            cleaned["completed_at"] = completed_at or now
            cleaned["started_at"] = started_at or cleaned["completed_at"]
            if not completed:
                # Marking work completed without typing a quantity closes the full job.
                cleaned["quantity_completed"] = assigned or 0
        elif status == MendingActivity.Status.CANCELLED:
            cleaned["completed_at"] = None

        return cleaned
