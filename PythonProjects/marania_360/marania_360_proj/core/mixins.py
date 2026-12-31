from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied


class RoleRequiredMixin(LoginRequiredMixin):
    """Require authentication and, optionally, one of the given role names.

    Administrators always pass (``User.has_any_role`` treats admin/superuser as
    a super-role). Leave ``allowed_roles`` empty to allow any signed-in user.
    """

    allowed_roles = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if self.allowed_roles and not request.user.has_any_role(*self.allowed_roles):
            raise PermissionDenied(
                "Your role does not have permission to access this page."
            )
        return super().dispatch(request, *args, **kwargs)
