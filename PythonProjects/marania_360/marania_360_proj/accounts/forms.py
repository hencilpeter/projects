from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    UserCreationForm,
)
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Q

from accounts.models import User
from core.forms import StyledFormMixin


def _employee_queryset(current_instance=None):
    """Active employees not already linked to another user account."""
    from employees.models import Employee

    queryset = Employee.objects.filter(status=Employee.Status.ACTIVE)
    linked_ids = (
        User.objects.exclude(employee__isnull=True)
        .exclude(pk=getattr(current_instance, "pk", None))
        .values_list("employee_id", flat=True)
    )
    queryset = queryset.exclude(pk__in=linked_ids)
    current_employee_id = getattr(current_instance, "employee_id", None)
    if current_employee_id:
        queryset = Employee.objects.filter(
            Q(pk=current_employee_id) | Q(pk__in=queryset.values_list("pk", flat=True))
        )
    return queryset.order_by("first_name", "last_name")


class LoginForm(StyledFormMixin, AuthenticationForm):
    username = forms.CharField(
        label="Username",
        widget=forms.TextInput(attrs={"autofocus": True, "placeholder": "Enter your username"}),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"placeholder": "Enter your password"}),
    )

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Invalid username or password. Please try again.",
    }


class UserCreateForm(StyledFormMixin, UserCreationForm):
    class Meta:
        model = User
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "phone",
            "role",
            "employee",
            "is_active",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = _employee_queryset()
        self.fields["employee"].empty_label = "No linked employee (optional)"
        self.fields["employee"].required = False
        self.fields["email"].required = True
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        self.fields["is_active"].initial = True
        self.fields["is_active"].help_text = "Inactive users cannot sign in."
        self.fields["role"].help_text = User._meta.get_field("role").help_text
        self.fields["employee"].help_text = User._meta.get_field("employee").help_text

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip()
        if email and User.objects.filter(email__iexact=email).exists():
            raise ValidationError("A user with this email address already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("role") == User.Role.OPERATOR and not cleaned.get("employee"):
            self.add_error(
                "employee",
                "Link an employee record to every Machine Operator account.",
            )
        return cleaned


class UserUpdateForm(StyledFormMixin, forms.ModelForm):
    password1 = forms.CharField(
        label="New password",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Leave blank to keep the current password.",
    )
    password2 = forms.CharField(
        label="Confirm new password",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "phone",
            "role",
            "employee",
            "is_active",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = _employee_queryset(self.instance)
        self.fields["employee"].empty_label = "No linked employee (optional)"
        self.fields["employee"].required = False
        self.fields["email"].required = True
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        self.fields["is_active"].help_text = "Inactive users cannot sign in."

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip()
        if (
            email
            and User.objects.filter(email__iexact=email)
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            raise ValidationError("A user with this email address already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("role") == User.Role.OPERATOR and not cleaned.get("employee"):
            self.add_error(
                "employee",
                "Link an employee record to every Machine Operator account.",
            )
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 or password2:
            if password1 != password2:
                self.add_error("password2", "The two password fields do not match.")
            elif password1:
                try:
                    validate_password(password1, self.instance)
                except ValidationError as exc:
                    self.add_error("password1", exc)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get("password1")
        if password:
            user.set_password(password)
        if commit:
            user.save()
            self.save_m2m()
        return user


class ProfileForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = True
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip()
        if (
            email
            and User.objects.filter(email__iexact=email)
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            raise ValidationError("A user with this email address already exists.")
        return email


class StyledPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    pass
