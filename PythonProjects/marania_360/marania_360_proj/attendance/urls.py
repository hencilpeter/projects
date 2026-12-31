from django.urls import path

from attendance import bulk_views, views

app_name = "attendance"

urlpatterns = [
    path("", views.AttendanceListView.as_view(), name="attendance_list"),
    path("bulk/", bulk_views.BulkAttendanceView.as_view(), name="attendance_bulk"),
    path("bulk/preview/", bulk_views.BulkPreviewView.as_view(), name="attendance_bulk_preview"),
    path("bulk/import/", bulk_views.BulkImportView.as_view(), name="attendance_bulk_import"),
    path("bulk/clear/", bulk_views.BulkClearView.as_view(), name="attendance_bulk_clear"),
    path("add/", views.AttendanceCreateView.as_view(), name="attendance_create"),
    path("lookup/", views.AttendanceLookupView.as_view(), name="attendance_lookup"),
    path("<int:pk>/edit/", views.AttendanceUpdateView.as_view(), name="attendance_update"),
    path("<int:pk>/delete/", views.AttendanceDeleteView.as_view(), name="attendance_delete"),
]
