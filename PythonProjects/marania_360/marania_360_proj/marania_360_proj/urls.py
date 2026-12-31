"""Root URL configuration for MARANIA 360."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from core import views as core_views

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("employees/", include("employees.urls")),
    path("attendance/", include("attendance.urls")),
    path("machines/", include("machines.urls")),
    path("bobbins/", include("bobbins.urls")),
    path("mending/", include("mending.urls")),
    path("reports/", include("reports.urls")),
]

handler403 = "core.views.permission_denied"
handler404 = "core.views.page_not_found"

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

admin.site.site_header = "MARANIA 360 Administration"
admin.site.site_title = "MARANIA 360 Admin"
admin.site.index_title = "System administration"
