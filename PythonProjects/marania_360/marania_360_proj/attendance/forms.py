from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils import timezone

from attendance.models import Attendance, AttendancePunch
from core.forms import (
    FlexibleTimeField,
    StyledFormMixin,
    date_widget,
    time_entry_widget,
)
from employees.models import Employee

WORKING_STATUSES = {
    Attendance.Status.PRESENT,
    Attendance.Status.LATE,
    Attendance.Status.HALF_DAY,
}


class AttendanceForm(StyledFormMixin, forms.ModelForm):
    """Daily attendance header; check-in/out intervals live in the formset."""

    class Meta:
        model = Attendance
        fields = ("employee", "date", "status", "remarks")
        widgets = {
            "date": date_widget(),
            "remarks": forms.TextInput(attrs={"placeholder": "Optional note"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = Employee.objects.order_by("employee_id")
        self.fields["employee"].empty_label = "Select employee…"
        self.fields["remarks"].widget.attrs["placeholder"] = "Optional note"
        if not self.instance.pk:
            self.fields["date"].initial = timezone.localdate()
            self.fields["status"].initial = Attendance.Status.PRESENT
        self.fields["status"].widget.attrs["data-attendance-status"] = "1"


class AttendancePunchForm(StyledFormMixin, forms.ModelForm):
    check_in = FlexibleTimeField(required=False, widget=time_entry_widget(), label="Check-in")
    check_out = FlexibleTimeField(required=False, widget=time_entry_widget(), label="Check-out")

    class Meta:
        model = AttendancePunch
        fields = ("check_in", "check_out")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["check_in"].required = False
        self.fields["check_out"].required = False
        self.fields["check_in"].widget.attrs["data-punch-in"] = "1"
        self.fields["check_out"].widget.attrs["data-punch-out"] = "1"

    def clean(self):
        cleaned = super().clean()
        check_in = cleaned.get("check_in")
        check_out = cleaned.get("check_out")

        if not check_in and not check_out:
            # Empty extra row – ignored by the formset.
            return cleaned
        if not check_in:
            self.add_error("check_in", "Check-in time is required for this interval.")
        elif check_out:
            start = check_in.hour * 60 + check_in.minute
            end = check_out.hour * 60 + check_out.minute
            if end <= start:
                self.add_error(
                    "check_out",
                    "Check-out must be later than check-in. Overnight intervals crossing "
                    "midnight should be recorded as separate days.",
                )
        return cleaned


class AttendancePunchFormSet(BaseInlineFormSet):
    """Validates the sequence of punches for one attendance day.

    Rules:
    - Working statuses need at least one punch.
    - Check-out cannot be earlier than check-in (enforced per form).
    - Only the latest interval may be open (no check-out yet).
    - Intervals cannot overlap.
    - Non-working statuses (Absent / On Leave) remove any punch rows.
    """

    def clean(self):
        super().clean()
        if any(self.errors):
            return

        status = self.instance.status
        active = []
        for form in self.forms:
            cleaned = getattr(form, "cleaned_data", None)
            if not cleaned or cleaned.get("DELETE"):
                continue
            check_in = cleaned.get("check_in")
            check_out = cleaned.get("check_out")
            if not check_in and not check_out:
                continue
            active.append({"form": form, "check_in": check_in, "check_out": check_out})

        if status not in WORKING_STATUSES:
            # Switching a day to Absent / On Leave discards the intervals.
            for form in self.forms:
                cleaned = getattr(form, "cleaned_data", None)
                if cleaned and (cleaned.get("check_in") or cleaned.get("check_out")):
                    cleaned["DELETE"] = True
            return

        if not active:
            raise ValidationError(
                "Add at least one check-in interval for Present, Late or Half Day attendance."
            )

        active_sorted = sorted(active, key=lambda item: item["check_in"])
        open_intervals = [item for item in active_sorted if item["check_out"] is None]
        if len(open_intervals) > 1:
            for item in open_intervals[:-1]:
                item["form"].add_error(
                    "check_out", "Only the latest interval may be open without a check-out time."
                )
        elif open_intervals and active_sorted[-1] is not open_intervals[0]:
            open_intervals[0]["form"].add_error(
                "check_out", "Only the latest interval may be open without a check-out time."
            )

        for previous, current in zip(active_sorted, active_sorted[1:]):
            if previous["check_out"] is None:
                continue
            if previous["check_out"] > current["check_in"]:
                current["form"].add_error(
                    "check_in",
                    "This interval overlaps the previous one. Check-out must be at or "
                    "before the next check-in.",
                )


AttendancePunchFormSet = inlineformset_factory(
    Attendance,
    AttendancePunch,
    form=AttendancePunchForm,
    formset=AttendancePunchFormSet,
    extra=1,
    can_delete=True,
    validate_min=False,
)
