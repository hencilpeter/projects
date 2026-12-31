from django.urls import path

from core import views

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("health/", views.health, name="health"),
    path("health", views.health),
    path("activity/", views.AuditLogListView.as_view(), name="audit_log"),
    path("backups/", views.BackupListView.as_view(), name="backup_list"),
    path("backups/create/", views.BackupCreateView.as_view(), name="backup_create"),
    path(
        "backups/<str:name>/download/",
        views.BackupDownloadView.as_view(),
        name="backup_download",
    ),
    path(
        "backups/<str:name>/delete/",
        views.BackupDeleteView.as_view(),
        name="backup_delete",
    ),
]
