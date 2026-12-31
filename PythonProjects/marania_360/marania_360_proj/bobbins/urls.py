from django.urls import path

from bobbins import views

app_name = "bobbins"

urlpatterns = [
    path("", views.BobbinListView.as_view(), name="bobbin_list"),
    path("add/", views.BobbinCreateView.as_view(), name="bobbin_create"),
    path("balances/", views.BobbinBalanceListView.as_view(), name="bobbin_balances"),
    path("<int:pk>/edit/", views.BobbinUpdateView.as_view(), name="bobbin_update"),
    path("<int:pk>/delete/", views.BobbinDeleteView.as_view(), name="bobbin_delete"),
]
