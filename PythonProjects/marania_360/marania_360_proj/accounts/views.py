from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, TemplateView, UpdateView

from accounts.forms import (
    LoginForm,
    ProfileForm,
    StyledPasswordChangeForm,
    UserCreateForm,
    UserUpdateForm,
)
from accounts.models import User
from core.audit import log_activity
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from core.utils import paginate_queryset


class MaraniaLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = "Sign in"
        return context


class MaraniaLogoutView(LogoutView):
    next_page = reverse_lazy("accounts:login")


class UserListView(RoleRequiredMixin, ListView):
    allowed_roles = (User.Role.ADMIN,)
    model = User
    template_name = "accounts/user_list.html"
    context_object_name = "users"

    def get_queryset(self):
        queryset = User.objects.all().order_by("username")
        q = self.request.GET.get("q", "").strip()
        role = self.request.GET.get("role", "").strip()
        status = self.request.GET.get("status", "").strip()
        if q:
            queryset = queryset.filter(
                Q(username__icontains=q)
                | Q(first_name__icontains=q)
                | Q(last_name__icontains=q)
                | Q(email__icontains=q)
                | Q(phone__icontains=q)
            )
        if role:
            queryset = queryset.filter(role=role)
        if status == "active":
            queryset = queryset.filter(is_active=True)
        elif status == "inactive":
            queryset = queryset.filter(is_active=False)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = context["users"]
        context.update(
            {
                "page_obj": paginate_queryset(queryset, self.request),
                "total_users": queryset.count(),
                "active_users": queryset.filter(is_active=True).count(),
                "role_choices": User.Role.choices,
                "filters": {
                    "q": self.request.GET.get("q", ""),
                    "role": self.request.GET.get("role", ""),
                    "status": self.request.GET.get("status", ""),
                },
            }
        )
        return context


class UserCreateView(RoleRequiredMixin, CreateView):
    allowed_roles = (User.Role.ADMIN,)
    model = User
    form_class = UserCreateForm
    template_name = "accounts/user_form.html"
    success_url = reverse_lazy("accounts:user_list")
    extra_context = {"form_title": "Add user", "form_subtitle": "Create an account and assign its access role."}

    def form_valid(self, form):
        response = super().form_valid(form)
        log_activity(
            self.request,
            AuditLog.Action.CREATE,
            obj=self.object,
            description=f"Created user account: {self.object.get_username()} ({self.object.get_role_display()})",
        )
        messages.success(
            self.request,
            f"User '{self.object.get_username()}' was created successfully.",
        )
        return response


class UserUpdateView(RoleRequiredMixin, UpdateView):
    allowed_roles = (User.Role.ADMIN,)
    model = User
    form_class = UserUpdateForm
    template_name = "accounts/user_form.html"
    success_url = reverse_lazy("accounts:user_list")
    extra_context = {"form_title": "Edit user", "form_subtitle": "Update account details, role or password."}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["editing_user"] = self.object
        return context

    def post(self, request, *args, **kwargs):
        from django.forms.models import model_to_dict

        self._old_snapshot = model_to_dict(self.get_object())
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        from core.audit import compute_changes

        changes = compute_changes(getattr(self, "_old_snapshot", {}), form.cleaned_data)
        response = super().form_valid(form)
        log_activity(
            self.request,
            AuditLog.Action.UPDATE,
            obj=self.object,
            description=f"Updated user account: {self.object.get_username()}",
            changes=changes,
        )
        messages.success(
            self.request,
            f"User '{self.object.get_username()}' was updated successfully.",
        )
        return response


class UserDetailView(RoleRequiredMixin, DetailView):
    allowed_roles = (User.Role.ADMIN,)
    model = User
    template_name = "accounts/user_detail.html"
    context_object_name = "account"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["activity"] = AuditLog.objects.filter(user=self.object).select_related("user")[:15]
        return context


class UserToggleActiveView(RoleRequiredMixin, View):
    allowed_roles = (User.Role.ADMIN,)

    def post(self, request, pk, *args, **kwargs):
        account = get_object_or_404(User, pk=pk)
        if account.pk == request.user.pk:
            messages.error(request, "You cannot deactivate your own account.")
            return redirect("accounts:user_list")
        if account.is_superuser:
            messages.error(request, "Superuser accounts cannot be deactivated here.")
            return redirect("accounts:user_list")

        account.is_active = not account.is_active
        account.save(update_fields=["is_active"])
        state = "activated" if account.is_active else "deactivated"
        log_activity(
            request,
            AuditLog.Action.UPDATE,
            obj=account,
            description=f"{state.title()} user account: {account.get_username()}",
            changes={"is_active": {"from": not account.is_active, "to": account.is_active}},
        )
        messages.success(request, f"User '{account.get_username()}' was {state}.")
        return redirect("accounts:user_list")


class ProfileUpdateView(LoginRequiredMixin, UpdateView):
    form_class = ProfileForm
    template_name = "accounts/profile_form.html"
    success_url = reverse_lazy("accounts:profile")
    extra_context = {"form_title": "My profile", "form_subtitle": "Keep your contact details up to date."}

    def get_object(self, queryset=None):
        return self.request.user

    def post(self, request, *args, **kwargs):
        from django.forms.models import model_to_dict

        self._old_snapshot = model_to_dict(self.request.user)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        from core.audit import compute_changes

        changes = compute_changes(getattr(self, "_old_snapshot", {}), form.cleaned_data)
        response = super().form_valid(form)
        log_activity(
            self.request,
            AuditLog.Action.UPDATE,
            obj=self.object,
            description=f"Updated own profile: {self.object.get_username()}",
            changes=changes,
        )
        messages.success(self.request, "Your profile has been updated.")
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["activity"] = AuditLog.objects.filter(user=self.request.user)[:8]
        return context


class MaraniaPasswordChangeView(LoginRequiredMixin, PasswordChangeView):
    form_class = StyledPasswordChangeForm
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        log_activity(
            self.request,
            AuditLog.Action.UPDATE,
            obj=self.request.user,
            description=f"Changed password for {self.request.user.get_username()}",
        )
        messages.success(self.request, "Your password has been changed successfully.")
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form_title"] = "Change password"
        context["form_subtitle"] = "Choose a strong password that you do not use elsewhere."
        return context
