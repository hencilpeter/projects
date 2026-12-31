from django import forms
from django.utils import timezone

from bobbins.models import BobbinTransaction
from core.forms import StyledFormMixin, date_widget
from employees.models import Employee
from machines.models import Machine

BREAKDOWN_FIELDS = (
    "good_quantity",
    "damaged_quantity",
    "missing_quantity",
    "unused_quantity",
)


def _count_widget():
    return forms.NumberInput(attrs={"min": "0", "step": "1"})


class BobbinTransactionForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = BobbinTransaction
        fields = (
            "transaction_type",
            "transaction_date",
            "employee",
            "machine",
            "bobbin_type",
            "quantity",
            "good_quantity",
            "damaged_quantity",
            "missing_quantity",
            "unused_quantity",
            "remarks",
        )
        widgets = {
            "transaction_date": date_widget(),
            "quantity": _count_widget(),
            "good_quantity": _count_widget(),
            "damaged_quantity": _count_widget(),
            "missing_quantity": _count_widget(),
            "unused_quantity": _count_widget(),
            "remarks": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = Employee.objects.order_by("employee_id")
        self.fields["employee"].empty_label = "Select employee…"
        self.fields["machine"].queryset = Machine.objects.order_by("machine_number")
        self.fields["machine"].empty_label = "No machine linked (optional)"
        self.fields["machine"].required = False
        self.fields["bobbin_type"].widget.attrs["placeholder"] = "e.g. Cotton 40s – White"
        for name in BREAKDOWN_FIELDS:
            self.fields[name].required = False
            self.fields[name].widget.attrs["data-bobbin-breakdown"] = "1"
        self.fields["quantity"].widget.attrs["data-bobbin-quantity"] = "1"
        self.fields["transaction_type"].widget.attrs["data-bobbin-type"] = "1"
        self.fields["remarks"].widget.attrs["placeholder"] = "Optional note"
        if not self.instance.pk:
            self.fields["transaction_date"].initial = timezone.localdate()
            self.fields["transaction_type"].initial = BobbinTransaction.Type.ISSUE
            self.fields["bobbin_type"].initial = "Standard"
            for name in BREAKDOWN_FIELDS:
                self.fields[name].initial = 0

    def clean(self):
        cleaned = super().clean()
        for name in BREAKDOWN_FIELDS:
            cleaned[name] = cleaned.get(name) or 0

        transaction_type = cleaned.get("transaction_type")
        if transaction_type == BobbinTransaction.Type.ISSUE:
            # Return breakdown fields are not applicable to issues.
            for name in BREAKDOWN_FIELDS:
                cleaned[name] = 0
        elif transaction_type == BobbinTransaction.Type.RETURN:
            quantity = cleaned.get("quantity")
            breakdown_total = sum(cleaned.get(name, 0) for name in BREAKDOWN_FIELDS)
            if quantity is not None and breakdown_total != quantity:
                self.add_error(
                    "quantity",
                    "Good + damaged + missing + unused must equal the total return quantity "
                    f"({breakdown_total} entered).",
                )
        return cleaned
