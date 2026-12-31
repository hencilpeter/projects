from django.urls import path

from reports import views

app_name = "reports"

urlpatterns = [
    path("", views.ReportView.as_view(), name="report_home"),
    path("export/<str:file_format>/", views.ReportExportView.as_view(), name="report_export"),
]
