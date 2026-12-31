from django import forms
from django.db.models import Q
from django.utils import timezone

from core.forms import StyledFormMixin, date_widget, time_widget
from employees.models import Employee
from machines.models import Machine, MachineAssignment, MachineOperation
from machines.services import assigned_machine_ids, is_operator_only


def _number_widget(step="0.01"):
    return forms.NumberInput(attrs={"step": step, "min": "0"})


class MachineForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Machine
        fields = (
            "machine_number",
            "name",
            "machine_type",
            "manufacturer",
            "model_number",
            "location",
            "capacity_per_hour",
            "status",
            "installation_date",
            "notes",
        )
        widgets = {
            "installation_date": date_widget(),
            "capacity_per_hour": _number_widget("0.01"),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["machine_number"].widget.attrs["placeholder"] = "e.g. M-001"
        self.fields["machine_number"].widget.attrs["style"] = "text-transform:uppercase"
        if not self.instance.pk:
            self.fields["status"].initial = Machine.Status.OPERATIONAL


class MachineAssignmentForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = MachineAssignment
        fields = ("machine", "operator", "shift", "assigned_date", "end_date", "remarks")
        widgets = {
            "assigned_date": date_widget(),
            "end_date": date_widget(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["machine"].queryset = Machine.objects.order_by("machine_number")
        self.fields["machine"].empty_label = "Select machine…"
        operators = Employee.objects.filter(status=Employee.Status.ACTIVE)
        if self.instance.pk and self.instance.operator_id:
            operators = Employee.objects.filter(
                Q(status=Employee.Status.ACTIVE) | Q(pk=self.instance.operator_id)
            )
        self.fields["operator"].queryset = operators.order_by("employee_id")
        self.fields["operator"].empty_label = "Select operator…"
        self.fields["end_date"].help_text = "Leave blank for an ongoing assignment."
        if not self.instance.pk:
            self.fields["assigned_date"].initial = timezone.localdate()
            self.fields["shift"].initial = MachineAssignment.Shift.DAY


class MachineOperationForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = MachineOperation
        fields = (
            "machine",
            "operator",
            "date",
            "shift",
            "start_time",
            "end_time",
            "operating_hours",
            "downtime_hours",
            "production_output",
            "output_unit",
            "downtime_reason",
            "remarks",
        )
        widgets = {
            "date": date_widget(),
            "start_time": time_widget(),
            "end_time": time_widget(),
            "operating_hours": _number_widget("0.01"),
            "downtime_hours": _number_widget("0.01"),
            "production_output": _number_widget("0.01"),
            "downtime_reason": forms.TextInput(
                attrs={"placeholder": "Reason for any downtime (optional)"}
            ),
            "remarks": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        operator_mode = self.user is not None and is_operator_only(self.user)

        if operator_mode:
            # Operators record operations only for themselves on assigned machines.
            self.fields.pop("operator", None)
            self.fields["machine"].queryset = Machine.objects.filter(
                pk__in=assigned_machine_ids(self.user)
            ).order_by("machine_number")
            self.fields["machine"].empty_label = "Select assigned machine…"
            if not self.instance.pk:
                self.instance.operator = self.user.employee
        else:
            operators = Employee.objects.filter(status=Employee.Status.ACTIVE)
            if self.instance.pk and self.instance.operator_id:
                operators = Employee.objects.filter(
                    Q(status=Employee.Status.ACTIVE) | Q(pk=self.instance.operator_id)
                )
            self.fields["machine"].empty_label = "Select machine…"
            self.fields["operator"].queryset = operators.order_by("employee_id")
            self.fields["operator"].empty_label = "Select operator…"

        if not self.instance.pk:
            self.fields["date"].initial = timezone.localdate()
            self.fields["shift"].initial = MachineOperation.Shift.DAY
            self.fields["operating_hours"].initial = 8
            self.fields["downtime_hours"].initial = 0
            self.fields["production_output"].initial = 0
            self.fields["output_unit"].initial = MachineOperation.OutputUnit.PIECES

    def clean(self):
        cleaned = super().clean()
        if "date" in cleaned and cleaned["date"] and cleaned["date"] > timezone.localdate():
            self.add_error("date", "Machine operations cannot be recorded for a future date.")
        return cleaned
