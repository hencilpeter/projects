from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.urls import reverse, reverse_lazy
from django.views.generic import ListView

from accounts.models import User
from bobbins.forms import BobbinTransactionForm
from bobbins.models import BobbinTransaction
from core.mixins import RoleRequiredMixin
from core.utils import get_date_range, paginate_queryset
from core.views import AuditedCreateView, AuditedDeleteView, AuditedUpdateView
from employees.models import Employee


class BobbinListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = BobbinTransaction
    template_name = "bobbins/bobbin_list.html"
    context_object_name = "transactions"

    def get_queryset(self):
        queryset = BobbinTransaction.objects.select_related(
            "employee", "employee__department", "machine", "recorded_by"
        )
        q = self.request.GET.get("q", "").strip()
        txn_type = self.request.GET.get("type", "").strip()
        employee = self.request.GET.get("employee", "").strip()
        date_from, date_to = get_date_range(self.request, default_days=30)

        if q:
            queryset = queryset.filter(
                Q(employee__employee_id__icontains=q)
                | Q(employee__first_name__icontains=q)
                | Q(employee__last_name__icontains=q)
                | Q(machine__machine_number__icontains=q)
                | Q(bobbin_type__icontains=q)
                | Q(remarks__icontains=q)
            )
        if txn_type:
            queryset = queryset.filter(transaction_type=txn_type)
        if employee and employee.isdigit():
            queryset = queryset.filter(employee_id=employee)
        if date_from:
            queryset = queryset.filter(transaction_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(transaction_date__lte=date_to)

        self._date_from = date_from
        self._date_to = date_to
        return queryset.order_by("-transaction_date", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = context["transactions"]

        totals = queryset.aggregate(
            records=Count("id"),
            issued=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.ISSUE)),
            returned=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.RETURN)),
            good=Sum("good_quantity"),
            damaged=Sum("damaged_quantity"),
            missing=Sum("missing_quantity"),
            unused=Sum("unused_quantity"),
        )
        for key in totals:
            totals[key] = totals[key] or 0

        employee_filter = self.request.GET.get("employee", "").strip()
        outstanding_qs = BobbinTransaction.objects.all()
        if employee_filter and employee_filter.isdigit():
            outstanding_qs = outstanding_qs.filter(employee_id=employee_filter)
        outstanding = (
            (outstanding_qs.filter(transaction_type=BobbinTransaction.Type.ISSUE).aggregate(
                total=Sum("quantity")
            )["total"] or 0)
            - (outstanding_qs.filter(transaction_type=BobbinTransaction.Type.RETURN).aggregate(
                total=Sum("quantity")
            )["total"] or 0)
        )

        context.update(
            {
                "page_obj": paginate_queryset(queryset, self.request),
                "totals": totals,
                "outstanding": outstanding,
                "employees": Employee.objects.order_by("employee_id"),
                "type_choices": BobbinTransaction.Type.choices,
                "filters": {
                    "q": self.request.GET.get("q", ""),
                    "type": self.request.GET.get("type", ""),
                    "employee": employee_filter,
                    "date_from": self._date_from,
                    "date_to": self._date_to,
                },
            }
        )
        return context


class BobbinBalanceListView(RoleRequiredMixin, ListView):
    """Employee-wise bobbin allocation derived from ledger transactions."""

    allowed_roles = (User.Role.SUPERVISOR,)
    template_name = "bobbins/bobbin_balances.html"
    context_object_name = "balances"

    def get_queryset(self):
        queryset = BobbinTransaction.objects.all()
        q = self.request.GET.get("q", "").strip()
        if q:
            queryset = queryset.filter(
                Q(employee__employee_id__icontains=q)
                | Q(employee__first_name__icontains=q)
                | Q(employee__last_name__icontains=q)
                | Q(employee__department__name__icontains=q)
            )

        rows = list(
            queryset.values(
                "employee_id",
                "employee__employee_id",
                "employee__first_name",
                "employee__last_name",
                "employee__department__name",
            )
            .annotate(
                issued=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.ISSUE)),
                returned=Sum("quantity", filter=Q(transaction_type=BobbinTransaction.Type.RETURN)),
                good=Sum("good_quantity"),
                damaged=Sum("damaged_quantity"),
                missing=Sum("missing_quantity"),
                unused=Sum("unused_quantity"),
                transactions=Count("id"),
            )
            .order_by("employee__employee_id")
        )
        for row in rows:
            for key in ("issued", "returned", "good", "damaged", "missing", "unused"):
                row[key] = row[key] or 0
            row["outstanding"] = row["issued"] - row["returned"]
            row["label"] = (
                f"{row['employee__employee_id']} – "
                f"{row['employee__first_name']} {row['employee__last_name']}".strip()
            )

        if self.request.GET.get("show") == "outstanding":
            rows = [row for row in rows if row["outstanding"] > 0]
        return rows

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        rows = context["balances"]
        totals = {
            key: sum(row[key] for row in rows)
            for key in ("issued", "returned", "outstanding", "good", "damaged", "missing", "unused")
        }
        outstanding_employees = sum(1 for row in rows if row["outstanding"] > 0)
        context.update(
            {
                "page_obj": paginate_queryset(rows, self.request),
                "totals": totals,
                "outstanding_employees": outstanding_employees,
                "filters": {
                    "q": self.request.GET.get("q", ""),
                    "show": self.request.GET.get("show", ""),
                },
            }
        )
        return context


class BobbinCreateView(AuditedCreateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = BobbinTransaction
    form_class = BobbinTransactionForm
    template_name = "bobbins/bobbin_form.html"
    success_url = reverse_lazy("bobbins:bobbin_list")
    audit_label = "bobbin transaction"
    extra_context = {
        "form_title": "Record bobbin movement",
        "form_subtitle": "Issue bobbins to an employee or record a return with its condition breakdown.",
    }

    def form_valid(self, form):
        form.instance.recorded_by = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, "Bobbin transaction recorded successfully.")
        return response


class BobbinUpdateView(AuditedUpdateView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = BobbinTransaction
    form_class = BobbinTransactionForm
    template_name = "bobbins/bobbin_form.html"
    success_url = reverse_lazy("bobbins:bobbin_list")
    audit_label = "bobbin transaction"
    success_message = "Bobbin transaction updated successfully."
    extra_context = {
        "form_title": "Edit bobbin movement",
        "form_subtitle": "Adjust the transaction and re-validate the employee's outstanding balance.",
    }


class BobbinDeleteView(AuditedDeleteView):
    allowed_roles = (User.Role.SUPERVISOR,)
    model = BobbinTransaction
    success_url = reverse_lazy("bobbins:bobbin_list")
    cancel_url_name = "bobbins:bobbin_list"
    audit_label = "bobbin transaction"
    success_message = "Bobbin transaction deleted successfully."

    def validate_delete(self, obj):
        error = obj.removal_error
        return (not error, error)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["delete_title"] = "Delete bobbin transaction"
        context["delete_message"] = (
            f"Delete this {self.object.get_transaction_type_display().lower()} of "
            f"{self.object.quantity} bobbins for {self.object.employee} on "
            f"{self.object.transaction_date:%d %b %Y}?"
        )
        return context

    def get_success_url(self):
        return reverse("bobbins:bobbin_list")
