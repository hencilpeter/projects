"""Template context shared by every page (navigation, role flags, clock)."""
from django.utils import timezone

from accounts.models import User


def ui_context(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"nav": {}, "today": timezone.localdate()}

    role = user.role
    admin = user.is_admin_role
    supervisor = admin or role == User.Role.SUPERVISOR
    operator = role == User.Role.OPERATOR and not admin
    staff = role == User.Role.STAFF and not admin

    nav = {
        "dashboard": True,
        "employees": supervisor or staff,
        "attendance": True,
        "bulk_attendance": supervisor or staff,
        "machines": supervisor or operator,
        "assignments": supervisor,
        "bobbins": supervisor,
        "mending": supervisor,
        "reports": True,
        "users": admin,
        "audit": admin,
        "backups": admin,
    }
    if operator and not getattr(user, "employee_id", None):
        # An operator without a linked employee cannot see machine records.
        nav["machines"] = False

    return {
        "nav": nav,
        "today": timezone.localdate(),
        "current_year": timezone.localdate().year,
    }
