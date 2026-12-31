from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone


PHONE_VALIDATOR = RegexValidator(
    regex=r"^[0-9+\-\s()]{6,20}$",
    message="Enter a valid phone number (digits, spaces, +, -, parentheses).",
)


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=15, unique=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        if self.name:
            self.name = self.name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Employee(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        ON_LEAVE = "ON_LEAVE", "On Leave"
        SUSPENDED = "SUSPENDED", "Suspended"
        RESIGNED = "RESIGNED", "Resigned"
        TERMINATED = "TERMINATED", "Terminated"

    class EmploymentType(models.TextChoices):
        FULL_TIME = "FULL_TIME", "Full Time"
        PART_TIME = "PART_TIME", "Part Time"
        CONTRACT = "CONTRACT", "Contract"
        TEMPORARY = "TEMPORARY", "Temporary"
        INTERN = "INTERN", "Intern"

    class Gender(models.TextChoices):
        MALE = "MALE", "Male"
        FEMALE = "FEMALE", "Female"
        OTHER = "OTHER", "Other"
        NOT_SPECIFIED = "NOT_SPECIFIED", "Prefer not to say"

    employee_id = models.CharField(
        max_length=20,
        unique=True,
        blank=True,
        help_text="Leave blank to generate the next ID automatically (EMP-0001, EMP-0002, ...).",
    )
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, validators=[PHONE_VALIDATOR])
    alternate_phone = models.CharField(max_length=20, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(
        max_length=20, choices=Gender.choices, blank=True, default=""
    )
    address = models.TextField(blank=True)
    designation = models.CharField(max_length=100)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="employees"
    )
    joining_date = models.DateField(default=timezone.localdate)
    employment_type = models.CharField(
        max_length=20, choices=EmploymentType.choices, default=EmploymentType.FULL_TIME
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    emergency_contact_name = models.CharField(max_length=120, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee_id"]
        indexes = [
            models.Index(fields=["first_name", "last_name"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        return f"{self.employee_id} – {self.full_name}"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def is_active_employee(self):
        return self.status == self.Status.ACTIVE

    @property
    def status_css(self):
        return {
            self.Status.ACTIVE: "success",
            self.Status.ON_LEAVE: "warning",
            self.Status.SUSPENDED: "danger",
            self.Status.RESIGNED: "neutral",
            self.Status.TERMINATED: "neutral",
        }.get(self.status, "neutral")

    def clean(self):
        errors = {}
        today = timezone.localdate()
        if self.joining_date and self.joining_date > today:
            errors["joining_date"] = "Joining date cannot be in the future."
        if self.date_of_birth and self.date_of_birth > today:
            errors["date_of_birth"] = "Date of birth cannot be in the future."
        if self.date_of_birth and self.joining_date and self.date_of_birth >= self.joining_date:
            errors["joining_date"] = "Joining date must be after the date of birth."
        if errors:
            raise ValidationError(errors)

    @staticmethod
    def next_employee_id():
        last_number = 0
        for value in Employee.objects.filter(employee_id__startswith="EMP-").values_list(
            "employee_id", flat=True
        ):
            suffix = value[4:]
            if suffix.isdigit():
                last_number = max(last_number, int(suffix))
        return f"EMP-{last_number + 1:04d}"

    def save(self, *args, **kwargs):
        if not self.employee_id:
            self.employee_id = self.next_employee_id()
        else:
            self.employee_id = self.employee_id.strip().upper()
        super().save(*args, **kwargs)
