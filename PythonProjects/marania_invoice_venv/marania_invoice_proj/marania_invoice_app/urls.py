
from django.urls import path, include
from django.contrib.auth import views as django_auth_views
from . import views
from . import auth_views

urlpatterns = [
# parties     
path('parties',views.parties, name='parties'),
path('parties/add/', views.create_party, name='create_party'),
path('parties/load/<str:code>/', views.load_party, name='load_party'),

# invoice 
path('invoice_entry', views.invoice_entry, name='invoice_entry'),
path('invoice_entry/save', views.invoice_save, name='invoice_save'),
path('invoice_entry/view/<str:invoice_number>', views.invoice_view, name='invoice_view'),
path('invoice_entry/pdf/<str:invoice_number>/', views.invoice_pdf, name='invoice_pdf'),
path('invoice_entry/show_gst_calculator', views.show_gst_calculator, name='show_gst_calculator'),
path('invoice_entry/get_invoice/<str:invoice_number>/', views.get_invoice, name='get_invoice'),

# company settings 
path('settings/company/', views.company_settings_view, name='company_settings'),

# price  catalog 
 path("price-list/add/", views.add_price_list, name="add_price_list"),
 path("price-list/load/<str:price_code>", views.load_price_list, name="load_price_list"),
 path("price-list/save", views.save_price_list, name="save_price_list"),

# price list generator
 path('price-list-generator/', views.price_list_generator, name='price_list_generator'),
 path('price-list-generator/load/<int:pk>/', views.load_price_list_config, name='load_price_list_config'),
 path('price-list-generator/view/<int:pk>/', views.view_price_list, name='view_price_list'),
 path('price-list-generator/get-twine-price/', views.get_twine_price_for_product, name='get_twine_price_for_product'),
 path('get-twine-cost-per-kg/', views.get_twine_cost_per_kg, name='get_twine_cost_per_kg'),
 path('price-list-generator/get-machine-for-product/', views.get_machine_for_product, name='get_machine_for_product'),
 path('price-list-generator/get-processing-cost-for-product/', views.get_processing_cost_for_product, name='get_processing_cost_for_product'),
 path('price-list-generator/save-prices/', views.price_list_save_prices, name='price_list_save_prices'),
 path('price-list-generator/update-config/', views.price_list_update_config, name='price_list_update_config'),
 path('price-list-generator/calculate-range/', views.price_list_calculate_range, name='price_list_calculate_range'),

# customer price catalog
path('customer-price-catalog/', views.customer_price_catalog, name='customer_price_catalog'),
path('customer-price-catalog/load/<int:id>/', views.load_customer_price_catalog, name='load_customer_price_catalog'),

# products
path("products/", views.product_master, name="product_master"),
path("products/load/<int:id>/", views.load_product, name="load_product"),

# materials 
path("materials/", views.materials_view, name="materials"),
path("materials/load/<int:pk>/", views.load_material, name="load_material"),

# view customer price dictionary
path("customer-price-dictionary/", views.customer_price_dictionary_view,  name="customer_price_dictionary"  ),
path("customer-price-dictionary_invoice/", views.customer_price_dictionary_view_invoice,  name="customer_price_dictionary_invoice"),

# view gst calcualtor from the main UI
path('view_gst_calculator/', views.show_gst_calculator_from_main_UI, name='show_gst_calculator_from_main_UI'),

 path('login/', auth_views.login_view, name='login'),
 #path('logout/', auth_views.LogoutView.as_view(), name='logout'),
 path('logout/', auth_views.logout_view, name='logout'),
 path('dashboard/', views.dashboard, name='dashboard'),
 path('change-password/', auth_views.change_password_view, name='change_password'),

# ===== Password reset (forgot password) =====
path('password-reset/',
     django_auth_views.PasswordResetView.as_view(
         template_name='marania_invoice_app/password_reset_form.html',
         email_template_name='marania_invoice_app/password_reset_email.html',
         subject_template_name='marania_invoice_app/password_reset_subject.txt',
         success_url='/invoice/password-reset/done/',
     ),
     name='password_reset'),
path('password-reset/done/',
     django_auth_views.PasswordResetDoneView.as_view(
         template_name='marania_invoice_app/password_reset_done.html',
     ),
     name='password_reset_done'),
path('password-reset/confirm/<uidb64>/<token>/',
     django_auth_views.PasswordResetConfirmView.as_view(
         template_name='marania_invoice_app/password_reset_confirm.html',
         success_url='/invoice/password-reset/complete/',
     ),
     name='password_reset_confirm'),
path('password-reset/complete/',
     django_auth_views.PasswordResetCompleteView.as_view(
         template_name='marania_invoice_app/password_reset_complete.html',
     ),
     name='password_reset_complete'),

# ===== User Management & Administration =====
path('admin/users', auth_views.admin_users, name='admin_users'),
path('admin/users/new/', auth_views.admin_user_edit, name='admin_user_new'),
path('admin/users/<int:user_id>/edit/', auth_views.admin_user_edit, name='admin_user_edit'),
path('admin/users/<int:user_id>/toggle/', auth_views.admin_user_toggle, name='admin_user_toggle'),
path('admin/users/<int:user_id>/reset-password/', auth_views.admin_user_reset_password, name='admin_user_reset_password'),
path('admin/categories', auth_views.admin_categories, name='admin_categories'),
path('admin/categories/new/', auth_views.admin_category_edit, name='admin_category_new'),
path('admin/categories/<int:category_id>/edit/', auth_views.admin_category_edit, name='admin_category_edit'),
path('admin/categories/<int:category_id>/toggle/', auth_views.admin_category_toggle, name='admin_category_toggle'),
path('admin/modules', auth_views.admin_modules, name='admin_modules'),
path('admin/audit', auth_views.admin_audit, name='admin_audit'),


# backup 
path("export/", views.export_view, name="backup_export"),
path("import/", views.import_view, name="backup_import"),
path('import-all/', views.backup_import_all, name='backup_import_all'),
path('export-all/', views.backup_export_all, name='backup_export_all'),
path('clean-all/', views.backup_clean_all, name='backup_clean_all'),
path('compact-database/', views.compact_database, name='compact_database'),
path('backup-now/', views.backup_now, name='backup_now'),
path('backup-settings/', views.backup_settings, name='backup_settings'),
path('sync/', views.backup_sync, name='backup_sync'),

# log out 
path('logout/', auth_views.logout_view, name='logout'),

# reports 
path("reports",  views.report_page, name="report_page"),
path("reports/csv/",  views.report_csv, name="report_csv"),
path("reports/pdf/",  views.report_pdf, name="report_pdf"),

# orders
path('orders', views.order_entry, name='order_entry'),
path('orders/copy-to-sales/<int:order_key>/', views.copy_order_to_sales, name='copy_order_to_sales'),
path('orders/copy-orders-to-sales/', views.copy_orders_to_sales, name='copy_orders_to_sales'),
path('orders/calculate-profit-loss', views.order_calculate_profit_loss_api, name='order_calculate_profit_loss'),
path('orders/profit-loss-detail/<int:order_key>/', views.order_profit_loss_detail_api, name='order_profit_loss_detail'),
path('orders/profit-loss-detail/', views.order_profit_loss_detail_api, name='order_profit_loss_detail_post'),
path('orders/update-twine-prices/', views.order_update_twine_prices_api, name='order_update_twine_prices'),

# purchases
path('purchases', views.purchase_entry, name='purchase_entry'),

# sales
path('sales', views.sales_entry, name='sales_entry'),
path('sales/submit_invoice_from_spec', views.submit_invoice_from_spec, name='submit_invoice_from_spec'),
path('sales/update-twine-prices/', views.update_sale_twine_prices_api, name='update_twine_prices'),
path('sales/calculate-profit-loss', views.calculate_profit_loss_api, name='calculate_profit_loss'),
path('sales/profit-loss-detail/<int:sales_key>/', views.profit_loss_detail_api, name='profit_loss_detail'),
path('sales/profit-loss-detail/', views.profit_loss_detail_api, name='profit_loss_detail_post'),

# payment receipt
path('payment-receipts', views.payment_receipt_entry, name='payment_receipt_entry'),

# payment allocation
path('payment-allocations', views.payment_allocation_entry, name='payment_allocation_entry'),

# opening balance
path('opening-balances', views.opening_balance_entry, name='opening_balance_entry'),

# expense
path('expenses', views.expense_entry, name='expense_entry'),

# settlement invoices
path('settlement-invoices', views.settlement_invoice_entry, name='settlement_invoice_entry'),

# transportation details (independent master)
path('transportation-details', views.transportation_details_list, name='transportation_details'),
path('transportation-details/save', views.transportation_details_save, name='transportation_details_save'),
path('transportation-details/<int:pk>/', views.transportation_details_view, name='transportation_details_view'),

# profit & loss
path('profit-loss', views.profit_loss_entry, name='profit_loss_entry'),
path('other-expenses-breakdown/', views.get_other_expenses_breakdown, name='get_other_expenses_breakdown'),
path('salary-expenses-breakdown/', views.get_salary_expenses_breakdown, name='get_salary_expenses_breakdown'),
path('material-value-breakdown/', views.get_material_value_breakdown, name='get_material_value_breakdown'),
path('purchase-expense-breakdown/', views.get_purchase_expense_breakdown, name='get_purchase_expense_breakdown'),
path('material-sales-profit-breakdown/', views.get_material_sales_profit_breakdown, name='get_material_sales_profit_breakdown'),

# twine inventory
path('twine-inventory', views.twine_inventory_entry, name='twine_inventory_entry'),
path('get-twine-inventory-data/', views.get_twine_inventory_data, name='get_twine_inventory_data'),
path('sales-twine-consumption/', views.sales_twine_consumption_api, name='sales_twine_consumption'),
path('refresh-twine-inventory/', views.refresh_twine_inventory, name='refresh_twine_inventory'),

# invoice aging report
path('invoice-aging-report', views.invoice_aging_report, name='invoice_aging_report'),

# analytics
path('season-trends', views.season_trends, name='season_trends'),
path('trend-analytics', views.trend_analytics, name='trend_analytics'),

# configuration
path('configuration/material-conversion-ratio', views.material_conversion_ratio_view, name='material_conversion_ratio'),
path('configuration/processing-cost', views.processing_cost_view, name='processing_cost'),
path('configuration/machine-operational-cost', views.machine_operational_cost_view, name='machine_operational_cost'),
path('configuration/additional-cost', views.additional_cost_view, name='additional_cost'),
path('configuration/extra-mesh-config', views.extra_mesh_config_view, name='extra_mesh_config'),
path('configuration/get-extra-mesh', views.get_extra_mesh, name='get_extra_mesh'),
path('configuration/price-list-colour-config', views.price_list_colour_config_view, name='price_list_colour_config'),
path('configuration/get-product-colour', views.get_product_colour, name='get_product_colour'),
path('configuration/target-profit-config', views.target_profit_config_view, name='target_profit_config'),

# Production Tracker
path('production/tracker', views.production_tracker_entry, name='production_tracker'),
path('analytics/profit-analysis', views.profit_analysis_view, name='profit_analysis'),
path('analytics/piece-weight-analyser', views.piece_weight_analyser_view, name='piece_weight_analyser'),
path('analytics/pwa/load/<int:pk>/', views.load_pwa_view, name='load_pwa'),

# Reports
path('reports/outstanding-payment-list', views.outstanding_payment_list_view, name='outstanding_payment_list'),
path('reports/customer-statement', views.customer_statement_view, name='customer_statement'),

# E-Way Bill module (gstinapi.in)
path('eway-bills/', include('marania_invoice_app.ewaybill.urls')),

# excel 
path('sheets/salesview', views.sheet_sales_view, name="sheet_sales_view"),
path('sheets/salessave', views.sheet_sales_save, name="sheet_sales_save"),


]




# path('login',views.login, name='login'),
# path('logout',views.logout, name='logout'),
# path('dashboard',views.dashboard, name='dashboard'),
# path('invoices',views.invoices, name='invoices'),
# path('products',views.products, name='products'),
# path('clients',views.clients, name='clients'),