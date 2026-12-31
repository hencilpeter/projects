from django.urls import path

from machines import views

app_name = "machines"

urlpatterns = [
    # Machines
    path("", views.MachineListView.as_view(), name="machine_list"),
    path("add/", views.MachineCreateView.as_view(), name="machine_create"),
    path("<int:pk>/", views.MachineDetailView.as_view(), name="machine_detail"),
    path("<int:pk>/edit/", views.MachineUpdateView.as_view(), name="machine_update"),
    path("<int:pk>/delete/", views.MachineDeleteView.as_view(), name="machine_delete"),
    # Assignments
    path("assignments/", views.AssignmentListView.as_view(), name="assignment_list"),
    path("assignments/add/", views.AssignmentCreateView.as_view(), name="assignment_create"),
    path(
        "assignments/<int:pk>/edit/",
        views.AssignmentUpdateView.as_view(),
        name="assignment_update",
    ),
    path(
        "assignments/<int:pk>/delete/",
        views.AssignmentDeleteView.as_view(),
        name="assignment_delete",
    ),
    # Operations
    path("operations/", views.OperationListView.as_view(), name="operation_list"),
    path("operations/add/", views.OperationCreateView.as_view(), name="operation_create"),
    path(
        "operations/<int:pk>/edit/",
        views.OperationUpdateView.as_view(),
        name="operation_update",
    ),
    path(
        "operations/<int:pk>/delete/",
        views.OperationDeleteView.as_view(),
        name="operation_delete",
    ),
]
