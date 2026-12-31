"""Role-aware helpers for machine assignments and operations."""
from django.db.models import Q
from django.utils import timezone

from accounts.models import User
from machines.models import MachineAssignment


def current_assignments_queryset(today=None):
    """Assignments that are in force today (assigned date reached, not ended)."""
    today = today or timezone.localdate()
    return (
        MachineAssignment.objects.filter(assigned_date__lte=today)
        .filter(Q(end_date__isnull=True) | Q(end_date__gte=today))
        .select_related("machine", "operator")
    )


def assigned_machine_ids(user, today=None):
    """Machine IDs currently assigned to a machine operator (empty for others)."""
    if user is None or not getattr(user, "is_authenticated", False):
        return []
    if not user.has_any_role(User.Role.OPERATOR):
        return []
    if not getattr(user, "employee_id", None):
        return []
    return list(
        current_assignments_queryset(today)
        .filter(operator_id=user.employee_id)
        .values_list("machine_id", flat=True)
        .distinct()
    )


def is_operator_only(user):
    return not user.is_admin_role and user.role == User.Role.OPERATOR


def user_can_access_machine(user, machine):
    if user.has_any_role(User.Role.SUPERVISOR):
        return True
    if is_operator_only(user):
        return machine.pk in assigned_machine_ids(user)
    return False
