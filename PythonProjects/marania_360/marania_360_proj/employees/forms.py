from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.forms import StyledFormMixin, date_widget
from employees.models import Department, Employee


class DepartmentForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Department
        fields = ("name", "code", "description")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        duplicate = Department.objects.filter(name__iexact=name)
        if self.instance.pk:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise ValidationError("A department with this name already exists.")
        return name

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        duplicate = Department.objects.filter(code__iexact=code)
        if self.instance.pk:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise ValidationError("A department with this code already exists.")
        return code


class EmployeeForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Employee
        fields = (
            "employee_id",
            "first_name",
            "last_name",
            "email",
            "phone",
            "alternate_phone",
            "date_of_birth",
            "gender",
            "address",
            "designation",
            "department",
            "joining_date",
            "employment_type",
            "status",
            "emergency_contact_name",
            "emergency_contact_phone",
            "notes",
        )
        widgets = {
            "date_of_birth": date_widget(),
            "joining_date": date_widget(),
            "address": forms.Textarea(attrs={"rows": 2}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.order_by("name")
        self.fields["department"].empty_label = "Select department…"
        self.fields["phone"].widget.attrs["placeholder"] = "+91 98765 43210"
        self.fields["email"].widget.attrs["placeholder"] = "name@company.com"
        if not self.instance.pk:
            self.fields["joining_date"].initial = timezone.localdate()
            self.fields["status"].initial = Employee.Status.ACTIVE
            self.fields["employment_type"].initial = Employee.EmploymentType.FULL_TIME

    def clean_employee_id(self):
        value = (self.cleaned_data.get("employee_id") or "").strip().upper()
        if not value:
            return ""
        duplicate = Employee.objects.filter(employee_id__iexact=value)
        if self.instance.pk:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise ValidationError("An employee with this ID already exists.")
        return value
