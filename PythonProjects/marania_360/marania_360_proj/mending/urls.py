from django.urls import path

from mending import views

app_name = "mending"

urlpatterns = [
    path("", views.MendingListView.as_view(), name="mending_list"),
    path("add/", views.MendingCreateView.as_view(), name="mending_create"),
    path("<int:pk>/", views.MendingDetailView.as_view(), name="mending_detail"),
    path("<int:pk>/edit/", views.MendingUpdateView.as_view(), name="mending_update"),
    path("<int:pk>/delete/", views.MendingDeleteView.as_view(), name="mending_delete"),
    path("<int:pk>/start/", views.MendingStartView.as_view(), name="mending_start"),
    path("<int:pk>/complete/", views.MendingCompleteView.as_view(), name="mending_complete"),
]
