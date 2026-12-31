from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Application user with a role-based access level and optional employee link."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        SUPERVISOR = "SUPERVISOR", "Supervisor"
        OPERATOR = "OPERATOR", "Machine Operator"
        STAFF = "STAFF", "Staff"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.STAFF,
        help_text="Controls which modules and actions this user can access.",
    )
    phone = models.CharField(max_length=25, blank=True)
    employee = models.OneToOneField(
        "employees.Employee",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="user_account",
        help_text="Required for machine operators so their assigned machines can be resolved.",
    )

    class Meta:
        ordering = ["first_name", "last_name", "username"]

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
            self.is_staff = True
        super().save(*args, **kwargs)

    def has_any_role(self, *roles):
        """True when the user is an administrator/superuser or has one of the roles."""
        if self.is_superuser or self.role == self.Role.ADMIN:
            return True
        return self.role in roles

    @property
    def is_admin_role(self):
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def display_name(self):
        full_name = self.get_full_name().strip()
        return full_name or self.username

    @property
    def initials(self):
        first = (self.first_name or "").strip()[:1]
        last = (self.last_name or "").strip()[:1]
        initials = (first + last).upper()
        return initials or self.username[:2].upper()

    @property
    def role_css(self):
        return {
            self.Role.ADMIN: "purple",
            self.Role.SUPERVISOR: "info",
            self.Role.OPERATOR: "warning",
            self.Role.STAFF: "neutral",
        }.get(self.role, "neutral")

    def __str__(self):
        return self.display_name
