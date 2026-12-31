from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from employees.models import Employee
from machines.models import Machine


class BobbinTransaction(models.Model):
    """Ledger of bobbin issues and returns.

    ISSUE rows increase an employee's outstanding allocation. RETURN rows
    decrease it and break the accounted quantity into good, damaged, missing
    and unused bobbins. Outstanding allocation is always derived from the
    ledger, never stored separately.
    """

    class Type(models.TextChoices):
        ISSUE = "ISSUE", "Issue"
        RETURN = "RETURN", "Return"

    transaction_type = models.CharField(max_length=10, choices=Type.choices, db_index=True)
    transaction_date = models.DateField(default=timezone.localdate, db_index=True)
    employee = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="bobbin_transactions"
    )
    machine = models.ForeignKey(
        Machine,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="bobbin_transactions",
    )
    bobbin_type = models.CharField(
        max_length=100,
        default="Standard",
        help_text="Bobbin specification, yarn count or colour, e.g. 'Cotton 40s – White'.",
    )
    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        help_text="For an issue: bobbins issued. For a return: total accounted for below.",
    )
    good_quantity = models.PositiveIntegerField(default=0, blank=True)
    damaged_quantity = models.PositiveIntegerField(default=0, blank=True)
    missing_quantity = models.PositiveIntegerField(default=0, blank=True)
    unused_quantity = models.PositiveIntegerField(default=0, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bobbin_transactions",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-transaction_date", "-id"]
        indexes = [
            models.Index(fields=["employee", "transaction_type"]),
            models.Index(fields=["transaction_date", "transaction_type"]),
        ]

    def __str__(self):
        return (
            f"{self.get_transaction_type_display()} {self.quantity} × {self.bobbin_type} · "
            f"{self.employee.employee_id} · {self.transaction_date:%d %b %Y}"
        )

    # -- derived values -----------------------------------------------------
    @property
    def is_issue(self):
        return self.transaction_type == self.Type.ISSUE

    @property
    def is_return(self):
        return self.transaction_type == self.Type.RETURN

    @property
    def type_css(self):
        return "info" if self.is_issue else "success"

    @property
    def return_breakdown_total(self):
        return (
            (self.good_quantity or 0)
            + (self.damaged_quantity or 0)
            + (self.missing_quantity or 0)
            + (self.unused_quantity or 0)
        )

    @property
    def status_label(self):
        if self.is_issue:
            return "Issued"
        parts = []
        if self.good_quantity:
            parts.append("Good")
        if self.damaged_quantity:
            parts.append("Damaged")
        if self.missing_quantity:
            parts.append("Missing")
        if self.unused_quantity:
            parts.append("Unused")
        return " / ".join(parts) if parts else "Returned"

    # -- ledger helpers -----------------------------------------------------
    @classmethod
    def outstanding_for(cls, employee_id, exclude_pk=None):
        """Net bobbins currently held by an employee (issues minus returns)."""
        if not employee_id:
            return 0
        queryset = cls.objects.filter(employee_id=employee_id)
        if exclude_pk:
            queryset = queryset.exclude(pk=exclude_pk)
        issued = (
            queryset.filter(transaction_type=cls.Type.ISSUE).aggregate(
                total=Sum("quantity")
            )["total"]
            or 0
        )
        returned = (
            queryset.filter(transaction_type=cls.Type.RETURN).aggregate(
                total=Sum("quantity")
            )["total"]
            or 0
        )
        return issued - returned

    def clean(self):
        errors = {}
        quantity = self.quantity or 0
        breakdown_fields = (
            "good_quantity",
            "damaged_quantity",
            "missing_quantity",
            "unused_quantity",
        )

        if quantity <= 0:
            errors["quantity"] = "Quantity must be at least 1."
        elif self.transaction_type == self.Type.RETURN:
            breakdown_total = sum(getattr(self, field) or 0 for field in breakdown_fields)
            if breakdown_total != quantity:
                errors["quantity"] = (
                    "For a return, good + damaged + missing + unused quantities "
                    f"({breakdown_total}) must equal the total quantity ({quantity})."
                )
        elif self.transaction_type == self.Type.ISSUE:
            if any((getattr(self, field) or 0) > 0 for field in breakdown_fields):
                errors["transaction_type"] = (
                    "Return breakdown quantities can only be entered on a Return transaction."
                )

        if not errors and self.employee_id and self.transaction_type:
            new_net = quantity if self.transaction_type == self.Type.ISSUE else -quantity
            other_outstanding = self.outstanding_for(self.employee_id, exclude_pk=self.pk)
            if other_outstanding + new_net < 0:
                available = max(other_outstanding, 0)
                errors["quantity"] = (
                    f"This would make {self.employee}'s outstanding bobbin balance negative. "
                    f"Available to return: {available}."
                )

            # Changing the employee on an existing row must not invalidate the
            # previous employee's ledger.
            if self.pk:
                old = (
                    BobbinTransaction.objects.filter(pk=self.pk)
                    .values("employee_id")
                    .first()
                )
                if old and old["employee_id"] != self.employee_id:
                    old_other = self.outstanding_for(old["employee_id"], exclude_pk=self.pk)
                    if old_other < 0:
                        errors["employee"] = (
                            "Changing the employee would leave returns recorded against "
                            "the previous employee without matching issues."
                        )

        if errors:
            raise ValidationError(errors)

    @property
    def removal_error(self):
        """Return an error string if deleting this row would break the ledger."""
        if self.transaction_type == self.Type.ISSUE:
            other = self.outstanding_for(self.employee_id, exclude_pk=self.pk)
            if other < 0:
                return (
                    f"Cannot delete this issue: {self.employee} has returns that depend on it. "
                    "Delete or adjust the related return entries first."
                )
        return ""
