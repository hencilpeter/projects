from django.urls import path

from . import views

urlpatterns = [
    path('', views.ewaybill_list, name='ewaybill_list'),
    path('settings/', views.ewaybill_settings, name='ewaybill_settings'),
    path('generate/<str:invoice_number>/', views.ewaybill_generate, name='ewaybill_generate'),
    path('<str:ewaybill_no>/', views.ewaybill_detail, name='ewaybill_detail'),
    path('<str:ewaybill_no>/pdf/', views.ewaybill_pdf, name='ewaybill_pdf'),
    path('<str:ewaybill_no>/update-vehicle/', views.ewaybill_update_vehicle, name='ewaybill_update_vehicle'),
    path('<str:ewaybill_no>/cancel/', views.ewaybill_cancel, name='ewaybill_cancel'),
    path('<str:ewaybill_no>/close/', views.ewaybill_close, name='ewaybill_close'),
    path('<str:ewaybill_no>/refresh/', views.ewaybill_refresh, name='ewaybill_refresh'),
]
