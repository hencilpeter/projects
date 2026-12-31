# =======================
# Django core
# =======================
from django.shortcuts import render, redirect, reverse 
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.template.loader import get_template 
from django.template import TemplateDoesNotExist
from django.conf import settings
from django.apps import apps
from django.db import transaction, models, IntegrityError

# =======================
# Django ORM utilities
# =======================
from django.db.models import (
    Count,
    Max,
    Sum,
    Q,
    BooleanField,
    ForeignKey,
)

from django.db.models.functions import TruncMonth, Trim # , Lower

# =======================
# Third-party libraries
# =======================
from weasyprint import HTML, CSS

# =======================
# App config & services
# =======================
from .config import REPORT_CONFIG
from .services import (
    get_report_queryset,
    serialize_report_data,
    export_data,
)

# =======================
# Forms
# =======================
from . import forms
from .forms import (
    CustomerForm,
    InvoiceForm,
    CompanySettingsForm,
    CustomerPriceCatalogForm,
    PriceListFormSet,
)

# =======================
# Models
# =======================
from .models import (
    Parties,
    PartyRole,
    Configuration,
    Invoice,
    InvoiceItem,
    PriceCatalog,
    CompanySettings,
    Product,
    CustomerPriceCatalog,
    Materials,
    Order,
    OrderSpecification,
    Sales,
    PaymentReceipt,
    PaymentAllocation,
    OpeningBalance,
    Expense,
    Purchase,
    ProfitLoss,
    TwineInventory,
    MaterialConversionRatio,
    ProcessingCost,
    MachineOperationalCost,
    AdditionalCost,
    ExtraMeshConfig,
    SettlementInvoice,
    PriceListConfiguration,
    PriceListColourConfiguration,
    AdHocColourConfiguration,
    TargetProfitConfiguration,
    TransportationDetails,
    PartyTransportationDetail,

)

# =======================
# Serializers
# =======================
from .serializers import MODEL_REGISTRY, UNIQUE_KEY_MODEL, fk_lookup_field, m2m_export_values, coerce_json_field_value

# =======================
# Utilities
# =======================
from collections import defaultdict, OrderedDict
from decimal import Decimal, ROUND_DOWN,ROUND_HALF_UP
from datetime import datetime
from zipfile import ZipFile
import csv
import json
import io
import os

# Excel sheets
from .models import ExcelSheet
from django.views.decorators.csrf import csrf_exempt

AUTO_FIELDS = {"id", "created_at", "updated_at"}


# Global cache
_CUSTOMER_PRICE_DICT = None

_PRODUCT_DICT = None


# @singleton
class Configurations:
    
    def __init__(self):
        configurations = Configuration.objects.all() 
        self.config = defaultdict()
        self.config['CompanyName'] = 'Marania Filaments'#configurations['CompanyName']
        #self.config['CGST'] = configurations['CGST']
        #self.config['SGST'] = configurations['SGST']
        #self.config['IGST'] = configurations['IGST']

try:
    company_settings, created = CompanySettings.objects.get_or_create(id=1)
except Exception:
    # DB schema not ready yet (e.g. during migrations). Callers handle None.
    company_settings = None

#######################################################-Common Functions-#############
def round_half_up(value, decimals=0):
    value = Decimal(str(value))
    rounding_format = '1.' + '0' * decimals
    return value.quantize(Decimal(rounding_format), rounding=ROUND_HALF_UP)

def get_next_invoice_number():
    try:
        # Get the single CompanySettings row
        settings = CompanySettings.objects.get(id=1)
        # Format: PREFIX + current invoice number
        next_invoice = f"{settings.current_invoice_number+1}"
        return next_invoice
    except CompanySettings.DoesNotExist:
        # Handle case if row is missing
        return None

def get_invoices_dict():
    invoice_items = InvoiceItem.objects.select_related('invoice').all()
    invoices = Invoice.objects.all()
    
    invoice_dict = defaultdict(lambda:{})
    invice_item_dict = defaultdict(lambda:{})
    for invoice_item in invoice_items:
        if invoice_item.invoice.invoice_number not in invice_item_dict:
            invice_item_dict[invoice_item.invoice.invoice_number] = [invoice_item]
        else:
            invice_item_dict[invoice_item.invoice.invoice_number].append(invoice_item)

    for invoice in invoices:
        invoice_dict[invoice.invoice_number]={
                    "invoice_date": invoice.invoice_date,
                    #bill to 
                    "customer_code":invoice.customer_code,"customer_name":invoice.customer_name,
                    "customer_gst":invoice.customer_gst,"customer_address":invoice.customer_address,                    
                    "customer_contact":invoice.customer_contact,"customer_email":invoice.customer_email, 
                    #ship to
                    "ship_to_customer_code":invoice.ship_to_customer_code, "ship_to_customer_name":invoice.ship_to_customer_name,
                    "ship_to_customer_gst":invoice.ship_to_customer_gst, "ship_to_customer_address":invoice.ship_to_customer_address,
                    "ship_to_customer_contact":invoice.ship_to_customer_contact,"ship_to_customer_email":invoice.ship_to_customer_email,

                    "dispatched_through":invoice.dispatched_through,
                    "destination":invoice.destination,
                    "vehicle_no": "" if invoice.vehicle_name_number == "" or invoice.vehicle_name_number == None else  invoice.vehicle_name_number,
                    "invoice_items":invice_item_dict[invoice.invoice_number],
                    "remark":invoice.remark}
    
    return invoice_dict

def get_parties_dict():
    parties_dict = defaultdict(dict)

    parties = Parties.objects.prefetch_related('roles').all()

    for party in parties:
        parties_dict[party.code] = {
            "name": party.name,
            "gst": party.gst,
            "phone": party.phone,
            "email": party.email,
            "address_bill_to": party.address_bill_to,
            "address_ship_to": party.address_ship_to,
            "is_within_state": party.is_within_state,
            "roles": [r.role for r in party.roles.all()],
            "created_at": party.created_at,
            "updated_at": party.updated_at,
        }
        
    return parties_dict

def get_product_dict():
    global _PRODUCT_DICT

    # ✅ Return cached dictionary if already initialized
    if _PRODUCT_DICT is not None:
        return _PRODUCT_DICT

    # ✅ Build dictionary only once
    products_dict = defaultdict(dict)

    products = Product.objects.select_related('material').all()

    for product in products:
        products_dict[product.code] = {
            "name": product.name,
            "display_name": product.display_name,
            "hsn": product.hsn,

            # Material reference
            "material_code": product.material.code if product.material else None,
            "material_name": product.material.name if product.material else None,

            # Tax rates
            "cgst": str(product.cgst),
            "sgst": str(product.sgst),
            "igst": str(product.igst),

            "description": product.description,
        }

    # ✅ Cache globally
    _PRODUCT_DICT = products_dict

    return _PRODUCT_DICT

def reset_global_dict():
    global _PRODUCT_DICT
    global _CUSTOMER_PRICE_DICT

    _PRODUCT_DICT = None
    _CUSTOMER_PRICE_DICT = None

def get_first_part(value):
    if not value:
        return ""
    return value.split("-", 1)[0]

def print_dict(d, indent=0):
    for key, value in d.items():
        print(" " * indent + str(key) + ":")
        if isinstance(value, dict):
            print_dict(value, indent + 4)
        else:
            print(" " * (indent + 4) + str(value))

def get_product_code_from_price_code(price_code):
    price_catalog = (
        PriceCatalog.objects
        .filter(code=price_code, is_active=True)
        .select_related("product")
        .first()
    )
    if price_catalog and price_catalog.product:
        return price_catalog.product.code

    return ""

def get_price_catalog_object_from_price_code(price_code):
    price_catalog = (
        PriceCatalog.objects
        .filter(code=price_code, is_active=True)
        .select_related("product")
        .first()
    )
   
    return price_catalog



def get_customer_price_dictionary():
    global _CUSTOMER_PRICE_DICT

    # ✅ If already initialized, return cached object
    if _CUSTOMER_PRICE_DICT is not None:
        return _CUSTOMER_PRICE_DICT

    # ✅ Initialize dictionary only once
    customer_price_dict = defaultdict(lambda: -1)

    # [customer_code][product_code][size_range] = price details
    for customer_price_catalog in CustomerPriceCatalog.objects.all():

        customer_code = customer_price_catalog.customer.code

        if customer_price_dict[customer_code] == -1:
            customer_price_dict[customer_code] = defaultdict(lambda: -1)

        price_code = customer_price_catalog.price_code
        product_code = get_product_code_from_price_code(price_code=price_code)
        if price_code == "":
            print("##########price code empty")
            continue
        
        if customer_price_dict[customer_code][product_code] == -1:
            customer_price_dict[customer_code][product_code] = {}
     

        for price_item in PriceCatalog.objects.filter(code=price_code):
            size_range = f"{price_item.mesh_size_start}-{price_item.mesh_size_end}"

            customer_price_dict[customer_code][product_code][size_range] = {
                "price": str(price_item.price),
                "price_code": price_code,
                "sequence_id": price_item.sequence_id,
                "customer_group": price_item.customer_group,
                "customer_name": customer_price_catalog.customer.name,
                "colour_extra_price": customer_price_catalog.colour_extra_price,
                "small_mesh_size_extra_price": customer_price_catalog.small_mesh_size_extra_price,
                "gst_included": customer_price_catalog.gst_included,
            }

    # ✅ Cache it globally
    _CUSTOMER_PRICE_DICT = customer_price_dict

    return _CUSTOMER_PRICE_DICT

# def get_customer_price_dictionary():

#     customer_price_dict = defaultdict(lambda: -1)

#     # [customer_code][product_code][size_range] = price details
#     for customer_price_catalog in CustomerPriceCatalog.objects.all():

#         customer_code = customer_price_catalog.customer.code

#         if customer_price_dict[customer_code] == -1:
#             customer_price_dict[customer_code] = defaultdict(lambda: -1)

#         product_code = customer_price_catalog.price_catalog.product.code

#         if customer_price_dict[customer_code][product_code] == -1:
#             customer_price_dict[customer_code][product_code] = {}

#         price_code = customer_price_catalog.price_catalog.code

#         for price_item in PriceCatalog.objects.filter(code=price_code):
#             size_range = f"{price_item.mesh_size_start}-{price_item.mesh_size_end}"

#             customer_price_dict[customer_code][product_code][size_range] = {
#                 "price": price_item.price,
#                 "price_code": price_code,
#                 "sequence_id": price_item.sequence_id,
#                 "customer_group": price_item.customer_group,
#                 "customer_name":customer_price_catalog.customer.name,
#                 "colour_extra_price": customer_price_catalog.colour_extra_price,
#                 "small_mesh_size_extra_price": customer_price_catalog.small_mesh_size_extra_price,
#                 "gst_included": customer_price_catalog.gst_included,
#             }

#     return customer_price_dict


########################################################-Helper Functions-############
def number_to_words(num):
    """
    Convert a number to words in Indian numbering system with Rupees and Paise.
    """

    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
            "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen",
            "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
    
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def two_digits(n):
        if n < 20:
            return ones[n]
        else:
            return tens[n // 10] + (" " + ones[n % 10] if n % 10 != 0 else "")
    
    def three_digits(n):
        h = n // 100
        rem = n % 100
        if h and rem:
            return ones[h] + " Hundred " + two_digits(rem)
        elif h:
            return ones[h] + " Hundred"
        elif rem:
            return two_digits(rem)
        else:
            return ""
    
    def convert_to_words(n):
        crore = n // 10000000
        n %= 10000000
        lakh = n // 100000
        n %= 100000
        thousand = n // 1000
        n %= 1000
        hundred = n  # remaining
        
        parts = []
        if crore: parts.append(three_digits(crore) + " Crore")
        if lakh: parts.append(three_digits(lakh) + " Lakh")
        if thousand: parts.append(three_digits(thousand) + " Thousand")
        if hundred: parts.append(three_digits(hundred))
        
        return " ".join(parts)
    
    # Split rupees and paise
    rupees = int(num)
    paise = int(round((num - rupees) * 100))

    words = ""
    if rupees:
        words += "Rupees " + convert_to_words(rupees)
    if paise:
        if words:
            words += " and "
        words += convert_to_words(paise) + " Paise"
    if not words:
        words = "Rupees Zero"
    words += " Only"
    
    return words

# Test examples
# print(number_to_words(12345678.90))
# print(number_to_words(5000))
# print(number_to_words(0.75))
# print(number_to_words(0))



def invoice_summary():
    invoice_items = InvoiceItem.objects.select_related('invoice').all()

    invoice_summary = {}

    for invoice_item in invoice_items:
        invoice_number = invoice_item.invoice.invoice_number
        item_subtotal = Decimal(invoice_item.item_quantity * invoice_item.item_price).quantize(Decimal("0.00"))
        gross_total = invoice_item.invoice.gross_total

        if invoice_number not in invoice_summary:
            invoice_summary[invoice_number] = {
                'date': invoice_item.invoice.invoice_date,
                'customer': invoice_item.invoice.customer_name,
                'weight': invoice_item.item_quantity,
                'sub_total': item_subtotal,
                'invoice_amount': gross_total
            }
        else:
            summary = invoice_summary[invoice_number]
            summary['weight'] += invoice_item.item_quantity
            summary['sub_total'] += item_subtotal
    return invoice_summary

#################################

@login_required
def dashboard(request):

    # -------- SUMMARY COUNTS --------
    total_customers = Parties.objects.count()
    total_products = Product.objects.count()
    total_price_catalogs = PriceCatalog.objects.count()
    total_invoices = Invoice.objects.count()
    total_sales = Sales.objects.count()
    total_purchases = Purchase.objects.count()
    total_twine_inventory = TwineInventory.objects.count()

    # -------- TWINE INVENTORY SUMMARY --------
    from datetime import datetime
    current_month = datetime.now().month
    current_year = datetime.now().year
    twine_inventory_current = TwineInventory.objects.filter(month=current_month, year=current_year)
    total_twine_balance = sum(ti.balance for ti in twine_inventory_current)

    # -------- SALES SUMMARY --------
    sales_current_month = Sales.objects.filter(sales_entry_date__month=current_month, sales_entry_date__year=current_year)
    total_sales_amount = sum(s.total_amount for s in sales_current_month if s.total_amount)
    pending_sales = Sales.objects.filter(status='PENDING').count()

    # Previous month sales
    if current_month == 1:
        prev_month, prev_year = 12, current_year - 1
    else:
        prev_month, prev_year = current_month - 1, current_year
    sales_prev_month = Sales.objects.filter(sales_entry_date__month=prev_month, sales_entry_date__year=prev_year)
    total_sales_amount_prev = sum(s.total_amount for s in sales_prev_month if s.total_amount)
    if total_sales_amount_prev > 0:
        sales_change_pct = round(((total_sales_amount - total_sales_amount_prev) / total_sales_amount_prev) * 100, 1)
    else:
        sales_change_pct = 0.0 if total_sales_amount == 0 else 100.0

    # -------- PURCHASE SUMMARY --------
    purchase_current_month = Purchase.objects.filter(delivery_date__month=current_month, delivery_date__year=current_year)
    total_purchase_amount = sum(p.total_amount for p in purchase_current_month if p.total_amount)
    pending_purchases = Purchase.objects.filter(payment_status='PENDING').count()

    # Previous month purchases
    purchase_prev_month = Purchase.objects.filter(delivery_date__month=prev_month, delivery_date__year=prev_year)
    total_purchase_amount_prev = sum(p.total_amount for p in purchase_prev_month if p.total_amount)
    if total_purchase_amount_prev > 0:
        purchase_change_pct = round(((total_purchase_amount - total_purchase_amount_prev) / total_purchase_amount_prev) * 100, 1)
    else:
        purchase_change_pct = 0.0 if total_purchase_amount == 0 else 100.0

    # -------- INVOICED AMOUNT SUMMARY --------
    invoice_current_month = Invoice.objects.filter(invoice_date__month=current_month, invoice_date__year=current_year)
    total_invoiced_amount = sum(inv.gross_total for inv in invoice_current_month if inv.gross_total)

    invoice_prev_month = Invoice.objects.filter(invoice_date__month=prev_month, invoice_date__year=prev_year)
    total_invoiced_amount_prev = sum(inv.gross_total for inv in invoice_prev_month if inv.gross_total)
    if total_invoiced_amount_prev > 0:
        invoice_change_pct = round(((total_invoiced_amount - total_invoiced_amount_prev) / total_invoiced_amount_prev) * 100, 1)
    else:
        invoice_change_pct = 0.0 if total_invoiced_amount == 0 else 100.0

    # -------- LATEST CUSTOMERS --------
    latest_customers = Parties.objects.order_by("-created_at")[:5]

    # -------- RECENT INVOICES --------
    recent_invoices = Invoice.objects.order_by("-invoice_date")[:5]

    # -------- RECENT SALES --------
    recent_sales = Sales.objects.order_by("-sales_entry_date")[:5]

    # -------- RECENT PURCHASES --------
    recent_purchases = Purchase.objects.order_by("-delivery_date")[:5]

    # -------- INVOICE CHART: INVOICES PER MONTH --------
    # invoice_data = (
    #     Invoice.objects
    #     .annotate(month=TruncMonth("invoice_date"))
    #     .values("month")
    #     .annotate(count=Count("id"))
    #     .order_by("month")
    # )
    from django.db.models import Count, Sum
    from django.db.models.functions import TruncMonth, Coalesce
    from decimal import Decimal
    invoice_data = (
    Invoice.objects
    .annotate(month=TruncMonth("invoice_date"))
    .values("month")
    .annotate(
        invoice_count=Count("id", distinct=True),
        total_gst_amount=Coalesce(
            Sum("items__item_gst_amount"),
            Decimal("0.00")
        ),
        total_amount_with_gst=Coalesce(
            Sum("items__item_total_with_gst"),
            Decimal("0.00")
        ),
    )
    .order_by("month")
)

    # print(invoice_data)
    invoice_months = [d["month"].strftime("%b %Y") for d in invoice_data]
    #invoice_counts = [d["count"] for d in invoice_data]
    invoice_counts = [d["invoice_count"] for d in invoice_data]
    total_gst_amount = [d["total_gst_amount"] for d in invoice_data]
    total_amount_with_gst = [d["total_amount_with_gst"] for d in invoice_data]

    # -------- SALES REVENUE CHART: SALES REVENUE PER MONTH --------
    sales_rev_data = (
        Sales.objects
        .annotate(month=TruncMonth("sales_entry_date"))
        .values("month")
        .annotate(total_revenue=Coalesce(Sum("total_amount"), Decimal("0.00")))
        .order_by("month")
    )

    sales_rev_months = [d["month"].strftime("%b %Y") for d in sales_rev_data]
    sales_rev_values = [d["total_revenue"] for d in sales_rev_data]

    # -------- AUTOMATIC BACKUP STATUS --------
    from .auto_backup import get_backup_state
    from django.utils import timezone
    backup_state = get_backup_state()
    pending_backup_changes = backup_state.pending_changes
    last_backup_at = backup_state.last_backup_at
    last_backup_filename = backup_state.last_backup_filename
    days_since_last_backup = None
    if last_backup_at:
        try:
            days_since_last_backup = max(0, (timezone.now() - last_backup_at).days)
        except Exception:
            days_since_last_backup = 0

    # -------- CONTEXT FOR TEMPLATE --------
    context = {
        "pending_backup_changes": pending_backup_changes,
        "last_backup_at": last_backup_at,
        "last_backup_filename": last_backup_filename,
        "days_since_last_backup": days_since_last_backup,
        "total_customers": total_customers,
        "total_products": total_products,
        "total_price_catalogs": total_price_catalogs,
        "total_invoices": total_invoices,
        "total_sales": total_sales,
        "total_purchases": total_purchases,
        "total_twine_inventory": total_twine_inventory,

        "latest_customers": latest_customers,
        "recent_invoices": recent_invoices,
        "recent_sales": recent_sales,
        "recent_purchases": recent_purchases,

        "invoice_months": invoice_months,
        "invoice_counts": invoice_counts,
        "total_gst_amount": total_gst_amount,
        "total_amount_with_gst":total_amount_with_gst,

        "sales_rev_months": sales_rev_months,
        "sales_rev_values": sales_rev_values,

        "total_twine_balance": total_twine_balance,
        "total_sales_amount": total_sales_amount,
        "sales_change_pct": sales_change_pct,
        "pending_sales": pending_sales,
        "total_purchase_amount": total_purchase_amount,
        "purchase_change_pct": purchase_change_pct,
        "pending_purchases": pending_purchases,

        "total_invoiced_amount": total_invoiced_amount,
        "invoice_change_pct": invoice_change_pct,
    }

    #TODO - check customer price catalog
    get_customer_price_dictionary()
    return render(request, "marania_invoice_app/dashboard.html", context)



def parties(request):
    customers = Parties.objects.prefetch_related("roles").all()
    form = CustomerForm()
   
    # Prepare unique values for select filters
    unique_codes = customers.values_list('code', flat=True).distinct()
    unique_names = customers.values_list('name', flat=True).distinct()
    unique_roles_qs = PartyRole.objects.filter(parties__in=customers).distinct()
    unique_roles = [role.role for role in unique_roles_qs]

    transportation_details_list = list(
        TransportationDetails.objects.all().order_by('transportation_type', 'transporter_name', 'id')
    )
    transportation_details_json = json.dumps([
        {
            "id": d.id,
            "transportation_type": d.transportation_type,
            "transportation_type_display": d.get_transportation_type_display(),
            "transporter_name": d.transporter_name or "",
            "transporter_gst": d.transporter_gst or "",
            "delivery_place": d.delivery_place or "",
            "vehicle_type": d.vehicle_type or "",
            "vehicle_number": d.vehicle_number or "",
        }
        for d in transportation_details_list
    ])

    context = {
        "form": form,
        "customers": customers,
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "unique_roles": unique_roles,
        "transportation_details_list": transportation_details_list,
        "transportation_details_json": transportation_details_json,
        "transportation_type_groups": TransportationDetails.TRANSPORTATION_TYPE_CHOICES,
    }

    return render(request, "marania_invoice_app/party.html", context)


def load_party(request, code):
    #customer = Parties.objects.prefetch_related("roles", "items").get(code=code)
    customer = Parties.objects.get(code=code)
 
    
    roles_ids = list(customer.roles.values_list('id', flat=True))

    transport_data = []
    links = (
        PartyTransportationDetail.objects
        .filter(party_id=customer.code)
        .select_related('transportation_detail')
        .order_by('id')
    )
    for link in links:
        td = link.transportation_detail
        if not td:
            continue
        transport_data.append({
            "transportation_detail_id": td.id,
            "transportation_type": td.transportation_type,
            "transportation_type_display": td.get_transportation_type_display(),
            "transporter_name": td.transporter_name or "",
            "transporter_gst": td.transporter_gst or "",
            "delivery_place": td.delivery_place or "",
            "vehicle_type": td.vehicle_type or "",
            "vehicle_number": td.vehicle_number or "",
            "is_default": link.is_default_transport,
        })
    
    data = {
        #"id": customer.id,
        "code": customer.code,
        "name": customer.name,
        "gst": customer.gst,
        "phone": customer.phone,
        "email": customer.email,
        "distance_km": customer.distance_km,
        "address_bill_to": customer.address_bill_to,
        "address_ship_to": customer.address_ship_to,
        "is_within_state": customer.is_within_state,
        "roles": roles_ids,
        "transport_details": transport_data,
    }
    return JsonResponse(data)

def show_gst_calculator(request):
     return render(request, "marania_invoice_app/gst_calculator.html") 

def show_gst_calculator_from_main_UI(request):
     return render(request, "marania_invoice_app/view_gst_calculator.html") 

def invoice_entry(request):
    Invoices =Invoice.objects.order_by('-invoice_date', '-invoice_number')
    Customers = Parties.objects.all()
    customer_dict = defaultdict(lambda:-1)
    transporter_dict = defaultdict(lambda:-1)
    # price_dict = defaultdict(lambda:-1)
    
    # customer details 
    for customer in Parties.objects.all():
        customer_dict[customer.code] = {'name':customer.name, 'gst':customer.gst, 'phone':customer.phone, 'email':customer.email, 
                                        'address_bill_to':customer.address_bill_to, 'address_ship_to':customer.address_ship_to,
                                        'is_within_state':customer.is_within_state
                                        }
    
    # transportation details (from pre-configured TransportationDetails linked to parties)
    for link in PartyTransportationDetail.objects.select_related('transportation_detail').all():
        td = link.transportation_detail
        if not td:
            continue
        code = link.party_id
        vehicle_display = " ".join(x for x in [(td.vehicle_type or '').strip(), (td.vehicle_number or '').strip()] if x)
        transporter_dict_temp = {
            'transportation_detail_id': td.id,
            'transportation_type': td.transportation_type,
            'delivery_place': td.delivery_place or '',
            'transporter_name': td.transporter_name or '',
            'transporter_gst': td.transporter_gst or '',
            'vehicle_type': td.vehicle_type or '',
            'vehicle_number': td.vehicle_number or '',
            'vehicle_name_number': vehicle_display,
            'is_default_transport': link.is_default_transport,
        }
        if code not in transporter_dict:
            transporter_dict[code] = [transporter_dict_temp]
        else:
            transporter_dict[code].append(transporter_dict_temp)

    summary_data = invoice_summary()
    product_dict = get_product_dict()
    customer_price_dict = get_customer_price_dictionary()
    next_invoice_number = get_next_invoice_number()
    formatted_number = f"{int(next_invoice_number):04d}"
    invoice_number =  company_settings.invoice_prefix + "-" + formatted_number + "-" + company_settings.finance_year
    context = {'invoice_form': forms.InvoiceForm(initial={'invoice_number':invoice_number}) , 
               'invoices':Invoices, 'invoiceitems':summary_data,
               'customers':Customers, 'customer_dict': json.dumps(customer_dict),
               'transporter_dict':json.dumps(transporter_dict), 
               #'price_dict':json.dumps(price_dict),
               'customer_price_dict':json.dumps(customer_price_dict),
               'product_dict':json.dumps(product_dict),
               }

    return render(request, 'marania_invoice_app/invoice_entry.html', context)

      
############################-Functions-###################################


def create_party(request):
    if request.method == 'POST':
        action = request.POST.get("action")
        code = request.POST.get("code", "").strip()

        try:
            if action == "delete":
                Parties.objects.filter(code=code).delete()
                messages.success(request, f"Party {code} deleted successfully.")
                return redirect('parties')

            # Try to get existing party
            customer_instance = Parties.objects.get(code=code)
            form = CustomerForm(request.POST, instance=customer_instance)

        except Parties.DoesNotExist:
            # Create new party
            form = CustomerForm(request.POST)

        if form.is_valid():
            # Parse selected transportation details (grouped by type; one default per type)
            type_labels = dict(TransportationDetails.TRANSPORTATION_TYPE_CHOICES)
            transportation_detail_ids = request.POST.getlist('transportation_detail_id[]')
            row_index_list = request.POST.getlist('transport_row_index[]')
            default_by_type = {
                code: (request.POST.get('default_transport_' + code) or '').strip()
                for code in type_labels.keys()
            }

            selected_rows = []
            seen_detail_ids = set()
            for index, raw_id in enumerate(transportation_detail_ids):
                raw_id = (raw_id or '').strip()
                if not raw_id or not raw_id.isdigit() or raw_id in seen_detail_ids:
                    continue
                detail = TransportationDetails.objects.filter(pk=int(raw_id)).first()
                if not detail:
                    continue
                seen_detail_ids.add(raw_id)
                row_index = (row_index_list[index] if index < len(row_index_list) else str(index)).strip()
                selected_rows.append({
                    'row_index': row_index,
                    'detail': detail,
                    'type': detail.transportation_type,
                })

            # Validate exactly one default per transportation type group that has selections
            group_errors = []
            for code in type_labels.keys():
                rows_for_type = [r for r in selected_rows if r['type'] == code]
                if not rows_for_type:
                    continue
                chosen_default = default_by_type.get(code) or ''
                matched = [r for r in rows_for_type if r['row_index'] == chosen_default]
                if len(matched) != 1:
                    group_errors.append(
                        f"Please select one default transportation detail for {code} – {type_labels[code]}."
                    )
            if group_errors:
                for err in group_errors:
                    messages.error(request, err)
                return redirect('parties')

            # Save party and roles (ManyToMany handled in form.save())
            customer_obj = form.save()

            # Remove existing party -> transportation detail links
            PartyTransportationDetail.objects.filter(party_id=customer_obj.code).delete()

            link_list = []
            for row in selected_rows:
                link_list.append(PartyTransportationDetail(
                    party_id=customer_obj.code,
                    transportation_detail=row['detail'],
                    is_default_transport=(row['row_index'] == (default_by_type.get(row['type']) or '')),
                ))

            if link_list:
                try:
                    PartyTransportationDetail.objects.bulk_create(link_list)
                except IntegrityError as e:
                    messages.error(request, f"Failed to save transportations: {str(e)}")
                    return redirect('parties')

            messages.success(request, f"Party {customer_obj.code} saved successfully.")
            return redirect('parties')

        else:
            messages.error(request, "Please correct the errors below.")

    else:
        form = CustomerForm()

    context = {'form': form}
    return render(request, 'marania_invoice_app/party.html', context)



def invoice_save(request):
    if request.method == 'POST':
        try:
            # Check if invoice_id exists → UPDATE MODE
            invoice_number = request.POST.get('invoice_number')
            invoice_instance = Invoice.objects.filter(invoice_number=invoice_number).first()
            is_new_invoice = False
            _prev_no_of_bags = invoice_instance.no_of_bags if invoice_instance else None
            if invoice_instance:
                form = InvoiceForm(request.POST, instance=invoice_instance)
            else:
                form = InvoiceForm(request.POST)
                is_new_invoice = True

            # Validate form
            if form.is_valid():

                invoice_instance = form.save()   # Creates or updates

                # Preserve No.of Bags when a legacy form post omits the field
                if not is_new_invoice and 'no_of_bags' not in request.POST:
                    invoice_instance.no_of_bags = _prev_no_of_bags
                    invoice_instance.save(update_fields=['no_of_bags'])

                # --- SELECTED TRANSPORTATION DETAILS (Company / Main / Local) ---
                def _selected_transport(raw_id, expected_type):
                    raw_id = (raw_id or '').strip()
                    if raw_id.isdigit():
                        return TransportationDetails.objects.filter(
                            pk=int(raw_id), transportation_type=expected_type
                        ).first()
                    return None

                if any(k in request.POST for k in (
                    'company_transportation_id', 'main_transportation_id', 'local_transportation_id'
                )):
                    company_td = _selected_transport(request.POST.get('company_transportation_id'), 'COMPANY')
                    main_td = _selected_transport(request.POST.get('main_transportation_id'), 'MAIN')
                    local_td = _selected_transport(request.POST.get('local_transportation_id'), 'LOCAL')

                    def _first_nonempty(*values):
                        for v in values:
                            if v is not None and str(v).strip():
                                return str(v).strip()
                        return ''

                    invoice_instance.company_transportation = company_td
                    invoice_instance.main_transportation = main_td
                    invoice_instance.local_transportation = local_td
                    if company_td or main_td or local_td:
                        invoice_instance.vehicle_name_number = _first_nonempty(
                            company_td.vehicle_number if company_td else '',
                            main_td.vehicle_number if main_td else '',
                        )
                        invoice_instance.dispatched_through = _first_nonempty(
                            main_td.transporter_name if main_td else '',
                            company_td.transporter_name if company_td else '',
                        )
                        invoice_instance.destination = _first_nonempty(
                            main_td.delivery_place if main_td else '',
                            company_td.delivery_place if company_td else '',
                        )
                        invoice_instance.transporter_gst = _first_nonempty(
                            main_td.transporter_gst if main_td else '',
                            company_td.transporter_gst if company_td else '',
                        )
                    invoice_instance.save(update_fields=[
                        'company_transportation', 'main_transportation', 'local_transportation',
                        'vehicle_name_number', 'dispatched_through', 'destination', 'transporter_gst',
                    ])

                # --- SAVE CURRENT INVOICE NUMBER ---
                # invoice_number_int =  get_next_invoice_number() #int(form.cleaned_data['invoice_number'])

                try:
                    with transaction.atomic():
                        if is_new_invoice:
                            settings = CompanySettings.objects.select_for_update().get(id=1)
                            settings.current_invoice_number += 1
                            settings.save()
                except CompanySettings.DoesNotExist:
                    print("###Exception raised while saving the invoice number")
                    pass

                # ============================
                #   PROCESS INVOICE ITEMS
                # ============================

                # Get item lists
                item_spec_list             = request.POST.getlist('item_spec[]')
                item_code_list             = request.POST.getlist('item_code[]')
                item_description_list      = request.POST.getlist('item_description[]')
                item_mesh_size_list        = request.POST.getlist('item_mesh_size[]')
                item_mesh_depth_list       = request.POST.getlist('item_mesh_depth[]')
                item_quantity_list         = request.POST.getlist('item_quantity[]')
                item_price_list            = request.POST.getlist('item_price[]')
                item_colour_list           = request.POST.getlist('item_colour[]')
                item_hsn_code_list         = request.POST.getlist('item_hsn_code[]')
                item_gst_amount_list       = request.POST.getlist('item_gst_amount[]')
                item_total_with_gst_list   = request.POST.getlist('item_total_with_gst[]')
                
                # ============================
                #     UPDATE MODE CLEANUP
                # ============================
                if invoice_instance:
                    # Delete all old items before inserting new ones
                    InvoiceItem.objects.filter(invoice=invoice_instance).delete()

                # ============================
                #     INSERT NEW ITEMS
                # ============================

                invoice_item_list = []

                for index in range(len(item_code_list)):
                    if item_code_list[index].strip():

                        invoice_item_list.append(
                            InvoiceItem(
                                invoice               = invoice_instance,
                                item_spec             = item_spec_list[index],
                                item_code             = item_code_list[index],
                                item_description      = item_description_list[index],
                                item_mesh_size        = item_mesh_size_list[index],
                                item_mesh_depth       = item_mesh_depth_list[index],
                                item_quantity         = item_quantity_list[index],
                                item_price            = item_price_list[index],
                                item_colour           = item_colour_list[index],
                                item_hsn_code         = item_hsn_code_list[index],
                                item_gst_amount       = item_gst_amount_list[index],
                                item_total_with_gst   = item_total_with_gst_list[index],
                            )
                        )

                if invoice_item_list:
                    InvoiceItem.objects.bulk_create(invoice_item_list)

            else:
                print("FORM IS NOT VALID")
                print(form.errors)

        except Exception as e:
            print("Exception raised...")
            print(f"Error: {e}")
            return HttpResponse(f"An error occurred: {e}")

        return redirect('invoice_entry')

    else:
        form = InvoiceForm()

    invoices = Invoice.objects.all()
    context = {
        'invoice_form': InvoiceForm(),
        'invoices': invoices
    }
    return render(request, 'marania_invoice_app/invoice_entry.html', context)

def update_invoice_payment_status(invoice):
    """Recalculate payment_status for an invoice based on allocations vs gross_total."""
    total_alloc = PaymentAllocation.objects.filter(
        invoice=invoice
    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
    if total_alloc >= invoice.gross_total:
        invoice.payment_status = 'Paid'
    elif total_alloc > 0:
        invoice.payment_status = 'Partial'
    else:
        invoice.payment_status = 'Pending'
    invoice.save(update_fields=['payment_status'])

    from datetime import date
    sales_records = Sales.objects.filter(invoice_no=invoice.invoice_number)
    if sales_records.exists():
        if invoice.payment_status == 'Paid':
            sales_records.update(status='PAID', payment_date=date.today())
        elif invoice.payment_status == 'Partial':
            sales_records.update(status='PARTIALLY_PAID', payment_date=date.today())

def update_expense_payment_status(expense):
    """Recalculate payment_status for an expense based on allocations vs expense_amount."""
    total_alloc = PaymentAllocation.objects.filter(
        expense=expense
    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
    balance = expense.expense_amount - total_alloc
    if balance <= 0:
        expense.payment_status = 'Paid'
    elif total_alloc > 0:
        expense.payment_status = 'Partially Paid'
    else:
        expense.payment_status = 'Pending'
    expense.balance_amount = balance
    expense.save(update_fields=['payment_status', 'balance_amount'])

def update_settlement_invoice_status(si):
    """Recalculate status for a settlement invoice based on allocations vs amount."""
    total_alloc = PaymentAllocation.objects.filter(
        settlement_invoice=si
    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
    balance = si.amount - total_alloc
    if balance <= 0:
        si.status = 'Paid'
    elif total_alloc > 0:
        si.status = 'Partially Paid'
    else:
        si.status = 'Pending'
    si.save(update_fields=['status'])

def decimal_to_str(value):
    return format(Decimal(str(value)).normalize(), 'f')

def get_invoice_dictonaries(invoice_number):
    invoice_dict = get_invoices_dict()
    partices_dict = get_parties_dict()
    product_dict = get_product_dict()

    company_dict = {"logo_url": "/static/images/marania_eagle_logo.png",
                    "name": company_settings.company_title, 
                    "address": company_settings.company_address,
                    "gstin": company_settings.company_gst,
                    "state_name": company_settings.company_state,
                    "state_code": company_settings.company_state_code,
                    "contact": company_settings.company_phone, 
                    "bank_account_name": company_settings.bank_account_name, 
                    "bank_name": company_settings.bank_name,
                    "bank_account_no": company_settings.bank_account_number, 
                    "bank_branch": company_settings.bank_branch,
                    "bank_ifsc":  company_settings.bank_ifsc,  
                    }
    consignee_dict= {
            "name": invoice_dict[invoice_number]["ship_to_customer_name"],
            "address": invoice_dict[invoice_number]["ship_to_customer_address"],
            "gstin": invoice_dict[invoice_number]["ship_to_customer_gst"],
            "contact":invoice_dict[invoice_number]["ship_to_customer_contact"],
            # "state_name": "Tamil Nadu",
            # "state_code": "33"
        }
    
    buyer_dict= {
            "name": invoice_dict[invoice_number]["customer_name"],
            "address": invoice_dict[invoice_number]["customer_address"],
            "gstin": invoice_dict[invoice_number]["customer_gst"],
            "contact":invoice_dict[invoice_number]["customer_contact"],
            # "state_name": "Tamil Nadu",
            # "state_code": "33"
        }
    invoice_items = invoice_dict[invoice_number]["invoice_items"]
    items= [
            # {"packages": "1", "description": ".20DK/34MM/150MD", "hsn": "5608", "gst_rate": 5, "quantity": "50.700 KGS", "rate": "476.19", "unit": "KGS", "amount": "24,142.83"},
        ]
    sub_total = 0
    total_quantity = 0
    cgst = sgst = igst = 0 
    # based on the customer decide cgst/sgst or igst 
    customer_code = invoice_dict[invoice_number]["customer_code"]
    is_within_state = partices_dict[customer_code]["is_within_state"]

    cgst_rate = Decimal(company_settings.cgst)
    sgst_rate = Decimal(company_settings.sgst)
    igst_rate = Decimal(company_settings.igst)
    gst_rate = cgst_rate + sgst_rate if is_within_state else igst_rate


    for invoice_item in invoice_items:
        amount = invoice_item.item_quantity * invoice_item.item_price 
        amount = Decimal(amount).quantize(Decimal("0.00"), rounding=ROUND_DOWN)
        sub_total += amount
        total_quantity += invoice_item.item_quantity
        description =  f"{invoice_item.item_description}" 
        # based on the product decide the HSN
        item_code = str(invoice_item.item_code)
        hsn =  str(product_dict[invoice_item.item_code]["hsn"])
        # items.append({"packages": "1", "description": description,"hsn": hsn, "gst_rate": gst_rate, "quantity": str(invoice_item.item_quantity) + " KGS", 
        #               "rate": invoice_item.item_price, "unit": "KGS", "amount": amount})
        items.append({"packages": "1", "description": description,"hsn": hsn, "gst_rate": gst_rate, "quantity": str(invoice_item.item_quantity) , 
                      "rate": invoice_item.item_price, "unit": "KGS", "amount": amount})
        
        
       
    if is_within_state :
        cgst = Decimal(Decimal(sub_total) * Decimal(company_settings.cgst/100)).quantize(Decimal("0.00"), rounding=ROUND_DOWN)
        sgst = Decimal(Decimal(sub_total) * Decimal(company_settings.sgst/100)).quantize(Decimal("0.00"), rounding=ROUND_DOWN)
    else:
        igst = Decimal(Decimal(sub_total) * Decimal(company_settings.igst/100)).quantize(Decimal("0.00"), rounding=ROUND_DOWN)

    total = sub_total + cgst + sgst + igst
    # rounded_total = round(total,2)
    rounded_total = round_half_up(total).quantize(Decimal('0.00'))
    round_off_amount = rounded_total - total
    tax_words =""
    amount_words = number_to_words(Decimal(rounded_total))
    invoice_date = invoice_dict[invoice_number]["invoice_date"]
    
    def _td_first(*values):
        for _v in values:
            if _v is not None and str(_v).strip():
                return str(_v).strip()
        return ''

    _inv_obj = Invoice.objects.filter(invoice_number=invoice_number).first()
    _company_td = _inv_obj.company_transportation if (_inv_obj and _inv_obj.company_transportation_id) else None
    _main_td = _inv_obj.main_transportation if (_inv_obj and _inv_obj.main_transportation_id) else None

    # Vehicle No: Company priority, then Main; fallback to saved text value
    _vehicle_no = _td_first(
        _company_td.vehicle_number if _company_td else '',
        _main_td.vehicle_number if _main_td else '',
    ) or invoice_dict[invoice_number]["vehicle_no"]
    # Dispatched through: Main priority, then Company
    _dispatched_through = _td_first(
        _main_td.transporter_name if _main_td else '',
        _company_td.transporter_name if _company_td else '',
    ) or invoice_dict[invoice_number]["dispatched_through"]
    # Destination: Main priority, then Company
    _destination = _td_first(
        _main_td.delivery_place if _main_td else '',
        _company_td.delivery_place if _company_td else '',
    ) or invoice_dict[invoice_number]["destination"]

    invoice= {
            "invoice_no": invoice_number,
            "date": invoice_date.strftime("%d-%m-%Y"),
            "financial_year": company_settings.finance_year,
            "no_of_bags": (_inv_obj.no_of_bags if _inv_obj else None),
            "delivery_note": "",
            "payment_terms": "",
            "reference_no": "",
            "other_ref": "",
            "order_no": "",
            "order_date": "",
            "dispatch_doc": "",
            "delivery_date": "",
            "dispatch_mode": "",
            "destination": _destination,
            "lr_no": "",
            "vehicle_no": _vehicle_no,
            "terms_delivery": "",
            "dispatched_through": _dispatched_through,
            "subtotal": sub_total ,
            "total_quantity":total_quantity,
            "cgst_amount": cgst,
            "sgst_amount": sgst,
            "igst_amount": igst,
            "igst_rate": decimal_to_str(igst_rate),
            "sgst_rate": decimal_to_str(sgst_rate),
            "cgst_rate": decimal_to_str(cgst_rate),
            "round_off": round_off_amount,
            "total": rounded_total,
            "tax_words": "",
            "amount_words": amount_words}
    
    return company_dict, invoice, consignee_dict, buyer_dict, items



def invoice_view(request, invoice_number):
    invoice_dict = get_invoices_dict()
    if invoice_dict[invoice_number] == -1:
        context = {}
        return  render(request, 'marania_invoice_app/invoice_view.html', context) 

    company_dict, invoice, consignee_dict, buyer_dict, items = get_invoice_dictonaries(invoice_number)
    context = {"company":company_dict, "invoice":invoice, "consignee":consignee_dict, "buyer":buyer_dict, "items":items}

    return render(request, 'marania_invoice_app/invoice_view.html', context) 


def invoice_pdf(request, invoice_number):
    company_dict, invoice, consignee_dict, buyer_dict, items = get_invoice_dictonaries(invoice_number)
    context = {
        "company": company_dict,
        "invoice": invoice,
        "consignee": consignee_dict,
        "buyer": buyer_dict,
        "items": items
    }

    template = get_template('marania_invoice_app/invoice_view.html')
    html_string = template.render(context)

    css_string = """
        @page {
            size: A4;
            margin: 10mm;
        }

        * {
            box-sizing: border-box;
        }

        body {
            margin: 0;
            padding: 0;
            font-family: Arial, sans-serif;
        }

        /* --- FIX HEADER ALIGNMENT --- */
        .invoice-header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 10px;
        }

        .invoice-header-left,
        .invoice-header-right {
            width: 49%;
        }

        .invoice-box {
            border: 1px solid #000;
            padding: 8px;
        }
    """

    html = HTML(string=html_string)
    css = CSS(string=css_string)
    pdf_file = html.write_pdf(stylesheets=[css])

    response = HttpResponse(pdf_file, content_type='application/pdf')
    customer_name = buyer_dict["name"]
    
    customer_name = (customer_name.strip().replace(" ", "_").replace(".", ""))
    invoice_date = invoice["date"]
    invoice_date  = (invoice_date.strip().replace("-", "").replace(".", ""))
    invoice_title = f"Marania_Invoice_{invoice_number}_{customer_name}_{invoice_date}.pdf" 

    response['Content-Disposition'] = f'attachment; filename="{invoice_title}"'

    return response

   
def company_settings_view(request):
    settings, created = CompanySettings.objects.get_or_create(id=1)

    if request.method == "POST":
        form = CompanySettingsForm(request.POST, request.FILES, instance=settings)
        if form.is_valid():
            form.save()
            reset_global_dict()
            messages.success(request, "Settings saved successfully!")
            return redirect("company_settings")  # redirect to same view

    else:
        form = CompanySettingsForm(instance=settings)
    return render(request, "marania_invoice_app/company_settings_form.html", {"form": form})
  

def get_invoice(request, invoice_number):
    # print("get invoice called!!!!!!")
    invoice = Invoice.objects.get(invoice_number=invoice_number)
    items = InvoiceItem.objects.filter(invoice=invoice).values(
        'item_spec', 'item_code', 'item_description', 'item_mesh_size', 'item_mesh_depth',
        'item_quantity', 'item_price' , 'item_colour', 'item_hsn_code', 'item_gst_amount', 'item_total_with_gst'
    )
    return JsonResponse({
        "invoice": {
            "invoice_number": invoice.invoice_number,
            "invoice_date": invoice.invoice_date.strftime("%Y-%m-%d"),
            "customer_code": invoice.customer_code,
            "customer_name": invoice.customer_name,
            "customer_gst": invoice.customer_gst,
            "customer_address": invoice.customer_address,
            "customer_contact": invoice.customer_contact,
            "customer_email": invoice.customer_email,
            "ship_to_customer_code": invoice.ship_to_customer_code,
            "ship_to_customer_name": invoice.ship_to_customer_name,
            "ship_to_customer_gst": invoice.ship_to_customer_gst,
            "ship_to_customer_address": invoice.ship_to_customer_address,
            "ship_to_customer_contact": invoice.ship_to_customer_contact,
            "ship_to_customer_email": invoice.ship_to_customer_email,
            "dispatched_through": invoice.dispatched_through,
            "destination": invoice.destination,
            "vehicle_name_number":invoice.vehicle_name_number,
            "transporter_gst": invoice.transporter_gst,
            "remark":invoice.remark,
            "payment_status": invoice.payment_status,
            "company_transportation_id": invoice.company_transportation_id or "",
            "main_transportation_id": invoice.main_transportation_id or "",
            "local_transportation_id": invoice.local_transportation_id or "",
            "no_of_bags": invoice.no_of_bags if invoice.no_of_bags is not None else ""
        },
        "items": list(items)
    })



def add_price_list(request):
    if request.method == "POST":
        formset = PriceListFormSet(request.POST)

        if formset.is_valid():
            formset.save()
            messages.success(request, "Price list records saved successfully!")
            return redirect("add_price_list")
        else:
            messages.error(request, "Please correct the errors and try again.")
    else:
        formset = PriceListFormSet(queryset=PriceCatalog.objects.none())

    saved_prices = PriceCatalog.objects.all()
    products = Product.objects.all()

    unique_product_names = {f"{p.code}-{p.name}" for p in products}
    unique_customer_group = {p.customer_group for p in saved_prices}
    unique_price_codes =  {price.code for price in saved_prices}

    filter_header = {
        'product_names': unique_product_names,
        'customer_groups': unique_customer_group,
        'price_codes':unique_price_codes,
    }

    return render(
        request,
        "marania_invoice_app/price_catalog.html",
        {
            "formset": formset,
            "saved_prices": saved_prices,
            "filter_header": filter_header,
        }
    )

def load_price_list(request, price_code):
    items = PriceCatalog.objects.filter(code=price_code).order_by("sequence_id")

    data = {
        "items": [
            {
                "product": f"{p.product.code}-{p.product.name}",
                "sequence_id": p.sequence_id,
                "code": p.code,
                "customer_group": p.customer_group,
                "mesh_size_start": p.mesh_size_start,
                "mesh_size_end": p.mesh_size_end,
                "price": str(p.price),
            }
            for p in items
        ]
    }

    return JsonResponse(data)

def save_price_list(request):
    if request.method != "POST":
        return JsonResponse({"error": "Invalid method"}, status=405)

    try:
        data = json.loads(request.body)
        items = data.get("items", [])
        if not items:
            return JsonResponse({"error": "No items received"}, status=400)

        price_code = items[0].get("code")
        if not price_code:
            return JsonResponse({"error": "Price code missing"}, status=400)

        action = data.get("action")

        PriceCatalog.objects.filter(code=price_code).delete()

        if action == "delete":
            return JsonResponse({"status": "deleted"})

        new_objs = []
        for item in items:
            product_name = item.get("product")
            product_code = product_name.split("-")[0]

            product_obj = Product.objects.get(code=product_code)

            new_objs.append(PriceCatalog(
                product=product_obj,
                sequence_id=item.get("sequence_id"),
                code=item.get("code"),
                customer_group=item.get("customer_group"),
                mesh_size_start=item.get("mesh_size_start"),
                mesh_size_end=item.get("mesh_size_end"),
                price=item.get("price"),
            ))

        PriceCatalog.objects.bulk_create(new_objs)

        # reset the global cache
        reset_global_dict()

        return JsonResponse({"status": "saved", "count": len(new_objs)})

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)

@login_required    
def customer_price_catalog(request):
    customers = Parties.objects.all()
    unique_price_catalogs = list({ pc.code +"-"+pc.customer_group   for pc in PriceCatalog.objects.all()})
    price_catalogs = []
    for unique_price_catalog in unique_price_catalogs:
        price_code = get_first_part(unique_price_catalog)
        price_catalogs.append(PriceCatalog.objects.filter(code=price_code).first())
    
    catalogs = CustomerPriceCatalog.objects.all()
    
    if request.method == "POST":
        action = request.POST.get("action")
        testids =  request.POST.getlist("id")
        ids = request.POST.getlist("row_id")
        customer_vals = request.POST.getlist("customer")
        catalog_vals = request.POST.getlist("price_catalog")
        gst_vals = request.POST.getlist("gst_included")
        colour_vals = request.POST.getlist("colour_extra_price")
        mesh_vals = request.POST.getlist("small_mesh_size_extra_price")
        remark_vals = request.POST.getlist("remark")

        for idx in range(len(customer_vals)):
            row_id = ids[idx].strip() if idx < len(ids) else ""
            customer_code = customer_vals[idx]
            price_code = catalog_vals[idx]
            
            # Skip blank rows
            if not customer_code or not customer_vals:
                continue

            if action == "delete":
                CustomerPriceCatalog.objects.filter(customer__code=customer_code,price_code = price_code).delete()
                continue

            # SAVE ACTION
            try:
                # update logic - get the existing object 
                obj = CustomerPriceCatalog.objects.get(customer__code=customer_code, price_code=price_code)
            except CustomerPriceCatalog.DoesNotExist:
                # new entry - create new object
                obj = CustomerPriceCatalog()
            
            price_catalog_object = PriceCatalog.objects.filter(code=price_code).first()
            customer_object = Parties.objects.filter(code=customer_code).first()
            obj.customer = customer_object
            obj.price_catalog = price_catalog_object
            obj.price_code = price_code
            obj.gst_included = True if (  idx < len(gst_vals)  and gst_vals[idx] == "on" ) else False
            obj.colour_extra_price = float(colour_vals[idx] or 0)
            obj.small_mesh_size_extra_price = float(mesh_vals[idx] or 0)
            obj.remark = remark_vals[idx]
            obj.save()

            # reset global cache    
            reset_global_dict()

        return redirect("customer_price_catalog")

    # if the remark is empty assign the "-" value. 
    for c in catalogs:
        if not c.remark or c.remark.strip() == "":
            c.remark = "-"
        #TODO: final usage of price catalog - below code introduced for a hot fix. 
        # need to remove. and customer_price_catalog.html file to be modified.     
        c.price_catalog  = get_price_catalog_object_from_price_code(c.price_code)

    # UNIQUE FILTER LISTS
    unique_customers = list({str(c.customer) for c in catalogs})
    #unique_item_code_customer = list() #TODO list({str(c.price_catalog) for c in catalogs})
    unique_item_code_customer = []
    for c in catalogs:
        price_catalog_object =  get_price_catalog_object_from_price_code(c.price_code)
        unique_item_code_customer.append(str(price_catalog_object))

    unique_gst_included = list({str(c.gst_included) for c in catalogs})
    unique_remarks = list({str(c.remark) for c in catalogs})

    return render(request, "marania_invoice_app/customer_price_catalog.html", {
        "customers": customers,
        "price_catalogs": price_catalogs,
        "catalogs": catalogs,
        "unique_customers": unique_customers,
        "unique_item_code_customer": unique_item_code_customer,
        "unique_gst_included": unique_gst_included,
        "unique_remarks": unique_remarks,
    })

def load_customer_price_catalog(request, id):
    catalog = CustomerPriceCatalog.objects.get(id=id)
    #price_code = get_first_part(str(catalog.price_catalog))
    price_catalog_object = PriceCatalog.objects.filter(code=catalog.price_code).first()

    data = {
        "customer": catalog.customer.code,
        "price_catalog": price_catalog_object.code, 
        "gst_included": catalog.gst_included,
        "colour_extra_price": catalog.colour_extra_price,
        "small_mesh_size_extra_price": catalog.small_mesh_size_extra_price,
        "remark": catalog.remark
    }
    return JsonResponse(data)

@login_required
def product_master(request):
    products = Product.objects.select_related("material").all()
    materials = Materials.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")

        codes = request.POST.getlist("code")
        names = request.POST.getlist("name")
        display_names = request.POST.getlist("display_name")
        hsn_codes = request.POST.getlist("hsn")
        material_ids = request.POST.getlist("material")   # ✅ NEW
        cgsts = request.POST.getlist("cgst")
        sgsts = request.POST.getlist("sgst")
        igsts = request.POST.getlist("igst")
        descriptions = request.POST.getlist("description")

        for idx in range(len(codes)):
            code = codes[idx].strip()
            name = names[idx].strip()

            if not code or not name:
                continue

            if action == "delete":
                Product.objects.filter(code=code).delete()
                continue

            try:
                obj = Product.objects.get(code=code)
            except Product.DoesNotExist:
                obj = Product()

            obj.code = code
            obj.name = name
            obj.display_name = display_names[idx]
            obj.hsn = hsn_codes[idx]
            obj.cgst = cgsts[idx] or 0
            obj.sgst = sgsts[idx] or 0
            obj.igst = igsts[idx] or 0
            obj.description = descriptions[idx]

            # ✅ MATERIAL SAVE
            if material_ids[idx]:
                obj.material = Materials.objects.get(id=material_ids[idx])

            obj.save()
            # reset the cache
            reset_global_dict()

        return redirect("product_master")

    unique_codes = sorted({p.code for p in products})
    unique_names = sorted({p.name for p in products})
    unique_hsn = sorted({p.hsn or "-" for p in products})
    unique_materials = sorted({p.material.name for p in products if p.material})

    return render(request, "marania_invoice_app/product_master.html", {
        "products": products,
        "materials": materials,              # ✅ NEW
        "unique_codes": unique_codes,
        "unique_names": unique_names,
        "unique_hsn": unique_hsn,
        "unique_materials": unique_materials # ✅ NEW
    })

def load_product(request, id):
    p = Product.objects.get(id=id)
    material_id = ""
    try:
        material_code = get_first_part(str(p.material))
        material = Materials.objects.filter(code=material_code).first()
        material_id =  material.id
    except Materials.DoesNotExist:
        material_id = None

    return JsonResponse({
        "code": p.code,
        "name": p.name,
        "display_name": p.display_name,
        "hsn": p.hsn,
        "material": material_id,
        "cgst": str(p.cgst),
        "sgst": str(p.sgst),
        "igst": str(p.igst),
        "description": p.description,
    })


def customer_price_dictionary_view(request):
    price_dict = get_customer_price_dictionary()

    rows = []

    for customer_code, products in price_dict.items():
        for product_code, sizes in products.items():
            for size_range, details in sizes.items():
                rows.append({
                    "customer_code": customer_code,
                    "customer_name": details.get("customer_name"),
                     "customer_group": details.get("customer_group"),
                    "product": product_code,
                    "size_range": size_range,
                    "price": details.get("price"),
                    "price_code": details.get("price_code"),
                    "sequence_id": details.get("sequence_id"),
                    # "customer_group": details.get("customer_group"),
                    "colour_extra_price": details.get("colour_extra_price"),
                    "small_mesh_size_extra_price": details.get("small_mesh_size_extra_price"),
                    "gst_included": details.get("gst_included"),
                })

    return render(
        request,
        "marania_invoice_app/view_customer_price_dictionary.html",
        {"rows": rows}
    )

def customer_price_dictionary_view_invoice(request):
    price_dict = get_customer_price_dictionary()

    rows = []

    for customer_code, products in price_dict.items():
        for product_code, sizes in products.items():
            for size_range, details in sizes.items():
                rows.append({
                    "customer_code": customer_code,
                    "customer_name": details.get("customer_name"),
                     "customer_group": details.get("customer_group"),
                    "product": product_code,
                    "size_range": size_range,
                    "price": details.get("price"),
                    "price_code": details.get("price_code"),
                    "sequence_id": details.get("sequence_id"),
                    # "customer_group": details.get("customer_group"),
                    "colour_extra_price": details.get("colour_extra_price"),
                    "small_mesh_size_extra_price": details.get("small_mesh_size_extra_price"),
                    "gst_included": details.get("gst_included"),
                })

    return render(
        request,
        "marania_invoice_app/customer_price_dictionary.html",
        {"rows": rows}
    )


def materials_view(request):

    if request.method == "POST":
        action = request.POST.get("action")

        # SAVE / UPDATE
        if action == "save":
            rows = zip(
                request.POST.getlist("code"),
                request.POST.getlist("name"),
                request.POST.getlist("displayname"),
                request.POST.getlist("price"),
                request.POST.getlist("gst"),
                request.POST.getlist("supplier"),
            )

            for code, name, displayname, price, gst, supplier in rows:
                if not code:
                    continue
                Materials.objects.update_or_create(
                    code=code,
                    defaults={
                        "name": name,
                        "displayname": displayname,
                        "price": price or 0,
                        "gst": gst or None,
                        "supplier_id": supplier or None,
                    }
                )

        # DELETE
        elif action == "delete":
            codes = request.POST.getlist("code")

            for code in codes:
                if code:
                    Materials.objects.filter(code=code).delete()

    context = {
        "materials": Materials.objects.select_related("supplier"),
        "suppliers": Parties.objects.filter(
            roles__role__iexact="supplier"
        ).distinct(),
    }

    return render(request, "marania_invoice_app/materials.html", context)


def load_material(request, pk):
    m = Materials.objects.get(pk=pk)
    return JsonResponse({
        "code": m.code,
        "name": m.name,
        "displayname": m.displayname,
        "price": m.price,
        "gst": m.gst,
        "supplier": m.supplier_id,
    })



def _import_rows_into_model(model, rows, source_format="json"):
    """Import parsed rows (list of dicts) into model preserving IDs, FKs and M2M."""
    from django.utils.dateparse import parse_date, parse_datetime
    fk_fields = {}
    date_fields = set()
    datetime_fields = set()
    decimal_fields = set()
    boolean_fields = set()
    integer_fields = set()
    json_fields = set()
    timestamp_fields = {"created_at", "updated_at"}
    field_by_name = {f.name: f for f in model._meta.fields}
    m2m_fields = {mf.name: mf for mf in model._meta.many_to_many}

    for field in model._meta.fields:
        if isinstance(field, ForeignKey):
            fk_fields[field.name] = field
        elif isinstance(field, models.JSONField):
            json_fields.add(field.name)
        elif isinstance(field, models.DateTimeField):
            datetime_fields.add(field.name)
        elif isinstance(field, models.DateField):
            date_fields.add(field.name)
        elif isinstance(field, models.DecimalField):
            decimal_fields.add(field.name)
        elif isinstance(field, models.BooleanField):
            boolean_fields.add(field.name)
        elif isinstance(field, (models.IntegerField, models.AutoField)):
            integer_fields.add(field.name)

    model.objects.all().delete()

    for raw_row in rows:
        row = dict(raw_row)
        m2m_payloads = {}
        for mf_name in list(row.keys()):
            k = mf_name.strip() if isinstance(mf_name, str) else mf_name
            if k in m2m_fields:
                m2m_payloads[k] = row.pop(mf_name)
        clean = {}
        timestamp_values = {}
        skip_record = False

        for raw_key, value in row.items():
            key = raw_key.strip() if isinstance(raw_key, str) else raw_key
            if key not in field_by_name:
                continue
            field_obj = field_by_name[key]

            if field_obj.primary_key and value in ("", None):
                continue

            # Timestamp fields (auto_now/auto_now_add) restored after create
            if key in timestamp_fields:
                if value not in ("", None):
                    try:
                        _ts_val = value.strip() if isinstance(value, str) else value
                        val = _ts_val if not isinstance(_ts_val, str) else (parse_datetime(_ts_val) or parse_datetime(_ts_val.replace(" ", "T")))
                    except Exception:
                        val = None
                    if val is not None:
                        timestamp_values[key] = val
                continue

            if value is None:
                if field_obj.null:
                    clean[key] = None
                elif isinstance(field_obj, (models.CharField, models.TextField)):
                    clean[key] = ''
                elif field_obj.has_default():
                    continue
                else:
                    clean[key] = None
                continue

            if isinstance(value, str) and value == "":
                if isinstance(field_obj, (models.CharField, models.TextField)):
                    clean[key] = ''
                    continue
                if field_obj.null:
                    clean[key] = None
                    continue
                if field_obj.has_default():
                    continue

            if key in json_fields:
                clean[key] = coerce_json_field_value(value, field_obj, source_format)
                continue

            if key in fk_fields:
                fk = fk_fields[key]
                rel_model = fk.remote_field.model
                rel_field = fk_lookup_field(fk)
                lookup_value = value.strip() if isinstance(value, str) else value
                rel_obj = None
                try:
                    rel_obj = rel_model.objects.filter(**{rel_field: lookup_value}).first()
                except (ValueError, TypeError):
                    rel_obj = None
                if rel_obj is None and isinstance(lookup_value, str) and lookup_value:
                    # Legacy exports may contain "CODE - NAME" for party FKs
                    if "-" in lookup_value:
                        try:
                            rel_obj = rel_model.objects.filter(**{rel_field: lookup_value.split("-", 1)[0].strip()}).first()
                        except (ValueError, TypeError):
                            rel_obj = None
                    # OrderSpecification legacy CSV may contain order_number
                    if rel_obj is None and model.__name__ == "OrderSpecification" and key == "order":
                        try:
                            rel_obj = rel_model.objects.filter(order_number=lookup_value).first()
                        except Exception:
                            rel_obj = None
                if rel_obj is not None:
                    clean[key] = rel_obj
                elif fk.null:
                    clean[key] = None
                else:
                    skip_record = True
                    break
                continue

            if key in boolean_fields:
                if isinstance(value, bool):
                    clean[key] = value
                else:
                    clean[key] = str(value).strip().upper() in ("TRUE", "1", "YES")
                continue

            if key in date_fields:
                if isinstance(value, str):
                    _dv = value.strip()
                    parsed = parse_date(_dv[:10]) if "-" in _dv else None
                    if not parsed and "/" in _dv:
                        try:
                            parsed = datetime.strptime(_dv, "%m/%d/%Y").date()
                        except ValueError:
                            parsed = None
                    clean[key] = parsed
                else:
                    clean[key] = value
                continue

            if key in datetime_fields:
                if isinstance(value, str):
                    _dtv = value.strip()
                    parsed = parse_datetime(_dtv) or parse_datetime(_dtv.replace(" ", "T"))
                    if parsed is None:
                        d = parse_date(_dtv[:10]) if "-" in _dtv else None
                        if d:
                            parsed = datetime.combine(d, datetime.min.time())
                    clean[key] = parsed
                else:
                    clean[key] = value
                continue

            if key in decimal_fields:
                try:
                    clean[key] = Decimal(str(value))
                except (ValueError, TypeError, decimal.InvalidOperation):
                    clean[key] = Decimal('0')
                continue

            if key in integer_fields:
                try:
                    clean[key] = int(value)
                except (ValueError, TypeError):
                    clean[key] = 0
                continue

            clean[key] = value

        if skip_record:
            continue

        created_obj = model.objects.create(**clean)
        if timestamp_values:
            model.objects.filter(pk=created_obj.pk).update(**timestamp_values)

        for mf_name, raw_vals in m2m_payloads.items():
            if raw_vals in (None, "", []):
                continue
            vals = raw_vals
            if isinstance(vals, str):
                try:
                    vals = json.loads(vals)
                except Exception:
                    vals = [v.strip() for v in vals.split(",") if v.strip()]
            if not isinstance(vals, (list, tuple)):
                vals = [vals]
            if not vals:
                continue
            mf = m2m_fields[mf_name]
            rel_model = mf.remote_field.model
            rel_pk = rel_model._meta.pk.name
            rel_objs = list(rel_model.objects.filter(**{rel_pk + "__in": vals}))
            if rel_objs:
                getattr(created_obj, mf_name).set(rel_objs)

    # Reset DB sequences after restored explicit PKs
    try:
        from django.core.management.color import no_style
        from django.db import connection as _conn
        _sql = _conn.ops.sequence_reset_sql(no_style(), [model])
        if _sql:
            with _conn.cursor() as _cur:
                for _stmt in _sql:
                    _cur.execute(_stmt)
    except Exception:
        pass


def _decode_upload(file):
    raw = file.read()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("Unable to decode CSV file")


@transaction.atomic
def import_data_no_unique_key(model_name, file_type, file):
    model = MODEL_REGISTRY[model_name]
    if file_type == "csv":
        reader = csv.DictReader(io.StringIO(_decode_upload(file)))
        rows = list(reader)
    elif file_type == "json":
        rows = json.load(file)
    else:
        raise ValueError("Unsupported file type")
    _import_rows_into_model(model, rows, source_format=file_type)


@transaction.atomic
def import_data(model_name, file_type, file):
    model = MODEL_REGISTRY[model_name]
    if file_type == "csv":
        reader = csv.DictReader(io.StringIO(_decode_upload(file)))
        rows = list(reader)
    elif file_type == "json":
        rows = json.load(file)
    else:
        raise ValueError("Unsupported file type")
    _import_rows_into_model(model, rows, source_format=file_type)


def export_view(request):
    if request.method == "POST":
        return export_data(
            request.POST["model"],
            request.POST["file_type"]
        )

    return render(request, "marania_invoice_app/export.html", {
        "models": MODEL_REGISTRY.keys()
    })


def import_view(request):
    if request.method == "POST":
        UNIQUE_KEY = UNIQUE_KEY_MODEL[request.POST["model"]]
    
        if UNIQUE_KEY == "":
            import_data_no_unique_key(request.POST["model"], request.POST["file_type"], request.FILES["file"])
        else:
            import_data(request.POST["model"], request.POST["file_type"], request.FILES["file"])

    return render(request, "marania_invoice_app/import.html", {
        "models": MODEL_REGISTRY.keys()
    })



@login_required
def backup_import_all(request):
    """
    Import all data from uploaded ZIP file containing per-table JSON or CSV files.
    Respects FK dependencies via IMPORT_ORDER and resolves FK references.
    """
    if request.method == "POST" and request.FILES.get("backup_zip"):
        backup_file = request.FILES["backup_zip"]

        import uuid as _uuid
        _uid = _uuid.uuid4().hex
        # Save uploaded ZIP to temporary location
        temp_zip_path = os.path.join(settings.MEDIA_ROOT, f"temp_import_{_uid}.zip")
        with open(temp_zip_path, "wb") as f:
            for chunk in backup_file.chunks():
                f.write(chunk)

        temp_extract_path = os.path.join(settings.MEDIA_ROOT, f"temp_import_{_uid}")
        os.makedirs(temp_extract_path, exist_ok=True)

        # Extract ZIP
        with ZipFile(temp_zip_path, "r") as zip_ref:
            zip_ref.extractall(temp_extract_path)

        # Build a map of model_name -> file_path from extracted files
        file_map = {}
        for file_name in os.listdir(temp_extract_path):
            model_name, ext = os.path.splitext(file_name)
            if ext.lower() in (".json", ".csv"):
                file_map[model_name] = os.path.join(temp_extract_path, file_name)

        # Auto-detect import order: use IMPORT_ORDER for known models, append unknowns at end
        from .serializers import IMPORT_ORDER, MODEL_REGISTRY
        ordered_models = []
        for name in IMPORT_ORDER:
            if name in file_map:
                ordered_models.append(name)
        # Append any models in file_map not in IMPORT_ORDER (unknown/new models)
        for name in file_map:
            if name not in ordered_models:
                ordered_models.append(name)

        imported_count = 0
        skipped_count = 0
        errors = []

        for model_name in ordered_models:
            if model_name not in file_map:
                continue
            file_path = file_map[model_name]

            try:
                model = apps.get_model('marania_invoice_app', model_name)
            except LookupError:
                skipped_count += 1
                continue

            ext = os.path.splitext(file_path)[1].lower()
            source_format = "csv" if ext == ".csv" else "json"

            try:
                with transaction.atomic():
                    # Read all rows first
                    if ext == ".json":
                        with open(file_path, "r", encoding="utf-8") as f:
                            rows = json.load(f)
                    elif ext == ".csv":
                        with open(file_path, "r", encoding="utf-8") as f:
                            reader = csv.DictReader(f)
                            rows = list(reader)
                    else:
                        continue

                    # Skip empty files (but still clear existing data)
                    if not rows:
                        model.objects.all().delete()
                        imported_count += 1
                        continue

                    # Get model field info for FK resolution and type conversion
                    from django.utils.dateparse import parse_date, parse_datetime
                    fk_fields = {}
                    date_fields = set()
                    datetime_fields = set()
                    decimal_fields = set()
                    boolean_fields = set()
                    integer_fields = set()
                    json_fields = set()
                    timestamp_fields = {"created_at", "updated_at"}
                    field_by_name = {f.name: f for f in model._meta.fields}
                    m2m_fields = {mf.name: mf for mf in model._meta.many_to_many}

                    for field in model._meta.fields:
                        if isinstance(field, ForeignKey):
                            fk_fields[field.name] = field
                        elif isinstance(field, models.JSONField):
                            json_fields.add(field.name)
                        elif isinstance(field, models.DateTimeField):
                            datetime_fields.add(field.name)
                        elif isinstance(field, models.DateField):
                            date_fields.add(field.name)
                        elif isinstance(field, models.DecimalField):
                            decimal_fields.add(field.name)
                        elif isinstance(field, models.BooleanField):
                            boolean_fields.add(field.name)
                        elif isinstance(field, (models.IntegerField, models.AutoField)):
                            integer_fields.add(field.name)

                    # Clear existing data
                    model.objects.all().delete()

                    for raw_row in rows:
                        row = dict(raw_row)
                        m2m_payloads = {}
                        for mf_name in list(row.keys()):
                            k = mf_name.strip() if isinstance(mf_name, str) else mf_name
                            if k in m2m_fields:
                                m2m_payloads[k] = row.pop(mf_name)
                        clean = {}
                        timestamp_values = {}
                        skip_record = False
                        for key, value in row.items():
                            key = key.strip() if isinstance(key, str) else key
                            if key not in field_by_name:
                                continue

                            field_obj = field_by_name[key]

                            # Auto PK omitted/blank -> let DB generate it
                            if field_obj.primary_key and value in ("", None):
                                continue

                            # Preserve empty strings for text fields; use None only for nullable fields
                            if value is None:
                                if field_obj.null:
                                    clean[key] = None
                                elif isinstance(field_obj, (models.CharField, models.TextField)):
                                    clean[key] = ''
                                elif field_obj.has_default():
                                    continue
                                else:
                                    clean[key] = None
                                continue
                            if isinstance(value, str) and value == "":
                                if isinstance(field_obj, (models.CharField, models.TextField)):
                                    clean[key] = ''
                                    continue
                                if field_obj.null:
                                    clean[key] = None
                                    continue
                                if field_obj.has_default():
                                    continue

                            if key in json_fields:
                                clean[key] = coerce_json_field_value(value, field_obj, source_format)
                                continue

                            # Timestamp fields (auto_now/auto_now_add) -> restore via update after create
                            if key in timestamp_fields:
                                try:
                                    val = value if not isinstance(value, str) else (parse_datetime(value) or parse_datetime(value.replace(" ", "T")))
                                except Exception:
                                    val = None
                                if val is not None:
                                    timestamp_values[key] = val
                                continue

                            # FK resolution
                            if key in fk_fields:
                                fk = fk_fields[key]
                                rel_model = fk.remote_field.model
                                rel_field = fk_lookup_field(fk)
                                field_nullable = fk.null

                                # Skip FK fields that reference models not in our app (e.g., auth.User)
                                try:
                                    apps.get_model(rel_model._meta.app_label, rel_model.__name__)
                                except LookupError:
                                    if field_nullable:
                                        clean[key] = None
                                    else:
                                        skip_record = True
                                    continue

                                lookup_value = value
                                if isinstance(lookup_value, str):
                                    lookup_value = lookup_value.strip()
                                try:
                                    rel_obj = rel_model.objects.filter(**{rel_field: lookup_value}).first()
                                except (ValueError, TypeError):
                                    rel_obj = None
                                if rel_obj is not None:
                                    clean[key] = rel_obj
                                elif field_nullable:
                                    clean[key] = None
                                else:
                                    skip_record = True
                                if skip_record:
                                    break
                                continue

                            # Date conversion
                            if key in date_fields and isinstance(value, str) and value:
                                parsed = parse_date(value[:10]) if "-" in value else None
                                if not parsed and "/" in value:
                                    try:
                                        parsed = datetime.strptime(value, "%m/%d/%Y").date()
                                    except ValueError:
                                        parsed = None
                                clean[key] = parsed
                                continue

                            if key in datetime_fields and isinstance(value, str) and value:
                                parsed = parse_datetime(value)
                                if parsed is None:
                                    try:
                                        parsed = parse_datetime(value.replace(" ", "T"))
                                    except Exception:
                                        parsed = None
                                clean[key] = parsed
                                continue

                            # Decimal conversion
                            if key in decimal_fields:
                                try:
                                    clean[key] = Decimal(str(value))
                                except (ValueError, TypeError, decimal.InvalidOperation):
                                    clean[key] = Decimal('0')
                                continue

                            # Boolean conversion
                            if key in boolean_fields:
                                clean[key] = str(value).upper() in ("TRUE", "1", "YES", "True")
                                continue

                            # Integer conversion
                            if key in integer_fields:
                                try:
                                    clean[key] = int(value)
                                except (ValueError, TypeError):
                                    clean[key] = 0
                                continue

                            # String/other fields - keep as-is
                            clean[key] = value

                        # Skip record if required FK couldn't be resolved
                        if skip_record:
                            continue

                        created_obj = model.objects.create(**clean)
                        if timestamp_values:
                            model.objects.filter(pk=created_obj.pk).update(**timestamp_values)

                        # Restore M2M links
                        for mf_name, raw_vals in m2m_payloads.items():
                            if raw_vals in (None, "", []):
                                continue
                            vals = raw_vals
                            if isinstance(vals, str):
                                try:
                                    vals = json.loads(vals)
                                except Exception:
                                    vals = [v.strip() for v in vals.split(",") if v.strip()]
                            if not isinstance(vals, (list, tuple)):
                                vals = [vals]
                            if not vals:
                                continue
                            mf = m2m_fields[mf_name]
                            rel_model = mf.remote_field.model
                            rel_pk = rel_model._meta.pk.name
                            related_objs = list(rel_model.objects.filter(**{rel_pk + "__in": vals}))
                            if related_objs:
                                getattr(created_obj, mf_name).set(related_objs)

                    # Reset DB sequences so future inserts continue after restored IDs
                    try:
                        from django.core.management.color import no_style
                        from django.db import connection as _conn
                        _sql = _conn.ops.sequence_reset_sql(no_style(), [model])
                        if _sql:
                            with _conn.cursor() as _cur:
                                for _stmt in _sql:
                                    _cur.execute(_stmt)
                    except Exception:
                        pass

                    imported_count += 1

            except Exception as e:
                errors.append(f"{model_name}: {str(e)}")

        # Cleanup
        try:
            os.remove(temp_zip_path)
        except OSError:
            pass
        for root, dirs, files in os.walk(temp_extract_path, topdown=False):
            for file in files:
                try:
                    os.remove(os.path.join(root, file))
                except OSError:
                    pass
            for dir in dirs:
                try:
                    os.rmdir(dir)
                except OSError:
                    pass
        try:
            os.rmdir(temp_extract_path)
        except OSError:
            pass

        # Reclaim database space after bulk delete+insert
        try:
            from django.db import connection
            with connection.cursor() as cursor:
                cursor.execute("VACUUM")
        except Exception:
            pass  # VACUUM may not be supported in all DB backends

        if errors:
            error_msg = f"Imported {imported_count} models. Errors: {'; '.join(errors[:5])}"
            if len(errors) > 5:
                error_msg += f" ... and {len(errors) - 5} more"
            messages.warning(request, error_msg)
        else:
            messages.success(request, f"Import All completed successfully. {imported_count} models imported. Database space reclaimed.")

        return redirect('dashboard')

    return render(request, 'marania_invoice_app/backup_import_all.html')


def _serialize_model_rows_for_backup(model):
    """Return (rows, fields, m2m_fields) in the portable backup format."""
    fk_fields = {}
    for field in model._meta.fields:
        if isinstance(field, ForeignKey) and field.remote_field:
            fk_fields[field.name] = (field.remote_field.model, fk_lookup_field(field))
    m2m_fields = list(model._meta.many_to_many)
    fields = [f.name for f in model._meta.fields]
    rows = []
    for obj in model.objects.all():
        row = {}
        for f_name in fields:
            if f_name in fk_fields:
                raw_value = getattr(obj, f_name + '_id', None)
                if raw_value is None:
                    row[f_name] = None
                    continue
                rel_model, rel_field_name = fk_fields[f_name]
                try:
                    if rel_field_name == rel_model._meta.pk.name:
                        row[f_name] = raw_value
                    else:
                        related_obj = rel_model.objects.get(pk=raw_value)
                        row[f_name] = getattr(related_obj, rel_field_name, raw_value)
                except Exception:
                    row[f_name] = raw_value
            else:
                row[f_name] = getattr(obj, f_name)
        for m2m in m2m_fields:
            row[m2m.name] = m2m_export_values(obj, m2m)
        rows.append(row)
    return rows, fields, m2m_fields


def _build_full_backup_zip(export_format='json', backup_type=''):
    """Create a full JSON/CSV ZIP backup of all app models.

    Uses the configurable backup location and filename formats from
    BackupSettings. Returns (zip_filename, zip_path). Raises on any failure and
    removes any partial archive so callers can safely abort destructive actions.
    """
    export_format = (export_format or 'json').lower()
    if export_format not in ('json', 'csv'):
        export_format = 'json'

    from .auto_backup import (
        get_backup_settings,
        render_backup_filename,
        resolve_backup_location,
    )

    backup_cfg = get_backup_settings()
    backup_root = resolve_backup_location(backup_cfg)
    fmt_template = (
        backup_cfg.json_filename_format
        if export_format == 'json'
        else backup_cfg.csv_filename_format
    )
    base_name = render_backup_filename(
        fmt_template,
        export_format,
        backup_cfg.timestamp_format,
        backup_type=backup_type or '',
    )
    backup_folder_name = base_name
    suffix = 1
    while (
        os.path.exists(os.path.join(backup_root, backup_folder_name))
        or os.path.exists(os.path.join(backup_root, backup_folder_name + ".zip"))
    ):
        suffix += 1
        backup_folder_name = f"{base_name}_{suffix}"

    os.makedirs(backup_root, exist_ok=True)
    backup_folder_path = os.path.join(backup_root, backup_folder_name)
    zip_filename = f"{backup_folder_name}.zip"
    zip_path = os.path.join(backup_root, zip_filename)
    os.makedirs(backup_folder_path, exist_ok=True)

    try:
        # Export each model as a separate file
        for model in apps.get_app_config('marania_invoice_app').get_models():
            model_name = model.__name__
            filename = f"{model_name}.{export_format}"
            file_path = os.path.join(backup_folder_path, filename)
            rows, fields, m2m_fields = _serialize_model_rows_for_backup(model)

            if export_format == "json":
                with open(file_path, "w", encoding="utf-8") as f:
                    json.dump(rows, f, indent=2, default=str)
            elif export_format == "csv":
                with open(file_path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    headers = list(rows[0].keys()) if rows else (fields + [m.name for m in m2m_fields])
                    json_fields = {f.name for f in model._meta.fields if isinstance(f, models.JSONField)}
                    writer.writerow(headers)
                    for row in rows:
                        writer.writerow([
                            json.dumps(row[h]) if (
                                row[h] is not None and (h in json_fields or isinstance(row[h], (list, dict)))
                            ) else row[h]
                            for h in headers
                        ])

        # Create ZIP file
        with ZipFile(zip_path, "w") as zipf:
            for root, dirs, files in os.walk(backup_folder_path):
                for file in files:
                    zipf.write(os.path.join(root, file), arcname=file)

        # Verify the archive before treating the backup as successful
        if not os.path.exists(zip_path) or os.path.getsize(zip_path) <= 0:
            raise RuntimeError("Backup archive is empty.")
        with ZipFile(zip_path, "r") as zipf:
            bad_file = zipf.testzip()
            if bad_file is not None:
                raise RuntimeError(f"Backup archive verification failed at {bad_file}.")
            if not zipf.namelist():
                raise RuntimeError("Backup archive contains no files.")
        return zip_filename, zip_path
    except Exception:
        if os.path.exists(zip_path):
            try:
                os.remove(zip_path)
            except OSError:
                pass
        raise
    finally:
        # Cleanup the temporary folder after zipping/cleanup
        if os.path.isdir(backup_folder_path):
            for root, dirs, files in os.walk(backup_folder_path, topdown=False):
                for file in files:
                    try:
                        os.remove(os.path.join(root, file))
                    except OSError:
                        pass
                for dir in dirs:
                    try:
                        os.rmdir(os.path.join(root, dir))
                    except OSError:
                        pass
            try:
                os.rmdir(backup_folder_path)
            except OSError:
                pass


def backup_export_all(request):
    """
    Export all models in 'marania_invoice_app' as separate JSON or CSV files
    inside a timestamped folder, then compress to a ZIP for download.
    FK fields are exported as their target field values (e.g., code) for portability.
    """
    export_format = request.GET.get('format')

    if not export_format:
        # Initial page load, show HTML
        return render(request, 'marania_invoice_app/backup_export_all.html')

    export_format = export_format.lower()
    zip_filename, zip_path = _build_full_backup_zip(export_format, backup_type='export')

    # Serve ZIP as download
    with open(zip_path, "rb") as f:
        response = HttpResponse(f.read(), content_type="application/zip")
        response['Content-Disposition'] = f'attachment; filename="{zip_filename}"'
        return response


def _sqlite_file_stats():
    """Return SQLite database file size/page stats (or None for non-SQLite)."""
    from django.db import connection
    if connection.vendor != "sqlite":
        return None
    db_name = str(connection.settings_dict.get("NAME") or "")
    if not db_name or db_name == ":memory:":
        return None
    page_count = free_pages = page_size = 0
    try:
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA page_count")
            page_count = (cursor.fetchone() or [0])[0] or 0
            cursor.execute("PRAGMA freelist_count")
            free_pages = (cursor.fetchone() or [0])[0] or 0
            cursor.execute("PRAGMA page_size")
            page_size = (cursor.fetchone() or [0])[0] or 0
    except Exception:
        pass
    size = os.path.getsize(db_name) if os.path.exists(db_name) else 0
    return {
        "name": db_name,
        "size": size,
        "page_count": page_count,
        "free_pages": free_pages,
        "page_size": page_size,
    }


def _compact_sqlite_database():
    """Reclaim free SQLite pages left behind after bulk deletes (VACUUM)."""
    from django.db import connection
    if connection.vendor != "sqlite" or connection.in_atomic_block:
        return False
    try:
        with connection.cursor() as cursor:
            cursor.execute("VACUUM")
        return True
    except Exception:
        return False


@login_required
def backup_clean_all(request):
    from .auth_views import _admin_required
    if not _admin_required(request.user):
        return HttpResponseForbidden("You do not have permission to access this area.")

    if request.method == "POST":
        from .serializers import IMPORT_ORDER, MODEL_REGISTRY

        # Step 1: Confirm the administrator's current password.
        password = request.POST.get("password") or ""
        if not password:
            messages.error(request, "Please enter your password to confirm Clean All.")
            return redirect("backup_clean_all")
        if not request.user.check_password(password):
            messages.error(request, "Incorrect password. Clean All was not executed.")
            return redirect("backup_clean_all")

        # Step 2: Take full JSON and CSV backups first; abort if either fails.
        backup_files = []
        try:
            for _fmt in ("json", "csv"):
                _backup_filename, _backup_path = _build_full_backup_zip(_fmt, backup_type="clean_all")
                backup_files.append((_backup_filename, _backup_path))
            for _backup_filename, _backup_path in backup_files:
                if not os.path.exists(_backup_path) or os.path.getsize(_backup_path) <= 0:
                    raise RuntimeError(f"Backup file {_backup_filename} was not created correctly.")
        except Exception as exc:
            # Remove any backup created during this failed attempt
            for _backup_filename, _backup_path in backup_files:
                try:
                    if os.path.exists(_backup_path):
                        os.remove(_backup_path)
                except OSError:
                    pass
            messages.error(
                request,
                f"Clean All aborted because the full JSON/CSV backup failed ({exc}). No data was deleted.",
            )
            return redirect("backup_clean_all")
        backup_filenames = [fn for fn, _path in backup_files]

        # Record this successful pre-clean backup in the backup state.
        try:
            from django.utils import timezone as _tz
            from .models import BackupState as _BackupState

            _BackupState.objects.get_or_create(pk=1)
            _BackupState.objects.filter(pk=1).update(
                pending_changes=0,
                last_backup_at=_tz.now(),
                last_backup_filename=", ".join(backup_filenames),
                last_backup_by=request.user.get_username() if request.user.is_authenticated else "",
                last_backup_type="clean_all",
            )
        except Exception:
            pass

        # Preserve system/user configuration required for the application to
        # remain usable after cleaning business data.
        protected_models = {
            "ApplicationModule",
            "UserCategory",
            "UserProfile",
            "CompanySettings",
            "EwayBillConfig",
            "BackupState",
            "BackupSettings",
        }

        deleted_counts = {}
        try:
            with transaction.atomic():
                # Delete children before parents. IMPORT_ORDER is dependency
                # ordered, so reverse it; append any unlisted models first.
                actual_models = [
                    m.__name__ for m in apps.get_app_config("marania_invoice_app").get_models()
                ]
                delete_order = list(reversed(IMPORT_ORDER))
                for model_name in actual_models:
                    if model_name not in delete_order:
                        delete_order.insert(0, model_name)

                for model_name in delete_order:
                    if model_name in protected_models:
                        continue
                    model = MODEL_REGISTRY.get(model_name)
                    if model is None:
                        try:
                            model = apps.get_model("marania_invoice_app", model_name)
                        except LookupError:
                            continue
                    qs = model.objects.all()
                    count = qs.count()
                    if count:
                        qs.delete()
                        deleted_counts[model_name] = count
        except Exception as exc:
            messages.error(
                request,
                f"Clean All failed. No data was deleted ({exc}). "
                f"Backups are available as {', '.join(backup_filenames)}.",
            )
            return redirect("backup_clean_all")

        total_deleted = sum(deleted_counts.values())
        compacted = _compact_sqlite_database()
        messages.success(
            request,
            f"Full JSON and CSV backups saved as {', '.join(backup_filenames)}. "
            f"All business data cleaned successfully ({total_deleted} records deleted). "
            "User accounts/permissions, company settings, and E-Way Bill settings were preserved."
            + (" Database space reclaimed (VACUUM)." if compacted else ""),
        )
        return redirect("dashboard")

    return render(request, "marania_invoice_app/backup_clean_all.html")


@login_required
def compact_database(request):
    from .auth_views import _admin_required
    if not _admin_required(request.user):
        return HttpResponseForbidden("You do not have permission to access this area.")

    before = _sqlite_file_stats()
    compacted = False
    error_message = ""

    if before is None:
        error_message = "Database compaction is available only for SQLite databases."
        messages.error(request, error_message)
    else:
        compacted = _compact_sqlite_database()
        if compacted:
            messages.success(
                request,
                "SQLite database compacted successfully (VACUUM). No data was modified.",
            )
        else:
            error_message = "Database compaction could not run. It may be busy or inside an active transaction. Please try again."
            messages.error(request, error_message)

    after = _sqlite_file_stats()
    reclaimed = 0
    if before and after:
        reclaimed = max(0, int(before.get("size") or 0) - int(after.get("size") or 0))

    return render(request, "marania_invoice_app/compact_database.html", {
        "before": before,
        "after": after,
        "reclaimed": reclaimed,
        "compacted": compacted,
        "error_message": error_message,
    })


@login_required
def backup_now(request):
    """Manual Backup Now button from the dashboard."""
    if request.method == "POST":
        from .auto_backup import create_full_backup

        try:
            filenames = create_full_backup(user=request.user, backup_type="manual")
            messages.success(
                request,
                f"Backup completed successfully: {', '.join(filenames)}. "
                "Pending changes reset to 0.",
            )
        except Exception as exc:
            messages.error(request, f"Backup failed: {exc}. Pending changes were kept.")
    return redirect("dashboard")


@login_required
def backup_settings(request):
    """Configure backup location, filename formats, and auto-backup behavior."""
    from .auth_views import _admin_required
    if not _admin_required(request.user):
        return HttpResponseForbidden("You do not have permission to access this area.")

    from .auto_backup import (
        DEFAULT_BACKUP_LOCATION,
        DEFAULT_CSV_FILENAME_FORMAT,
        DEFAULT_JSON_FILENAME_FORMAT,
        DEFAULT_TIMESTAMP_FORMAT,
        get_backup_settings,
        render_backup_filename,
        resolve_backup_location,
        validate_filename_format,
    )

    cfg = get_backup_settings()

    if request.method == "POST":
        backup_location = (request.POST.get("backup_location") or "").strip() or DEFAULT_BACKUP_LOCATION
        json_fmt = (request.POST.get("json_filename_format") or "").strip()
        csv_fmt = (request.POST.get("csv_filename_format") or "").strip()
        ts_fmt = (request.POST.get("timestamp_format") or "").strip() or DEFAULT_TIMESTAMP_FORMAT
        auto_enabled = request.POST.get("auto_backup_enabled") == "1"
        logout_enabled = request.POST.get("logout_prompt_enabled") == "1"

        errors = []
        loc_path = backup_location if os.path.isabs(backup_location) else os.path.join(settings.BASE_DIR, backup_location)
        loc_path = os.path.abspath(loc_path)
        try:
            if os.path.exists(loc_path) and not os.path.isdir(loc_path):
                errors.append("Backup location exists but is not a folder.")
            else:
                os.makedirs(loc_path, exist_ok=True)
                if not os.access(loc_path, os.W_OK):
                    errors.append("Backup location is not writable.")
        except Exception as exc:
            errors.append(f"Backup location could not be created or accessed: {exc}")

        _, err_json = validate_filename_format(json_fmt, "json", ts_fmt)
        if err_json:
            errors.append(err_json)
        _, err_csv = validate_filename_format(csv_fmt, "csv", ts_fmt)
        if err_csv:
            errors.append(err_csv)

        if errors:
            messages.error(request, " ".join(errors))
            # Keep entered values visible in the form
            cfg.backup_location = backup_location
            cfg.json_filename_format = json_fmt
            cfg.csv_filename_format = csv_fmt
            cfg.timestamp_format = ts_fmt
            cfg.auto_backup_enabled = auto_enabled
            cfg.logout_prompt_enabled = logout_enabled
        else:
            cfg.backup_location = backup_location
            cfg.json_filename_format = json_fmt
            cfg.csv_filename_format = csv_fmt
            cfg.timestamp_format = ts_fmt
            cfg.auto_backup_enabled = auto_enabled
            cfg.logout_prompt_enabled = logout_enabled
            cfg.updated_by = request.user.get_username() if request.user.is_authenticated else ""
            cfg.save()
            messages.success(request, "Backup settings saved successfully.")
            return redirect("backup_settings")

    try:
        resolved_location = resolve_backup_location(cfg)
    except Exception:
        resolved_location = ""
    try:
        json_preview = render_backup_filename(cfg.json_filename_format, "json", cfg.timestamp_format) + ".zip"
    except Exception:
        json_preview = ""
    try:
        csv_preview = render_backup_filename(cfg.csv_filename_format, "csv", cfg.timestamp_format) + ".zip"
    except Exception:
        csv_preview = ""

    return render(request, "marania_invoice_app/backup_settings.html", {
        "backup_cfg": cfg,
        "resolved_location": resolved_location,
        "json_preview": json_preview,
        "csv_preview": csv_preview,
        "default_location": DEFAULT_BACKUP_LOCATION,
        "default_json_format": DEFAULT_JSON_FILENAME_FORMAT,
        "default_csv_format": DEFAULT_CSV_FILENAME_FORMAT,
        "default_timestamp_format": DEFAULT_TIMESTAMP_FORMAT,
    })


def _get_latest_backup_info():
    """Find the newest valid backup ZIP in the configured backup location."""
    from .auto_backup import get_backup_settings, resolve_backup_location

    cfg = get_backup_settings()
    backup_root = resolve_backup_location(cfg)
    entries = []
    if os.path.isdir(backup_root):
        for filename in os.listdir(backup_root):
            if not filename.lower().endswith(".zip"):
                continue
            path = os.path.join(backup_root, filename)
            if not os.path.isfile(path):
                continue
            try:
                with ZipFile(path, "r") as zf:
                    names = zf.namelist()
                if any(n.endswith(".json") for n in names):
                    fmt = "json"
                elif any(n.endswith(".csv") for n in names):
                    fmt = "csv"
                else:
                    continue
                mtime_ts = os.path.getmtime(path)
                entries.append({
                    "filename": filename,
                    "path": path,
                    "format": fmt,
                    "mtime_ts": mtime_ts,
                    "mtime_display": datetime.fromtimestamp(mtime_ts).strftime("%Y-%m-%d %H:%M:%S"),
                })
            except Exception:
                continue
    if not entries:
        return None, []
    entries.sort(key=lambda e: e["mtime_ts"], reverse=True)
    newest = entries[0]
    primary = newest
    # Prefer the lossless JSON file when it belongs to the same backup pair.
    if newest["format"] != "json":
        for entry in entries:
            if entry["format"] == "json" and abs(entry["mtime_ts"] - newest["mtime_ts"]) <= 5:
                primary = entry
                break
    return primary, entries


def _get_sync_status():
    """Detect which of the three sync scenarios applies."""
    from .auto_backup import get_backup_state

    state = get_backup_state()
    primary, all_backups = _get_latest_backup_info()
    app_changed = bool(state.pending_changes and state.pending_changes > 0)
    backup_newer = False
    if primary:
        if state.last_backup_at is None:
            backup_newer = True
        else:
            try:
                backup_newer = primary["mtime_ts"] > state.last_backup_at.timestamp() + 1.0
            except Exception:
                backup_newer = True

    if not primary:
        scenario = 1
        scenario_key = "app_newer"
    elif app_changed and backup_newer:
        scenario = 3
        scenario_key = "conflict"
    elif app_changed:
        scenario = 1
        scenario_key = "app_newer"
    elif backup_newer:
        scenario = 2
        scenario_key = "backup_newer"
    else:
        scenario = 0
        scenario_key = "in_sync"

    return {
        "state": state,
        "pending_changes": state.pending_changes,
        "last_backup_at": state.last_backup_at,
        "last_backup_filename": state.last_backup_filename,
        "pending": app_changed,
        "backup_newer": backup_newer,
        "latest_backup": primary,
        "all_backups_count": len(all_backups),
        "scenario": scenario,
        "scenario_key": scenario_key,
    }


def _norm_compare_value(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, sort_keys=True, default=str)
    if isinstance(value, bool):
        return "True" if value else "False"
    return str(value).replace("\r\n", "\n").replace("\r", "\n")


def _compare_current_app_to_backup(zip_path):
    """Compare current application rows against a backup ZIP without modifying either."""
    skip_models = {"BackupState", "BackupSettings"}
    results = []
    with ZipFile(zip_path, "r") as zf:
        names_by_model = {}
        for name in zf.namelist():
            base, ext = os.path.splitext(name)
            if ext.lower() in (".json", ".csv"):
                names_by_model[base] = (name, ext.lower())

        for model in apps.get_app_config("marania_invoice_app").get_models():
            model_name = model.__name__
            if model_name in skip_models or model_name not in names_by_model:
                continue
            entry_name, ext = names_by_model[model_name]
            raw = zf.read(entry_name).decode("utf-8", errors="replace")
            try:
                if ext == ".json":
                    backup_rows = json.loads(raw)
                else:
                    backup_rows = list(csv.DictReader(io.StringIO(raw)))
            except Exception:
                continue
            if not isinstance(backup_rows, list):
                continue
            try:
                current_rows, _fields, _m2m = _serialize_model_rows_for_backup(model)
            except Exception:
                continue
            pk_name = model._meta.pk.name
            backup_map = {_norm_compare_value(r.get(pk_name)): r for r in backup_rows if isinstance(r, dict)}
            current_map = {_norm_compare_value(r.get(pk_name)): r for r in current_rows}

            added_keys = [k for k in current_map if k not in backup_map]
            deleted_keys = [k for k in backup_map if k not in current_map]
            modified_keys = []
            ignore_fields = {"created_at", "updated_at"}
            for key in set(current_map) & set(backup_map):
                c_row = current_map[key]
                b_row = backup_map[key]
                all_fields = set(c_row.keys()) | set(b_row.keys())
                changed = False
                for field_name in all_fields:
                    if field_name in ignore_fields:
                        continue
                    if _norm_compare_value(c_row.get(field_name)) != _norm_compare_value(b_row.get(field_name)):
                        changed = True
                        break
                if changed:
                    modified_keys.append(key)

            if added_keys or deleted_keys or modified_keys:
                samples = []
                if added_keys:
                    samples.append("Added: " + ", ".join(str(k) for k in added_keys[:3]))
                if deleted_keys:
                    samples.append("Deleted: " + ", ".join(str(k) for k in deleted_keys[:3]))
                if modified_keys:
                    samples.append("Changed: " + ", ".join(str(k) for k in modified_keys[:3]))
                results.append({
                    "model": model_name,
                    "app_rows": len(current_rows),
                    "backup_rows": len(backup_rows),
                    "added": len(added_keys),
                    "deleted": len(deleted_keys),
                    "modified": len(modified_keys),
                    "samples": "; ".join(samples),
                })
    results.sort(key=lambda r: (-(r["added"] + r["deleted"] + r["modified"]), r["model"]))
    return results


def _restore_backup_zip_for_sync(zip_path):
    """Restore a backup ZIP into the app while preserving backup bookkeeping models."""
    from .serializers import IMPORT_ORDER

    imported_count = 0
    errors = []
    try:
        with transaction.atomic():
            with ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                file_map = {}
                for name in names:
                    base, ext = os.path.splitext(name)
                    if ext.lower() in (".json", ".csv"):
                        file_map[base] = (name, ext.lower())

                for model_name in IMPORT_ORDER:
                    if model_name in ("BackupState", "BackupSettings"):
                        continue
                    if model_name not in file_map:
                        continue
                    try:
                        model = apps.get_model("marania_invoice_app", model_name)
                    except LookupError:
                        continue
                    entry_name, ext = file_map[model_name]
                    raw = zf.read(entry_name).decode("utf-8", errors="replace")
                    if ext == ".json":
                        rows = json.loads(raw)
                        source_format = "json"
                    else:
                        rows = list(csv.DictReader(io.StringIO(raw)))
                        source_format = "csv"
                    if not rows:
                        model.objects.all().delete()
                    else:
                        _import_rows_into_model(model, rows, source_format=source_format)
                    imported_count += 1
    except Exception as exc:
        errors.append(str(exc))
    return imported_count, errors


@login_required
def backup_sync(request):
    """Synchronize application data with the latest full backup safely."""
    from .auth_views import _admin_required

    if not _admin_required(request.user):
        return HttpResponseForbidden("You do not have permission to access this area.")

    from django.utils import timezone
    from .auto_backup import create_full_backup
    from .models import BackupState

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action in ("sync_app_to_backup", "conflict_keep_app"):
            try:
                filenames = create_full_backup(user=request.user, backup_type="sync")
                messages.success(
                    request,
                    f"Backup updated from application changes: {', '.join(filenames)}.",
                )
            except Exception as exc:
                messages.error(request, f"Could not update backup: {exc}")
            return redirect("backup_sync")

        if action in ("sync_backup_to_app", "conflict_use_backup"):
            if request.POST.get("confirm_restore") != "1":
                messages.error(request, "Please confirm before restoring the backup to the application.")
                return redirect("backup_sync")
            status_info = _get_sync_status()
            primary = status_info.get("latest_backup")
            if not primary:
                messages.error(request, "No valid backup file was found in the backup location.")
                return redirect("backup_sync")

            try:
                safety_filenames = create_full_backup(
                    user=request.user, backup_type="pre_restore"
                )
            except Exception as exc:
                messages.error(
                    request,
                    f"Restore aborted because the safety backup of current data failed: {exc}",
                )
                return redirect("backup_sync")

            imported_count, errors = _restore_backup_zip_for_sync(primary["path"])
            if errors:
                messages.error(
                    request,
                    f"Restore failed and was rolled back: {'; '.join(errors[:3])}. "
                    f"Safety backup: {', '.join(safety_filenames)}.",
                )
                return redirect("backup_sync")

            # Take a fresh backup of the restored application state so both sides
            # remain preserved and the latest backup matches the application.
            try:
                restored_filenames = create_full_backup(
                    user=request.user, backup_type="sync_restored"
                )
            except Exception:
                restored_filenames = []
                BackupState.objects.get_or_create(pk=1)
                BackupState.objects.filter(pk=1).update(
                    pending_changes=0,
                    last_backup_at=timezone.now(),
                    last_backup_filename=primary["filename"],
                    last_backup_by=request.user.get_username() if request.user.is_authenticated else "",
                    last_backup_type="sync_restore",
                )

            extra = f" Restored-state backup: {', '.join(restored_filenames)}." if restored_filenames else ""
            messages.success(
                request,
                f"Restored backup {primary['filename']} ({imported_count} models). "
                f"Safety backup of previous application data: {', '.join(safety_filenames)}.{extra}",
            )
            return redirect("backup_sync")

        return redirect("backup_sync")

    sync_status = _get_sync_status()
    compare_rows = []
    if sync_status.get("latest_backup"):
        try:
            compare_rows = _compare_current_app_to_backup(sync_status["latest_backup"]["path"])
        except Exception as exc:
            messages.warning(request, f"Could not compare the latest backup: {exc}")

    return render(request, "marania_invoice_app/backup_sync.html", {
        "sync_status": sync_status,
        "compare_rows": compare_rows,
    })


# report functions 
def _resolve_report_params(request):
    """Resolve report key and date range for report page / exports with safe defaults."""
    report_key = request.GET.get("report") or "invoice"
    if report_key not in REPORT_CONFIG:
        report_key = "invoice"
    start_date = request.GET.get("start_date")
    end_date = request.GET.get("end_date")
    if not start_date or not end_date:
        from datetime import datetime, timedelta
        today = datetime.now().date()
        start_date = today.replace(day=1).strftime("%Y-%m-%d")
        next_month = today.replace(day=28) + timedelta(days=4)
        end_date = (next_month.replace(day=1) - timedelta(days=1)).strftime("%Y-%m-%d")
    return report_key, start_date, end_date


def report_page(request):
    from datetime import datetime, timedelta
    
    report_key = request.GET.get("report", "invoice")
    start_date = request.GET.get("start_date")
    end_date = request.GET.get("end_date")

    # Set default date range to one month if not provided
    if not start_date or not end_date:
        today = datetime.now().date()
        # Default to previous month to current month (one month gap)
        # Or current month start to current month end
        start_date = (today.replace(day=1)).strftime("%Y-%m-%d")
        # Get first day of next month, then subtract one day to get last day of current month
        next_month = today.replace(day=28) + timedelta(days=4)  # Go to next month
        end_date = (next_month.replace(day=1) - timedelta(days=1)).strftime("%Y-%m-%d")

    config = REPORT_CONFIG[report_key]
    qs = get_report_queryset(report_key, start_date, end_date)
    rows = serialize_report_data(report_key, qs)

    return render(request, "marania_invoice_app/report_page.html", {
        "reports": REPORT_CONFIG,
        "current_report": report_key,
        "columns": [label for _, label in config["columns"]],
        "rows": rows,
        "start_date": start_date,
        "end_date": end_date,
    })


def report_csv(request):
    report_key, start_date, end_date = _resolve_report_params(request)

    qs = get_report_queryset(report_key, start_date, end_date)
    rows = serialize_report_data(report_key, qs)

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{report_key}.csv"'

    writer = csv.writer(response)
    if rows:
        writer.writerow(rows[0].keys())
        for row in rows:
            writer.writerow(row.values())

    return response


def report_pdf(request):
    report_key, start_date, end_date = _resolve_report_params(request)

    qs = get_report_queryset(report_key, start_date, end_date)
    rows = serialize_report_data(report_key, qs)

    html = render(request, "marania_invoice_app/report_table.html", {
        "rows": rows
    }).content.decode("utf-8")

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{report_key}.pdf"'
    HTML(string=html).write_pdf(response)
    return response


def order_entry(request):
    orders = Order.objects.all().prefetch_related('specifications')

    if request.method == "POST":
        action = request.POST.get("action")

        # Handle single order delete (from table action button)
        if action == "delete":
            order_key = request.POST.get("order_key")
            if order_key:
                Order.objects.filter(order_key=order_key).delete()
                messages.success(request, "Order deleted successfully.")
            return redirect('order_entry')

        drafts_raw = request.POST.get("drafts_data")
        edit_mode = request.POST.get("edit_mode", "single_edit")  # Get edit mode from frontend

        if not drafts_raw and request.content_type == 'application/json':
            try:
                body = json.loads(request.body)
                drafts_raw = body.get('drafts_data')
                edit_mode = body.get('edit_mode', 'single_edit')
            except (json.JSONDecodeError, AttributeError):
                drafts_raw = None

        saved_count = 0
        if drafts_raw:
            if isinstance(drafts_raw, str):
                try:
                    entries = json.loads(drafts_raw)
                    if not isinstance(entries, list):
                        entries = []
                except json.JSONDecodeError:
                    entries = []
            else:
                entries = drafts_raw if isinstance(drafts_raw, list) else []
            batch_sequence = None
            batch_order_number = None
            base_twine = None
            now = datetime.now()
            saved_count = 0

            # Determine batch order_number
            for entry in entries:
                twine = (entry.get("twine") or "").strip()
                if not twine:
                    continue
                order_key = entry.get("order_key")
                if order_key is not None:
                    order_key = str(order_key).strip()
                    if order_key and batch_order_number is None:
                        try:
                            batch_order_number = Order.objects.values_list('order_number', flat=True).get(order_key=order_key)
                        except Order.DoesNotExist:
                            pass
                if batch_order_number is None:
                    on = (entry.get("order_number") or "").strip()
                    if on:
                        batch_order_number = on

            # Handle group_edit mode: delete all orders with the same order_number before processing
            if edit_mode == 'group_edit' and batch_order_number:
                Order.objects.filter(order_number=batch_order_number).delete()

            batch_sequence = None
            base_twine = None
            for entry in entries:
                twine = (entry.get("twine") or "").strip()
                if not twine:
                    continue

                order_key = entry.get("order_key")
                if order_key is not None:
                    order_key = str(order_key).strip()
                else:
                    order_key = ""
                is_update = bool(order_key)

                # Check if order_number is provided for update
                updated_order_number = None
                if is_update and entry.get("order_number"):
                    updated_order_number = str(entry.get("order_number")).strip()

                if is_update:
                    try:
                        obj = Order.objects.get(order_key=order_key)
                    except Order.DoesNotExist:
                        obj = Order()
                    if batch_order_number is None:
                        batch_order_number = obj.order_number
                else:
                    obj = Order()
                    if batch_order_number is None:
                        batch_order_number = (entry.get("order_number") or "").strip() or None
                    if batch_order_number is None:
                        batch_sequence = (Order.objects.aggregate(max_seq=Max('order_sequence'))['max_seq'] or 0) + 1
                        base_twine = base_twine or twine
                        batch_order_number = f"{base_twine}-{batch_sequence}"

                raw_seq = entry.get("order_sequence")
                obj.order_sequence = int(str(raw_seq).strip()) if raw_seq is not None and str(raw_seq).strip() else (batch_sequence or (Order.objects.aggregate(max_seq=Max('order_sequence'))['max_seq'] or 0) + 1)
                obj.order_number = batch_order_number or entry.get("order_number") or f"{twine}-{obj.order_sequence}"
                obj.order_date = entry.get("order_date") or now.strftime('%Y-%m-%d')
                obj.twine = twine
                obj.quantity = entry.get("quantity") or 0
                obj.quantity_unit = entry.get("quantity_unit") or "Bag"
                obj.customer = entry.get("customer") or ""
                obj.unit_price = entry.get("unit_price") or None
                obj.is_gst_included = entry.get("is_gst_included") in (True, "True", "true", "on")
                obj.prod_spec = entry.get("prod_spec") or ""
                obj.gst_rate = entry.get("gst_rate") or None
                ov = entry.get("twine_price_overrides")
                if isinstance(ov, dict) and ov:
                    obj.twine_price_overrides = json.dumps(ov)
                    obj._price_overrides = ov
                elif isinstance(ov, str) and ov.strip():
                    obj.twine_price_overrides = ov
                    try:
                        obj._price_overrides = json.loads(ov)
                    except (json.JSONDecodeError, TypeError):
                        pass
                else:
                    obj.twine_price_overrides = None
                cost_ov = entry.get("cost_rate_overrides")
                if isinstance(cost_ov, dict) and cost_ov:
                    obj.cost_rate_overrides = json.dumps(cost_ov)
                    obj._cost_rate_overrides = cost_ov
                elif isinstance(cost_ov, str) and cost_ov.strip():
                    obj.cost_rate_overrides = cost_ov
                    try:
                        obj._cost_rate_overrides = json.loads(cost_ov)
                    except (json.JSONDecodeError, TypeError):
                        pass
                else:
                    obj.cost_rate_overrides = None
                obj.status = entry.get("status") or "Ordered"
                raw_lsd = entry.get("last_status_date")
                if raw_lsd and str(raw_lsd).strip():
                    obj.last_status_date = str(raw_lsd).strip()
                else:
                    obj.last_status_date = now.strftime('%Y-%m-%d')
                obj.order_instructions = entry.get("order_instructions") or ""
                obj.comments = entry.get("comments") or ""
                obj.updated_at = now
                if not is_update:
                    obj.created_at = now
                
                # Allow order_number to be updated on existing orders
                if is_update and updated_order_number:
                    obj.order_number = updated_order_number

                obj.save()
                saved_count += 1

                # Replace specifications
                obj.specifications.all().delete()
                specs_data = entry.get("specifications")
                if specs_data:
                    for s in specs_data:
                        raw_pcs = s.get("no_of_pcs")
                        OrderSpecification.objects.create(
                            order=obj,
                            mesh_size=s.get("mesh_size") or None,
                            mesh_depth=s.get("mesh_depth") or "",
                            salvage=s.get("salvage") or "",
                            piece_weight=s.get("piece_weight") or "",
                            colour=s.get("colour") or "White",
                            no_of_pcs=int(str(raw_pcs).strip()) if raw_pcs is not None and str(raw_pcs).strip() else None,
                        )
                else:
                    # Fallback to flat fields
                    raw_pcs = entry.get("no_of_pcs")
                    OrderSpecification.objects.create(
                        order=obj,
                        mesh_size=entry.get("mesh_size") or None,
                        mesh_depth=entry.get("mesh_depth") or "",
                        salvage=entry.get("salvage") or "",
                        piece_weight=entry.get("piece_weight") or "",
                        colour=entry.get("colour") or "White",
                        no_of_pcs=int(str(raw_pcs).strip()) if raw_pcs is not None and str(raw_pcs).strip() else None,
                    )
                try:
                    obj.profit_loss = calculate_order_profit_loss(obj)
                except Exception:
                    obj.profit_loss = None
                obj.save(update_fields=['profit_loss'])
        else:
            keys = request.POST.getlist("order_key")
            order_number = request.POST.getlist("order_number")
            order_dates = request.POST.getlist("order_date")
            twines = request.POST.getlist("twine")
            mesh_sizes = request.POST.getlist("mesh_size")
            mesh_depths = request.POST.getlist("mesh_depth")
            salvages = request.POST.getlist("salvage")
            piece_weights = request.POST.getlist("piece_weight")
            quantities = request.POST.getlist("quantity")
            quantity_units = request.POST.getlist("quantity_unit")
            customers = request.POST.getlist("customer")
            unit_prices = request.POST.getlist("unit_price")
            is_gst_includeds = request.POST.getlist("is_gst_included")
            statuses = request.POST.getlist("status")
            colours = request.POST.getlist("colour")
            no_of_pcss = request.POST.getlist("no_of_pcs")
            order_instructions = request.POST.getlist("order_instructions")
            comments = request.POST.getlist("comments")

            for idx in range(len(twines)):
                order_key = keys[idx].strip() if idx < len(keys) else ""
                twine = twines[idx].strip()
                if not twine:
                    continue

                try:
                    obj = Order.objects.get(order_key=order_key) if order_key else None
                except Order.DoesNotExist:
                    obj = None

                is_new = obj is None

                if is_new:
                    obj = Order()
                    next_seq = (Order.objects.aggregate(max_seq=Max('order_sequence'))['max_seq'] or 0) + 1
                    obj.order_sequence = next_seq
                    obj.order_number = f"{twine}-{next_seq}"

                obj.order_date = order_dates[idx] if idx < len(order_dates) else None
                obj.twine = twine
                obj.quantity = quantities[idx] if idx < len(quantities) else 0
                obj.quantity_unit = quantity_units[idx] if idx < len(quantity_units) else "Bag"
                obj.customer = customers[idx] if idx < len(customers) else ""
                obj.unit_price = unit_prices[idx] if idx < len(unit_prices) and unit_prices[idx] else None
                obj.is_gst_included = True if (idx < len(is_gst_includeds) and is_gst_includeds[idx] == "on") else False
                obj.status = statuses[idx] if idx < len(statuses) else "Ordered"
                obj.order_instructions = order_instructions[idx] if idx < len(order_instructions) else ""
                obj.comments = comments[idx] if idx < len(comments) else ""
                
                # Allow order_number to be updated on existing orders
                if is_update:
                    updated_order_number = None
                    if idx < len(order_number):
                        updated_order_number = order_number[idx].strip() if order_number[idx] else None
                    elif entry.get("order_number"):
                        updated_order_number = str(entry.get("order_number")).strip()
                    
                    if updated_order_number:
                        obj.order_number = updated_order_number
                        
                obj.save()

                # Read spec rows from POST (indexed by spec_idx)
                spec_mesh_sizes = request.POST.getlist("spec_mesh_size")
                spec_mesh_depths = request.POST.getlist("spec_mesh_depth")
                spec_salvages = request.POST.getlist("spec_salvage")
                spec_piece_weights = request.POST.getlist("spec_piece_weight")
                spec_colours = request.POST.getlist("spec_colour")
                spec_no_of_pcss = request.POST.getlist("spec_no_of_pcs")

                # Delete existing specs and recreate
                obj.specifications.all().delete()
                num_specs = max(len(spec_mesh_sizes), 1)
                for si in range(num_specs):
                    OrderSpecification.objects.create(
                        order=obj,
                        mesh_size=spec_mesh_sizes[si] if si < len(spec_mesh_sizes) else None,
                        mesh_depth=spec_mesh_depths[si] if si < len(spec_mesh_depths) else "",
                        salvage=spec_salvages[si] if si < len(spec_salvages) else "",
                        piece_weight=spec_piece_weights[si] if si < len(spec_piece_weights) else "",
                        colour=spec_colours[si] if si < len(spec_colours) and spec_colours[si] else "White",
                        no_of_pcs=int(spec_no_of_pcss[si]) if si < len(spec_no_of_pcss) and spec_no_of_pcss[si] else None,
                    )

        if saved_count:
            messages.success(request, f'{saved_count} order(s) saved successfully')
        if request.content_type == 'application/json':
            return JsonResponse({'status': 'ok', 'saved': saved_count})
        return redirect("order_entry")

    orders_data = list(orders.values(
        'order_key', 'order_sequence', 'order_number', 'order_date', 'customer',
        'twine', 'quantity', 'quantity_unit', 'unit_price', 'is_gst_included',
        'status', 'last_status_date', 'order_instructions', 'comments',
        'prod_spec', 'gst_rate', 'profit_loss', 'twine_price_overrides', 'cost_rate_overrides',
    ))
    
    # Ensure order_number is included in the context for templates
    for order in orders:
        order.order_number = order.order_number
        _order_specs = list(order.specifications.all())
        order.first_spec = _order_specs[0] if _order_specs else None
    order_keys = [o['order_key'] for o in orders_data]
    specs = list(OrderSpecification.objects.filter(order__order_key__in=order_keys).values(
        'order_id', 'mesh_size', 'mesh_depth', 'salvage', 'piece_weight', 'colour', 'no_of_pcs',
    ))
    specs_by_order = {}
    for s in specs:
        specs_by_order.setdefault(s['order_id'], []).append(
            {k: s[k] for k in ('mesh_size', 'mesh_depth', 'salvage', 'piece_weight', 'colour', 'no_of_pcs')}
        )
    for item in orders_data:
        order_specs = specs_by_order.get(item['order_key'], [])
        item['specifications'] = order_specs
        # Flatten first spec for backward compat with JS
        first = order_specs[0] if order_specs else {}
        for fld in ('mesh_size', 'mesh_depth', 'salvage', 'piece_weight', 'colour', 'no_of_pcs'):
            item[fld] = first.get(fld)
    orders_json = json.dumps(orders_data, default=str)

    next_order_sequence = (Order.objects.aggregate(max_seq=Max('order_sequence'))['max_seq'] or 0) + 1

    parties = Parties.objects.all()
    products = Product.objects.all()
    colours_list = list(OrderSpecification.objects.exclude(colour__isnull=True).exclude(colour='').values_list('colour', flat=True).distinct().order_by('colour'))

    # P&L columns for the order table (same breakdown as P&L window)
    pl_cache = {}
    orders_data_by_key = {str(item['order_key']): item for item in orders_data}
    for o in orders:
        o.pl_twine_breakdown = ''
        o.pl_twine_rows = []
        o.pl_profit_loss = None
        o.pl_profit_per_kg = None
        o.pl_profit_per_day = None
        o.pl_profit_loss_display = None
        pl_data, pl_error = _build_order_profit_loss_breakdown(o, pl_cache)
        if pl_data and not pl_error:
            o.pl_twine_breakdown = '|'.join(
                '{}({})'.format(row['material_code'], row['twine_for_sale'])
                for row in pl_data['twine_materials']['rows']
            )
            o.pl_twine_rows = [
                {'code': row['material_code'], 'kg': row['twine_for_sale']}
                for row in pl_data['twine_materials']['rows']
            ]
            o.pl_profit_loss = Decimal(str(pl_data['summary']['profit_loss']))
            o.pl_profit_per_kg = Decimal(str(pl_data['summary']['profit_per_kg']))
            o.pl_profit_per_day = Decimal(str(pl_data['summary']['profit_per_day']))
            o.pl_profit_loss_display = pl_data['summary']['profit_loss']
        elif getattr(o, 'profit_loss', None) is not None:
            o.pl_profit_loss_display = str(o.profit_loss)
        # Mirror P&L into orders_json for edit / modal sync
        item = orders_data_by_key.get(str(o.order_key))
        if item is not None:
            item['pl_profit_loss'] = str(o.pl_profit_loss) if o.pl_profit_loss is not None else ''
            item['pl_profit_per_kg'] = str(o.pl_profit_per_kg) if o.pl_profit_per_kg is not None else ''
            item['pl_profit_per_day'] = str(o.pl_profit_per_day) if o.pl_profit_per_day is not None else ''
            item['pl_twine_rows'] = o.pl_twine_rows
    orders_json = json.dumps(orders_data, default=str)

    from .models import ProductionTracker
    _pt_rows = pl_cache.get('pt_all_rows')
    if _pt_rows is not None:
        production_trackers = [
            {
                'pt_key': _pt.pt_key,
                'product': _pt.product,
                'system_spec': _pt.system_spec,
                'user_spec': _pt.user_spec,
                'mm': _pt.mm,
            }
            for _pt in _pt_rows
        ]
    else:
        production_trackers = list(ProductionTracker.objects.all().values('pt_key', 'product', 'system_spec', 'user_spec', 'mm'))

    try:
        from .models import CompanySettings as _CS
        _cs = _CS.objects.first()
        default_bag_weight = str(_cs.default_bag_weight) if _cs and _cs.default_bag_weight else '55'
    except Exception:
        default_bag_weight = '55'
    context = {
        "orders": orders,
        "orders_json": orders_json,
        "next_order_sequence": next_order_sequence,
        "parties": parties,
        "products": products,
        "colours_list": colours_list,
        "production_trackers": json.dumps(production_trackers, default=str),
        "customer_dict": json.dumps(get_parties_dict(), default=str),
        "product_dict": json.dumps(get_product_dict(), default=str),
        "default_bag_weight": default_bag_weight,
    }
    return render(request, "marania_invoice_app/order_entry.html", context)


def sheet_sales_view(request):
    sheet, _ = ExcelSheet.objects.get_or_create(name="Invoice Sheet")
    return render(request, 'marania_invoice_app/sheet_sales.html', {
        'sheet_data': json.dumps(sheet.data)
    })

@csrf_exempt
def sheet_sales_save(request):
    if request.method == "POST":
        body = json.loads(request.body)
        sheet = ExcelSheet.objects.get(name="Invoice Sheet")
        sheet.data = body['data']
        sheet.save()
        return JsonResponse({'status': 'saved'})


# =======================
# Sales Entry
# =======================

def parse_date(value):
    if not value:
        return None
    s = str(value).strip()
    try:
        datetime.strptime(s, '%Y-%m-%d')
        return s
    except (ValueError, TypeError):
        return None

def _cached_first_by_attribute(cache, cache_key, model, key_attr):
    """Load all rows of a small reference model once per request, first row per key."""
    if cache is None:
        return None
    if cache_key not in cache:
        mapping = {}
        for obj in model.objects.all():
            key = getattr(obj, key_attr, None)
            if key not in mapping:
                mapping[key] = obj
        cache[cache_key] = mapping
    return cache[cache_key]


def _get_latest_twine_purchase_map(cache):
    """Load latest twine Purchase per material code once per request."""
    if cache is None:
        return None
    if 'latest_twine_purchase_map' not in cache:
        from .models import Purchase
        mapping = {}
        for purchase in Purchase.objects.filter(is_twine=True).order_by('-delivery_date', '-purchase_key'):
            if purchase.material_code not in mapping:
                mapping[purchase.material_code] = purchase
        cache['latest_twine_purchase_map'] = mapping
    return cache['latest_twine_purchase_map']


def _get_latest_twine_price(material_code, cache=None):
    """
    Return the latest GST-inclusive price for a twine material code.
    Mirrors the exact logic used in profit_analysis_view._latest_twine_price:
      1. Latest Purchase record (by delivery_date, then purchase_key) with is_twine=True
      2. Fallback: Materials.price
    Both include GST: price × (1 + gst_percent/100)
    Returns a Decimal or None.

    ``cache`` is an optional per-request dict used to avoid repeating the same
    lookups when several sales share the same material codes.
    """
    from .models import Purchase, Materials
    from decimal import Decimal
    if cache is not None:
        price_cache = cache.setdefault('twine_price', {})
        if material_code in price_cache:
            return price_cache[material_code]
    purchase_map = _get_latest_twine_purchase_map(cache)
    if purchase_map is not None:
        latest = purchase_map.get(material_code)
    else:
        latest = Purchase.objects.filter(
            material_code=material_code, is_twine=True
        ).order_by('-delivery_date', '-purchase_key').first()
    result = None
    if latest and latest.unit_price is not None:
        gst = latest.gst_percent or Decimal('0')
        result = (latest.unit_price * (Decimal('1') + gst / Decimal('100'))).quantize(Decimal('0.01'))
    else:
        mat = Materials.objects.filter(code=material_code).first()
        if mat and mat.price:
            gst = mat.gst or Decimal('0')
            result = (mat.price * (Decimal('1') + gst / Decimal('100'))).quantize(Decimal('0.01'))
    if cache is not None:
        cache['twine_price'][material_code] = result
    return result


def _find_production_tracker(sale, cache=None):
    """
    Find the best-matching ProductionTracker for a sale, trying multiple
    strategies in order of specificity.  Returns a PT instance or None.

    ``cache`` is an optional per-request dict; results are cached per
    (spec, twine, mm) and reference lookups are reused across sales.
    """
    import re as _re
    from .models import ProductionTracker
    spec = sale.prod_spec
    mm_match = _re.search(r'(\d+)\s*MM', sale.speification or '', _re.IGNORECASE)
    mm_token = mm_match.group(1) if mm_match else ''
    twine_token = (sale.twine or '').strip().lower()
    mm_low = mm_token.strip().lower()
    cache_key = (spec, twine_token, mm_low)
    if cache is not None and cache_key in cache.setdefault('pt', {}):
        return cache['pt'][cache_key]
    if not spec:
        if cache is not None:
            cache['pt'][cache_key] = None
        return None

    all_pt_rows = None
    if cache is not None:
        all_pt_rows = cache.get('pt_all_rows')
        if all_pt_rows is None:
            all_pt_rows = list(ProductionTracker.objects.all())
            cache['pt_all_rows'] = all_pt_rows

    system_cache = cache.setdefault('pt_system_spec', {}) if cache is not None else None
    if system_cache is not None and spec in system_cache:
        pt = system_cache[spec]
    else:
        if all_pt_rows is not None:
            pt = next((r for r in all_pt_rows if r.system_spec == spec), None)
        else:
            pt = ProductionTracker.objects.filter(system_spec=spec).first()
        if system_cache is not None:
            system_cache[spec] = pt
    if not pt:
        # Several trackers can share one user_spec and differ only by product/mm,
        # so narrow by the sale's product and mesh size from Specification.
        user_rows_cache = cache.setdefault('pt_user_spec_rows', {}) if cache is not None else None
        if user_rows_cache is not None and spec in user_rows_cache:
            user_rows = user_rows_cache[spec]
        else:
            if all_pt_rows is not None:
                user_rows = [r for r in all_pt_rows if (r.user_spec or '').strip(' ') == spec]
            else:
                user_rows = list(
                    ProductionTracker.objects.annotate(
                        clean_user_spec=Trim('user_spec')
                    ).filter(clean_user_spec=spec)
                )
            if user_rows_cache is not None:
                user_rows_cache[spec] = user_rows
        twine_rows = [
            r for r in user_rows
            if twine_token and (r.product or '').strip().lower() == twine_token
        ]
        pool = twine_rows if twine_rows else user_rows
        if mm_match:
            mm_rows = [r for r in pool if str(r.mm or '').strip().lower() == mm_low]
            pt = mm_rows[0] if mm_rows else None
        if not pt:
            pt = pool[0] if pool else None
    if not pt:
        icontains_cache = cache.setdefault('pt_system_icontains', {}) if cache is not None else None
        if icontains_cache is not None and spec in icontains_cache:
            pt = icontains_cache[spec]
        else:
            if all_pt_rows is not None:
                spec_low = spec.lower()
                pt = next(
                    (r for r in all_pt_rows if spec_low in (r.system_spec or '').lower()),
                    None,
                )
            else:
                pt = ProductionTracker.objects.filter(system_spec__icontains=spec).first()
            if icontains_cache is not None:
                icontains_cache[spec] = pt
    if not pt:
        if mm_match and sale.twine:
            pm_cache = cache.setdefault('pt_product_mm', {}) if cache is not None else None
            pm_key = (twine_token, mm_low)
            if pm_cache is not None and pm_key in pm_cache:
                pt = pm_cache[pm_key]
            else:
                if all_pt_rows is not None:
                    pt = next(
                        (
                            r for r in all_pt_rows
                            if (r.product or '').strip().lower() == twine_token
                            and str(r.mm or '').lower() == mm_token.lower()
                        ),
                        None,
                    )
                else:
                    pt = ProductionTracker.objects.filter(
                        product__iexact=sale.twine,
                        mm__iexact=mm_match.group(1)
                    ).first()
                if pm_cache is not None:
                    pm_cache[pm_key] = pt
    if not pt:
        if cache is not None:
            cache['pt'][cache_key] = None
        return None

    # If the PT product doesn't match the sale twine, try to find a better one
    if pt.product and sale.twine and pt.product.upper() != sale.twine.upper():
        alt_cache = cache.setdefault('pt_alt_product_mm', {}) if cache is not None else None
        alt_key = (twine_token, str(pt.mm or '').strip())
        if alt_cache is not None and alt_key in alt_cache:
            alt = alt_cache[alt_key]
        else:
            if all_pt_rows is not None:
                alt = next(
                    (
                        r for r in all_pt_rows
                        if (r.product or '').strip().lower() == twine_token
                        and r.mm == pt.mm
                    ),
                    None,
                )
            else:
                alt = ProductionTracker.objects.filter(
                    product__iexact=sale.twine, mm=pt.mm
                ).first()
            if alt_cache is not None:
                alt_cache[alt_key] = alt
        if alt:
            pt = alt
    if cache is not None:
        cache['pt'][cache_key] = pt
    return pt


def _calc_twine_rows(pt, sale_weight, cache=None, price_overrides=None):
    """
    Compute per-material twine weights and costs for a given PT and sale weight.

    Uses pt.twine_rows (the same field used by profit_analysis_view) which
    contains conversion_factor and twine_count for each material row.

    Formula (mirrors profit_analysis.html JS):
      daily_output  = (conversion_factor × mm × twine_count × knots_capacity_per_day) / 1000
      batch_weight  = daily_output × required_days          (kg of this material for the full PT batch)
      waste         = batch_weight × waste_percentage / 100
      twine_for_sale = (batch_weight + waste) × sale_weight / pt.weight
      cost          = twine_for_sale × latest_price_incl_gst

    Returns (rows_detail list, total_raw_material_cost Decimal).
    rows_detail items: {material_code, type, daily_output, batch_weight, waste,
                        twine_for_sale, price_per_kg, line_cost}
    """
    from decimal import Decimal, ROUND_DOWN
    from marania_invoice_app.models import AdditionalCost

    if not pt.twine_rows:
        return [], Decimal('0'), {}

    try:
        twine_rows = json.loads(pt.twine_rows)
    except (json.JSONDecodeError, TypeError):
        return [], Decimal('0'), {}

    ac = cache.get('additional_cost') if cache is not None and 'additional_cost' in cache else AdditionalCost.objects.first()
    if cache is not None:
        cache['additional_cost'] = ac
    waste_pct = Decimal(str(ac.waste_percentage)) if (ac and ac.waste_percentage) else Decimal('0')

    mm_val = Decimal(str(pt.mm)) if pt.mm else Decimal('0')
    knot_cap = Decimal(str(pt.knots_capacity_per_day)) if pt.knots_capacity_per_day else Decimal('0')
    pt_weight = Decimal(str(pt.weight)) if pt.weight else Decimal('0')

    rows_detail = []
    total_cost = Decimal('0')

    # ── First pass: compute each row's daily_output and the total ----------
    per_row = []
    total_daily_output = Decimal('0')
    for tr in twine_rows:
        code = (tr.get('twine') or '').strip()
        if not code:
            continue
        row_mm = Decimal(str(tr['mm'])) if tr.get('mm') else mm_val
        if not row_mm:
            row_mm = mm_val
        twine_count = Decimal(str(tr.get('twine_count') or '0'))
        conv        = Decimal(str(tr.get('conversion_factor') or '0'))

        # Always compute daily_output fresh from the formula for accuracy.
        daily_out = Decimal('0')
        if knot_cap and conv and twine_count and row_mm:
            daily_out = (conv * row_mm * twine_count * knot_cap) / Decimal('1000')
        # Fall back to pre-computed daily_output only if computation not possible
        if daily_out == 0 and tr.get('daily_output') not in (None, '', 'undefined'):
            daily_out = Decimal(str(tr['daily_output']))

        per_row.append({
            'code': code,
            'daily_out': daily_out,
        })
        total_daily_output += daily_out

    # Compute req_days with FULL precision (not the rounded DB value).
    # Frontend: reqDaysNum = weight / dailyOutput (full precision).
    # Backend:  previously used pt.required_days which is rounded to 3 decimals,
    #           causing batch_weight mismatches (e.g. 50.63 vs 50.51).
    computed_req_days = (pt_weight / total_daily_output) if (pt_weight > 0 and total_daily_output > 0) else Decimal('1')

    # ── Second pass: compute batch_weight, waste, cost -----------------------
    for row in per_row:
        code = row['code']
        daily_out = row['daily_out']

        batch_weight = daily_out * computed_req_days
        waste        = batch_weight * waste_pct / Decimal('100')
        reference_costing_qty = batch_weight + waste

        # Scale the reference batch allocation to the actual production weight
        # (the applicable waste allowance is already included above).
        if pt_weight > 0:
            actual_costing_qty = (reference_costing_qty * Decimal(str(sale_weight)) / pt_weight).quantize(Decimal('0.01'))
        else:
            actual_costing_qty = Decimal('0')

        # ``twine_for_sale`` is kept as the actual costing quantity so the
        # sales table / summary banner continue to show the real consumption.
        twine_for_sale = actual_costing_qty

        if price_overrides and code in price_overrides:
            try:
                price = Decimal(str(price_overrides[code]))
            except Exception:
                price = _get_latest_twine_price(code, cache) or Decimal('0')
        else:
            price = _get_latest_twine_price(code, cache)
        if price is None:
            price = Decimal('0')

        line_cost = twine_for_sale * price
        reference_cost = reference_costing_qty * price
        total_cost += line_cost

        rows_detail.append({
            'material_code':  code,
            'type':           next((tr.get('type', '') for tr in twine_rows if (tr.get('twine') or '').strip() == code), ''),
            'daily_output':   float(daily_out),
            'batch_weight':   float(batch_weight),
            'waste':          float(waste),
            'reference_costing_qty': float(reference_costing_qty),
            'reference_cost': float(reference_cost),
            'twine_for_sale': float(twine_for_sale),
            'actual_costing_qty': float(actual_costing_qty),
            'price_per_kg':   float(price),
            'line_cost':      float(line_cost),
        })

    daily_consumption_display = sum(
        Decimal(str(round(r['daily_output'], 2))) for r in rows_detail
    )
    reference_days_display = (
        Decimal(str(pt.required_days)) if pt.required_days else computed_req_days
    )
    actual_required_days = (
        (Decimal(str(sale_weight)) / total_daily_output).quantize(Decimal('0.001'), rounding=ROUND_DOWN)
        if (sale_weight and total_daily_output > 0) else Decimal('0')
    )
    meta = {
        'reference_batch_weight':   float(pt_weight),
        'daily_consumption':        float(daily_consumption_display),
        'reference_days':           float(reference_days_display),
        'waste_pct':                float(waste_pct),
        'actual_initial_weight':    float(sale_weight) if sale_weight else 0.0,
        'actual_required_days':     float(actual_required_days),
        'reference_total_costing_qty': float(sum(Decimal(str(r['reference_costing_qty'])) for r in rows_detail)),
        'actual_total_costing_qty': float(sum(Decimal(str(r['actual_costing_qty'])) for r in rows_detail)),
    }

    return rows_detail, total_cost, meta


def calculate_profit_loss(sale):
    """
    Calculate profit/loss for a sales entry.

    Raw-material cost uses the same logic as the Profit Analysis module:
      - twine_rows from ProductionTracker (daily_output × required_days)
      - latest Purchase price (GST-inclusive) per material, falling back to Materials.price
      - waste percentage from AdditionalCost
      - weight scaled proportionally to the actual sale weight vs PT batch weight

    Other costs use ProcessingCost (per product material) and AdditionalCost.
    """
    from decimal import Decimal

    if not sale.prod_spec:
        return None

    try:
        data, error = _build_profit_loss_breakdown(sale)
        if error or not data:
            return None
        return Decimal(str(data['summary']['profit_loss']))

    except Exception as e:
        print(f"Error calculating profit/loss: {e}")
        return None


def calculate_profit_loss_api(request):
    """
    API endpoint to calculate profit/loss for a sales entry in real-time.
    Accepts POST data with sales fields and returns calculated profit/loss.
    """
    if request.method == 'POST':
        try:
            from .models import Sales
            from decimal import Decimal

            # Create a temporary Sales object from POST data
            temp_sale = Sales()
            temp_sale.twine = request.POST.get('twine', '')
            temp_sale.speification = request.POST.get('speification', '')
            temp_sale.prod_spec = request.POST.get('prod_spec', '')
            temp_sale.initial_weight = Decimal(request.POST.get('initial_weight') or 0)
            temp_sale.processed_weight = Decimal(request.POST.get('processed_weight') or 0)
            temp_sale.unit_price = Decimal(request.POST.get('unit_price') or 0)
            temp_sale.gst_rate = Decimal(request.POST.get('gst_rate') or 0)
            ov_raw = request.POST.get('twine_price_overrides', '')
            if ov_raw:
                try:
                    temp_sale._price_overrides = json.loads(ov_raw)
                except (json.JSONDecodeError, TypeError):
                    temp_sale._price_overrides = {}
            cost_ov_raw = request.POST.get('cost_rate_overrides', '')
            if cost_ov_raw:
                try:
                    temp_sale._cost_rate_overrides = json.loads(cost_ov_raw)
                except (json.JSONDecodeError, TypeError):
                    temp_sale._cost_rate_overrides = {}
            rm_mode_raw = request.POST.get('raw_material_weight_mode', '')
            if rm_mode_raw:
                temp_sale._raw_material_weight_mode = rm_mode_raw.strip().lower()

            # Calculate profit/loss
            profit_loss = calculate_profit_loss(temp_sale)

            # Per-kg and per-day come from the same breakdown as the P&L window
            profit_per_kg  = None
            profit_per_day = None
            if profit_loss is not None:
                data, error = _build_profit_loss_breakdown(temp_sale)
                if data and not error:
                    profit_per_kg  = Decimal(str(data['summary']['profit_per_kg']))
                    profit_per_day = Decimal(str(data['summary']['profit_per_day']))

            return JsonResponse({
                'success': True,
                'profit_loss':     str(profit_loss)     if profit_loss     is not None else None,
                'profit_per_kg':   str(profit_per_kg)   if profit_per_kg   is not None else None,
                'profit_per_day':  str(profit_per_day)  if profit_per_day  is not None else None,
            })
        except Exception as e:
            return JsonResponse({
                'success': False,
                'error': str(e)
            })

    return JsonResponse({'success': False, 'error': 'Invalid request method'})


def _build_profit_loss_breakdown(sale, cache=None):
    """
    Compute the full Profit & Loss breakdown for a saved or unsaved Sales object.

    Returns (data_dict, None) on success, or (None, error_message) on failure.
    This routine powers both the Profit & Loss Breakdown window and the
    Twine / P/L Amount columns of the sales table, so the figures shown in
    the table always match the breakdown window.

    ``cache`` is an optional per-request dict shared across sales to avoid
    repeating identical reference-data lookups.
    """
    from .models import MachineOperationalCost, AdditionalCost, ProcessingCost, Product, Purchase
    from decimal import Decimal

    def _d(v, default='0'):
        try:
            return str(round(Decimal(str(v)), 2))
        except Exception:
            return default

    try:
        init_weight = sale.initial_weight
        proc_weight = sale.processed_weight
        if not init_weight and not proc_weight:
            return None, 'No weight value on this sale'

        # Expenses (raw material, machine, processing, packing, transport)
        # use the larger of Init.Wt and Proc.Wt.
        init_dec = Decimal(str(init_weight)) if init_weight else Decimal('0')
        proc_dec = Decimal(str(proc_weight)) if proc_weight else Decimal('0')
        expense_weight = max(init_dec, proc_dec)

        # Revenue (sales amount) is calculated on Proc.Wt if available,
        # otherwise falls back to Init.Wt.
        revenue_weight = Decimal(str(proc_weight)) if proc_weight else Decimal(str(init_weight))

        if not sale.prod_spec:
            return None, 'Prod.Spec is required to calculate profit/loss'

        pt = _find_production_tracker(sale, cache)
        if not pt:
            return None, 'No Production Tracker match found for this Prod.Spec'

        # Manual price overrides (from P&L window) take precedence over latest Purchase
        price_overrides = getattr(sale, '_price_overrides', None)
        if price_overrides is None:
            price_overrides = getattr(sale, '_twine_price_overrides', None)
        if price_overrides is None:
            raw_ov = getattr(sale, 'twine_price_overrides', None)
            if raw_ov:
                if isinstance(raw_ov, str):
                    try:
                        price_overrides = json.loads(raw_ov)
                    except (json.JSONDecodeError, TypeError):
                        price_overrides = None
                elif isinstance(raw_ov, dict):
                    price_overrides = raw_ov

        # Raw material weight basis: init (default) or proc
        raw_weight_mode = getattr(sale, '_raw_material_weight_mode', None)
        if raw_weight_mode is None:
            raw_weight_mode = getattr(sale, 'raw_material_weight_mode', None) or 'init'
        raw_weight_mode = (raw_weight_mode or 'init').lower()
        if raw_weight_mode not in ('init', 'proc'):
            raw_weight_mode = 'init'

        # Manual per-kg cost-rate overrides (processing/colour/packing/transport)
        cost_rate_overrides = getattr(sale, '_cost_rate_overrides', None)
        if cost_rate_overrides is None:
            raw_cost_ov = getattr(sale, 'cost_rate_overrides', None)
            if raw_cost_ov:
                if isinstance(raw_cost_ov, str):
                    try:
                        cost_rate_overrides = json.loads(raw_cost_ov)
                    except (json.JSONDecodeError, TypeError):
                        cost_rate_overrides = None
                elif isinstance(raw_cost_ov, dict):
                    cost_rate_overrides = raw_cost_ov
        if not isinstance(cost_rate_overrides, dict):
            cost_rate_overrides = {}

        def _rate_override(key, default):
            if key in cost_rate_overrides:
                try:
                    val = Decimal(str(cost_rate_overrides[key]))
                    if val >= 0:
                        return val
                except Exception:
                    pass
            return default

        # ── Raw material ─────────────────────────────────────────────────────
        # The raw material calculation is scaled to the actual production
        # weight (Init.Wt by default, or Proc.Wt if selected). Processing/
        # machine/other expenses keep using expense_weight, as before.
        if raw_weight_mode == 'proc' and proc_dec > 0:
            raw_material_weight = proc_dec
        else:
            raw_material_weight = init_dec if init_dec > 0 else expense_weight
        twine_rows_detail, raw_material_cost, twine_meta = _calc_twine_rows(
            pt, raw_material_weight, cache, price_overrides=price_overrides
        )

        if not twine_rows_detail:
            return None, 'No twine row data found in Production Tracker (twine_rows field is empty)'

        # Build display-friendly rows with price source info
        latest_purchase_map = _get_latest_twine_purchase_map(cache)
        display_rows = []
        for row in twine_rows_detail:
            code = row['material_code']
            if latest_purchase_map is not None:
                latest_p = latest_purchase_map.get(code)
            else:
                latest_p = Purchase.objects.filter(material_code=code, is_twine=True).order_by('-delivery_date', '-purchase_key').first()
            if price_overrides and code in price_overrides:
                price_source = "Manual override"
            else:
                price_source = f"Purchase {latest_p.delivery_date}" if latest_p else "Materials fallback"
            display_rows.append({
                'material_code':   code,
                'type':            row['type'],
                'daily_output':    _d(row['daily_output']),
                'batch_weight':    _d(row['batch_weight']),
                'waste':           _d(row['waste']),
                'reference_costing_qty': _d(row['reference_costing_qty']),
                'reference_cost':  _d(row['reference_cost']),
                'twine_for_sale':  _d(row['twine_for_sale']),
                'actual_costing_qty': _d(row['actual_costing_qty']),
                'price_per_kg':    _d(row['price_per_kg']),
                'line_cost':       _d(row['line_cost']),
                'price_source':    price_source,
            })

        # ── Machine cost ─────────────────────────────────────────────────────
        machine_cost = Decimal('0')
        machine_detail = {}
        pt_weight = Decimal(str(pt.weight)) if pt.weight else Decimal('1')
        req_days  = Decimal(str(pt.required_days)) if pt.required_days else Decimal('1')
        sale_required_days = None
        if pt.machine:
            moc_map = _cached_first_by_attribute(cache, 'moc_all_map', MachineOperationalCost, 'machine_number')
            if moc_map is not None:
                moc = moc_map.get(pt.machine)
            else:
                moc = MachineOperationalCost.objects.filter(machine_number=pt.machine).first()
            if moc:
                daily_cost = (
                    moc.operator_cost_per_day + moc.bobbin_winder_cost_per_day +
                    moc.mending_cost_per_day  + moc.mechanic_cost_per_day +
                    moc.electricity_cost_per_day + moc.maintenance_cost_per_day +
                    moc.miscellaneous_cost_per_day
                )
                # Required days for this sale's Init.Wt production:
                # use the Production Tracker's daily output (weight/day).
                # Fall back to scaling the tracker's batch days by weight when
                # the tracker has no daily output recorded.
                machine_weight = init_dec if init_dec > 0 else expense_weight
                daily_output = Decimal(str(pt.daily_output)) if pt.daily_output else Decimal('0')
                if daily_output > 0:
                    sale_required_days = (machine_weight / daily_output).quantize(Decimal('0.0001'))
                else:
                    sale_required_days = (req_days * machine_weight / pt_weight).quantize(Decimal('0.0001'))
                machine_cost = daily_cost * sale_required_days
                machine_detail = {
                    'machine_number':  pt.machine,
                    'operator':        _d(moc.operator_cost_per_day),
                    'bobbin_winder':   _d(moc.bobbin_winder_cost_per_day),
                    'mending':         _d(moc.mending_cost_per_day),
                    'mechanic':        _d(moc.mechanic_cost_per_day),
                    'electricity':     _d(moc.electricity_cost_per_day),
                    'maintenance':     _d(moc.maintenance_cost_per_day),
                    'miscellaneous':   _d(moc.miscellaneous_cost_per_day),
                    'daily_total':     _d(daily_cost),
                    'required_days':   str(req_days),
                    'sale_required_days': str(sale_required_days.quantize(Decimal('0.0001'))),
                    'daily_output':    str(daily_output),
                    'pt_batch_weight': str(pt_weight),
                    'expense_weight':  str(expense_weight),
                    'machine_total':   _d(machine_cost),
                }

        profit_days = sale_required_days if sale_required_days is not None else req_days
        if not profit_days:
            profit_days = Decimal('1')

        # ── Processing cost ───────────────────────────────────────────────────
        processing_cost = Decimal('0')
        colour_cost     = Decimal('0')
        processing_detail = {}
        product_map = _cached_first_by_attribute(cache, 'product_all_map', Product, 'code')
        if sale.twine:
            if product_map is not None:
                prod = product_map.get(sale.twine)
            else:
                prod = Product.objects.filter(code=sale.twine).first()
        else:
            prod = None
        if prod and prod.material_id:
            pc_map = _cached_first_by_attribute(cache, 'processing_all_map', ProcessingCost, 'material_code')
            if pc_map is not None:
                pc = pc_map.get(prod.material_id)
            else:
                pc = ProcessingCost.objects.filter(material_code=prod.material_id).first()
        proc_rate   = _rate_override('processing', (pc.processing_cost_per_kg if pc else Decimal('0')) or Decimal('0'))
        colour_rate = _rate_override('colour',     (pc.color_cost_per_kg      if pc else Decimal('0')) or Decimal('0'))
        processing_cost = expense_weight * proc_rate
        colour_cost     = expense_weight * colour_rate
        processing_detail = {
            'material_code':      prod.material_id if (prod and prod.material_id) else '',
            'has_config':         bool(pc),
            'proc_rate':          _d(proc_rate),
            'colour_rate':        _d(colour_rate),
            'processing_total':   _d(processing_cost),
            'colour_total':       _d(colour_cost),
        }

        # ── Additional costs ──────────────────────────────────────────────────
        if cache is not None and 'additional_cost' in cache:
            ac = cache['additional_cost']
        else:
            ac = AdditionalCost.objects.first()
            if cache is not None:
                cache['additional_cost'] = ac
        packing_rate        = _rate_override('packing',   (ac.packing_cost_per_kg        if ac else Decimal('0')) or Decimal('0'))
        transport_rate      = _rate_override('transport', (ac.transportation_cost_per_kg if ac else Decimal('0')) or Decimal('0'))
        packing_cost        = expense_weight * packing_rate
        transportation_cost = expense_weight * transport_rate

        # ── Totals ────────────────────────────────────────────────────────────
        total_cost    = raw_material_cost + machine_cost + processing_cost + colour_cost + packing_cost + transportation_cost
        unit_price    = Decimal(str(sale.unit_price)) if sale.unit_price else Decimal('0')
        gst_rate      = Decimal(str(sale.gst_rate))   if sale.gst_rate   else Decimal('0')
        base_revenue  = unit_price * revenue_weight
        gst_amount    = base_revenue * gst_rate / Decimal('100')
        total_revenue = base_revenue + gst_amount
        profit_loss   = total_revenue - total_cost

        ac_obj = ac  # keep reference for display
        return {
            'sale': {
                'sales_key':        sale.sales_key,
                'order_no':         getattr(sale, 'order_no', ''),
                'customer':         getattr(sale, 'customer', ''),
                'twine':            sale.twine or '',
                'speification':     sale.speification or '',
                'prod_spec':        sale.prod_spec or '',
                'colour':           getattr(sale, 'colour', ''),
                'init_weight':      _d(init_weight) if init_weight else '0.00',
                'proc_weight':      _d(proc_weight) if proc_weight else '0.00',
                'weight_label':     'Proc. Wt' if sale.processed_weight else 'Init. Wt',
                'weight':           _d(revenue_weight),
                'weight_used':      'Proc. Wt' if sale.processed_weight else 'Init. Wt',
                'unit_price':       _d(unit_price),
                'gst_rate':         _d(gst_rate),
            },
            'production_tracker': {
                'pt_key':       pt.pt_key,
                'system_spec':  pt.system_spec or '',
                'machine':      pt.machine or '',
                'mm':           pt.mm or '',
                'required_days': str(req_days),
                'batch_weight':  str(pt_weight),
            },
            'twine_materials': {
                'rows':              display_rows,
                'raw_material_cost': _d(raw_material_cost),
                'waste_pct':         str(ac_obj.waste_percentage if ac_obj else 0),
                'raw_material_weight_mode': raw_weight_mode,
                'reference_batch':   {
                    'batch_weight':    _d(twine_meta.get('reference_batch_weight', 0)),
                    'daily_consumption': _d(twine_meta.get('daily_consumption', 0)),
                    'required_days':   str(round(twine_meta.get('reference_days', 0), 3)),
                    'waste_pct':       _d(twine_meta.get('waste_pct', 0)),
                    'total_costing_qty': _d(twine_meta.get('reference_total_costing_qty', 0)),
                },
                'actual_production': {
                    'initial_weight':  _d(twine_meta.get('actual_initial_weight', 0)),
                    'required_days':   str(round(twine_meta.get('actual_required_days', 0), 3)),
                    'waste_pct':       _d(twine_meta.get('waste_pct', 0)),
                    'total_costing_qty': _d(twine_meta.get('actual_total_costing_qty', 0)),
                },
            },
            'machine_cost': machine_detail,
            'processing_cost': processing_detail,
            'additional_costs': {
                'packing_rate':         _d(packing_rate),
                'transportation_rate':  _d(transport_rate),
                'packing_total':        _d(packing_cost),
                'transportation_total': _d(transportation_cost),
            },
            'cost_rate_overrides': {
                k: _d(v) for k, v in cost_rate_overrides.items()
                if k in ('processing', 'colour', 'packing', 'transport')
            },
            'summary': {
                'total_cost':       _d(total_cost),
                'base_revenue':     _d(base_revenue),
                'gst_amount':       _d(gst_amount),
                'total_revenue':    _d(total_revenue),
                'profit_loss':      _d(profit_loss),
                'profit_per_kg':    _d(profit_loss / revenue_weight if revenue_weight else 0),
                'profit_per_day':   _d(profit_loss / profit_days if profit_days else 0),
                'is_profit':        profit_loss > 0,
                'profit_loss_pct':  _d((profit_loss / total_revenue * 100) if total_revenue else 0),
            },
        }, None

    except Exception as e:
        return None, str(e)


def profit_loss_detail_api(request, sales_key=None):
    """
    Return a full P&L breakdown.

    Two calling modes:
      GET  /sales/profit-loss-detail/<sales_key>/  — load a saved Sales record
      POST /sales/profit-loss-detail/              — pass raw form fields
    """
    from .models import Sales
    from decimal import Decimal

    # ── Build the sale-like object ────────────────────────────────────────────
    if request.method == 'POST':
        sale = Sales()
        sale.sales_key        = None
        sale.twine            = request.POST.get('twine', '').strip()
        sale.speification     = request.POST.get('speification', '').strip()
        sale.prod_spec        = request.POST.get('prod_spec', '').strip()
        sale.customer         = request.POST.get('customer', '').strip()
        sale.colour           = request.POST.get('colour', 'White').strip()
        sale.order_no         = request.POST.get('order_no', '').strip()
        try:
            sale.initial_weight   = Decimal(request.POST.get('initial_weight') or '0') or None
        except Exception:
            sale.initial_weight   = None
        try:
            sale.processed_weight = Decimal(request.POST.get('processed_weight') or '0') or None
        except Exception:
            sale.processed_weight = None
        try:
            sale.unit_price = Decimal(request.POST.get('unit_price') or '0')
        except Exception:
            sale.unit_price = Decimal('0')
        try:
            sale.gst_rate = Decimal(request.POST.get('gst_rate') or '0')
        except Exception:
            sale.gst_rate = Decimal('0')
        ov_raw = request.POST.get('twine_price_overrides', '')
        if ov_raw:
            try:
                sale._price_overrides = json.loads(ov_raw)
            except (json.JSONDecodeError, TypeError):
                sale._price_overrides = {}
        cost_ov_raw = request.POST.get('cost_rate_overrides', '')
        if cost_ov_raw:
            try:
                sale._cost_rate_overrides = json.loads(cost_ov_raw)
            except (json.JSONDecodeError, TypeError):
                sale._cost_rate_overrides = {}
        rm_mode_raw = request.POST.get('raw_material_weight_mode', '')
        if rm_mode_raw:
            sale._raw_material_weight_mode = rm_mode_raw.strip().lower()
    else:
        try:
            sale = Sales.objects.get(pk=sales_key)
        except Sales.DoesNotExist:
            return JsonResponse({'success': False, 'error': 'Sale not found'}, status=404)
        rm_mode = request.GET.get('raw_material_weight_mode') or request.POST.get('raw_material_weight_mode')
        if rm_mode:
            sale._raw_material_weight_mode = rm_mode.strip().lower()

    data, error = _build_profit_loss_breakdown(sale)
    if error:
        return JsonResponse({'success': False, 'error': error})
    return JsonResponse({'success': True, **data})


def update_sale_twine_prices_api(request):
    """Persist manual twine price overrides for a saved sale and return fresh breakdown."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'})
    from .models import Sales
    sales_key = request.POST.get('sales_key')
    ov_raw = request.POST.get('twine_price_overrides', '')
    if not sales_key:
        return JsonResponse({'success': False, 'error': 'sales_key is required'})
    try:
        sale = Sales.objects.get(pk=sales_key)
    except (Sales.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'success': False, 'error': 'Sale not found'})
    try:
        overrides = json.loads(ov_raw) if ov_raw else {}
        if not isinstance(overrides, dict):
            overrides = {}
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'success': False, 'error': 'Invalid overrides JSON'})
    # Normalize: drop empty / zero values that equal current auto price? keep explicit; empty string means clear
    clean = {}
    for k, v in overrides.items():
        try:
            dv = Decimal(str(v))
            if dv < 0:
                continue
            clean[str(k).strip()] = str(dv.quantize(Decimal('0.01')))
        except Exception:
            continue
    sale.twine_price_overrides = json.dumps(clean) if clean else None
    sale._price_overrides = clean
    update_fields = ['twine_price_overrides', 'profit_loss', 'updated_at']

    cost_ov_raw = request.POST.get('cost_rate_overrides', None)
    if cost_ov_raw is not None:
        try:
            cost_overrides = json.loads(cost_ov_raw) if cost_ov_raw else {}
            if not isinstance(cost_overrides, dict):
                cost_overrides = {}
        except (json.JSONDecodeError, TypeError):
            return JsonResponse({'success': False, 'error': 'Invalid cost rate overrides JSON'})
        clean_rates = {}
        for k in ('processing', 'colour', 'packing', 'transport'):
            if k not in cost_overrides:
                continue
            try:
                dv = Decimal(str(cost_overrides[k]))
                if dv < 0:
                    continue
                clean_rates[k] = str(dv.quantize(Decimal('0.01')))
            except Exception:
                continue
        sale.cost_rate_overrides = json.dumps(clean_rates) if clean_rates else None
        sale._cost_rate_overrides = clean_rates
        update_fields.append('cost_rate_overrides')

    rm_mode_raw = request.POST.get('raw_material_weight_mode', None)
    if rm_mode_raw is not None and str(rm_mode_raw).strip() != '':
        mode = str(rm_mode_raw).strip().lower()
        if mode in ('init', 'proc'):
            sale.raw_material_weight_mode = mode
            sale._raw_material_weight_mode = mode
            update_fields.append('raw_material_weight_mode')

    data, error = _build_profit_loss_breakdown(sale)
    if error:
        return JsonResponse({'success': False, 'error': error})
    from decimal import Decimal as _Dec
    sale.profit_loss = _Dec(str(data['summary']['profit_loss']))
    sale.save(update_fields=update_fields)
    return JsonResponse({'success': True, **data})


# =======================
# Order Profit & Loss (mirrors Sales)
# =======================

def _order_weight_kg(order, cache=None):
    """Convert order quantity to kg. Bag uses CompanySettings.default_bag_weight if set."""
    from decimal import Decimal
    qty = Decimal(str(getattr(order, 'quantity', 0) or 0))
    unit = (getattr(order, 'quantity_unit', 'KG') or 'KG').strip()
    if unit.lower() == 'kg':
        return qty
    # Bag
    try:
        from .models import CompanySettings
        if cache is not None and 'bag_weight_kg' in cache:
            bag_w = cache['bag_weight_kg']
        else:
            cs = CompanySettings.objects.first()
            bag_w = Decimal(str(cs.default_bag_weight)) if cs and cs.default_bag_weight else Decimal('0')
            if cache is not None:
                cache['bag_weight_kg'] = bag_w
        if bag_w > 0:
            return qty * bag_w
    except Exception:
        pass
    # Fallback: treat quantity as kg if bag weight unknown
    return qty


def _order_spec_string(order):
    """Build a Specification-like string for PT lookup from the first OrderSpecification."""
    if hasattr(order, 'first_spec'):
        spec = order.first_spec
    else:
        try:
            prefetched = getattr(order, '_prefetched_objects_cache', {}).get('specifications')
            if prefetched is not None:
                spec = prefetched[0] if prefetched else None
            else:
                spec = order.specifications.first() if hasattr(order, 'specifications') else None
        except Exception:
            spec = None
    if spec and spec.mesh_size:
        return f"{spec.mesh_size}MM-{spec.mesh_depth or ''}MD-{spec.salvage or ''}Sel"
    # Try temp attributes set by APIs
    ms = getattr(order, '_mesh_size', None)
    if ms:
        return f"{ms}MM"
    return getattr(order, 'speification', '') or ''


def _build_order_profit_loss_breakdown(order, cache=None):
    """P&L breakdown for an Order (saved or unsaved) — same shape as sales breakdown."""
    from .models import MachineOperationalCost, AdditionalCost, ProcessingCost, Product, Purchase
    from decimal import Decimal

    def _d(v, default='0'):
        try:
            return str(round(Decimal(str(v)), 2))
        except Exception:
            return default

    try:
        weight = _order_weight_kg(order, cache)
        if not weight or weight <= 0:
            return None, 'No weight value on this order (quantity required)'
        if not getattr(order, 'prod_spec', None):
            return None, 'Prod.Spec is required to calculate profit/loss'

        from .models import Sales as _Sales
        fake = _Sales()
        fake.twine = getattr(order, 'twine', '')
        fake.prod_spec = getattr(order, 'prod_spec', '')
        fake.speification = _order_spec_string(order)
        fake.initial_weight = weight
        fake.processed_weight = weight
        fake.unit_price = getattr(order, 'unit_price', None)
        fake.gst_rate = getattr(order, 'gst_rate', None)
        if hasattr(order, '_price_overrides'):
            fake._price_overrides = order._price_overrides
        elif hasattr(order, '_twine_price_overrides'):
            fake._price_overrides = order._twine_price_overrides
        else:
            ov = getattr(order, 'twine_price_overrides', None)
            if ov:
                try:
                    fake._price_overrides = json.loads(ov) if isinstance(ov, str) else ov
                except Exception:
                    pass

        # Cost-rate overrides (processing/colour/packing/transport)
        if hasattr(order, '_cost_rate_overrides'):
            fake._cost_rate_overrides = order._cost_rate_overrides
        else:
            cov = getattr(order, 'cost_rate_overrides', None)
            if cov:
                try:
                    fake._cost_rate_overrides = json.loads(cov) if isinstance(cov, str) else cov
                except Exception:
                    pass

        data, error = _build_profit_loss_breakdown(fake, cache)
        if error or not data:
            return None, error

        # Adjust revenue for order GST-included flag if needed:
        # _build_profit_loss_breakdown assumes unit_price excl GST + gst_rate.
        # If order is_gst_included, total_revenue should be price*weight (already incl).
        if getattr(order, 'is_gst_included', False):
            unit_price = Decimal(str(order.unit_price)) if getattr(order, 'unit_price', None) else Decimal('0')
            gst_rate = Decimal(str(getattr(order, 'gst_rate', 0) or 0))
            total_rev = unit_price * weight
            if gst_rate > 0:
                base_rev = total_rev / (Decimal('1') + gst_rate / Decimal('100'))
                gst_amt = total_rev - base_rev
            else:
                base_rev = total_rev
                gst_amt = Decimal('0')
            total_cost = Decimal(str(data['summary']['total_cost']))
            profit = total_rev - total_cost
            ppk = profit / weight if weight else Decimal('0')
            mc = data.get('machine_cost') or {}
            req_days = Decimal(str(mc.get('sale_required_days') or data['production_tracker'].get('required_days') or '1'))
            ppd = profit / req_days if req_days else Decimal('0')
            data['summary'].update({
                'base_revenue': _d(base_rev),
                'gst_amount': _d(gst_amt),
                'total_revenue': _d(total_rev),
                'profit_loss': _d(profit),
                'profit_per_kg': _d(ppk),
                'profit_per_day': _d(ppd),
                'profit_loss_pct': _d((profit / total_rev * 100) if total_rev else 0),
                'is_profit': profit > 0,
            })

        # Remap sale info to order fields for the shared frontend template
        data['sale'] = {
            'order_no': getattr(order, 'order_number', ''),
            'customer': getattr(order, 'customer', ''),
            'twine': getattr(order, 'twine', ''),
            'speification': _order_spec_string(order),
            'prod_spec': getattr(order, 'prod_spec', ''),
            'colour': getattr(order, '_colour', 'White'),
            'init_weight': _d(weight),
            'proc_weight': _d(weight),
            'weight_label': 'Wt (Qty)',
            'weight': _d(weight),
            'weight_used': 'Qty Wt',
            'unit_price': _d(getattr(order, 'unit_price', 0) or 0),
            'gst_rate': _d(getattr(order, 'gst_rate', 0) or 0),
            'is_gst_included': bool(getattr(order, 'is_gst_included', False)),
        }
        return data, None
    except Exception as e:
        return None, str(e)


def calculate_order_profit_loss(order):
    from decimal import Decimal
    if not getattr(order, 'prod_spec', None):
        return None
    try:
        data, error = _build_order_profit_loss_breakdown(order)
        if error or not data:
            return None
        return Decimal(str(data['summary']['profit_loss']))
    except Exception as e:
        print(f"Error calculating order profit/loss: {e}")
        return None


def order_calculate_profit_loss_api(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'})
    try:
        from .models import Order
        from decimal import Decimal
        temp = Order()
        temp.twine = request.POST.get('twine', '')
        temp.unit_price = Decimal(request.POST.get('unit_price') or 0)
        temp.unit_price = temp.unit_price or None
        temp.quantity = Decimal(request.POST.get('quantity') or 0)
        temp.quantity_unit = request.POST.get('quantity_unit', 'KG')
        temp.prod_spec = request.POST.get('prod_spec', '')
        temp.gst_rate = Decimal(request.POST.get('gst_rate') or 0) or None
        temp.is_gst_included = request.POST.get('is_gst_included') in ('true', 'True', '1', 'on')
        temp._mesh_size = request.POST.get('mesh_size', '')
        ov_raw = request.POST.get('twine_price_overrides', '')
        if ov_raw:
            try:
                temp._price_overrides = json.loads(ov_raw)
            except (json.JSONDecodeError, TypeError):
                pass
        cost_ov_raw = request.POST.get('cost_rate_overrides', '')
        if cost_ov_raw:
            try:
                temp._cost_rate_overrides = json.loads(cost_ov_raw)
            except (json.JSONDecodeError, TypeError):
                pass
        pl = calculate_order_profit_loss(temp)
        ppk = ppd = None
        if pl is not None:
            data, _ = _build_order_profit_loss_breakdown(temp)
            if data:
                ppk = Decimal(str(data['summary']['profit_per_kg']))
                ppd = Decimal(str(data['summary']['profit_per_day']))
        return JsonResponse({'success': True,
                             'profit_loss': str(pl) if pl is not None else None,
                             'profit_per_kg': str(ppk) if ppk is not None else None,
                             'profit_per_day': str(ppd) if ppd is not None else None})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


def order_profit_loss_detail_api(request, order_key=None):
    from .models import Order
    from decimal import Decimal
    if request.method == 'POST':
        order = Order()
        order.order_number = request.POST.get('order_number', '').strip() or 'NA'
        order.customer = request.POST.get('customer', '').strip()
        order.twine = request.POST.get('twine', '').strip()
        order.prod_spec = request.POST.get('prod_spec', '').strip()
        order._mesh_size = request.POST.get('mesh_size', '').strip()
        try:
            order.quantity = Decimal(request.POST.get('quantity') or '0')
        except Exception:
            order.quantity = Decimal('0')
        order.quantity_unit = request.POST.get('quantity_unit', 'KG')
        try:
            order.unit_price = Decimal(request.POST.get('unit_price') or '0') or None
        except Exception:
            order.unit_price = None
        try:
            order.gst_rate = Decimal(request.POST.get('gst_rate') or '0') or None
        except Exception:
            order.gst_rate = None
        order.is_gst_included = request.POST.get('is_gst_included') in ('true', 'True', '1', 'on', 'True')
        ov_raw = request.POST.get('twine_price_overrides', '')
        if ov_raw:
            try:
                order._price_overrides = json.loads(ov_raw)
            except (json.JSONDecodeError, TypeError):
                pass
        cost_ov_raw = request.POST.get('cost_rate_overrides', '')
        if cost_ov_raw:
            try:
                order._cost_rate_overrides = json.loads(cost_ov_raw)
            except (json.JSONDecodeError, TypeError):
                pass
    else:
        try:
            order = Order.objects.get(pk=order_key)
        except Order.DoesNotExist:
            return JsonResponse({'success': False, 'error': 'Order not found'}, status=404)
    data, error = _build_order_profit_loss_breakdown(order)
    if error:
        return JsonResponse({'success': False, 'error': error})
    return JsonResponse({'success': True, **data})


def order_update_twine_prices_api(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'})
    from .models import Order
    order_key = request.POST.get('order_key') or request.POST.get('sales_key')
    ov_raw = request.POST.get('twine_price_overrides', '')
    if not order_key:
        return JsonResponse({'success': False, 'error': 'order_key is required'})
    try:
        order = Order.objects.get(pk=order_key)
    except (Order.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'success': False, 'error': 'Order not found'})
    try:
        overrides = json.loads(ov_raw) if ov_raw else {}
        if not isinstance(overrides, dict):
            overrides = {}
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'success': False, 'error': 'Invalid overrides JSON'})
    clean = {}
    for k, v in overrides.items():
        try:
            dv = Decimal(str(v))
            if dv < 0:
                continue
            clean[str(k).strip()] = str(dv.quantize(Decimal('0.01')))
        except Exception:
            continue
    order.twine_price_overrides = json.dumps(clean) if clean else None
    order._price_overrides = clean
    update_fields = ['twine_price_overrides', 'profit_loss', 'updated_at']

    cost_ov_raw = request.POST.get('cost_rate_overrides', None)
    if cost_ov_raw is not None:
        try:
            cost_overrides = json.loads(cost_ov_raw) if cost_ov_raw else {}
            if not isinstance(cost_overrides, dict):
                cost_overrides = {}
        except (json.JSONDecodeError, TypeError):
            return JsonResponse({'success': False, 'error': 'Invalid cost rate overrides JSON'})
        clean_rates = {}
        for k in ('processing', 'colour', 'packing', 'transport'):
            if k not in cost_overrides:
                continue
            try:
                dv = Decimal(str(cost_overrides[k]))
                if dv < 0:
                    continue
                clean_rates[k] = str(dv.quantize(Decimal('0.01')))
            except Exception:
                continue
        order.cost_rate_overrides = json.dumps(clean_rates) if clean_rates else None
        order._cost_rate_overrides = clean_rates
        update_fields.append('cost_rate_overrides')

    data, error = _build_order_profit_loss_breakdown(order)
    if error or not data:
        return JsonResponse({'success': False, 'error': error})
    from decimal import Decimal as _Dec
    order.profit_loss = _Dec(str(data['summary']['profit_loss']))
    order.save(update_fields=update_fields)
    return JsonResponse({'success': True, **data})


def sales_entry(request):
    sales_list = Sales.objects.all().order_by('-sales_entry_date', '-order_no')
    products = Product.objects.all()
    parties = Parties.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "delete":
            sales_key = request.POST.get("sales_key")
            if sales_key:
                Sales.objects.filter(sales_key=sales_key).delete()
                messages.success(request, "Sale deleted successfully.")
            return redirect('sales_entry')

        if action == "delete_cart_items":
            sales_keys = request.POST.get("sales_keys")
            if sales_keys:
                try:
                    sales_key_list = json.loads(sales_keys)
                    if sales_key_list:
                        Sales.objects.filter(sales_key__in=sales_key_list).delete()
                except (json.JSONDecodeError, TypeError):
                    pass
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'ok'})
            return redirect('sales_entry')

        drafts_raw = request.POST.get("drafts_data")

        if not drafts_raw and request.content_type == 'application/json':
            try:
                body = json.loads(request.body)
                drafts_raw = body.get('drafts_data')
            except (json.JSONDecodeError, AttributeError):
                drafts_raw = None

        saved_count = 0
        if drafts_raw:
            if isinstance(drafts_raw, str):
                try:
                    entries = json.loads(drafts_raw)
                    if not isinstance(entries, list):
                        entries = []
                except json.JSONDecodeError:
                    entries = []
            else:
                entries = drafts_raw if isinstance(drafts_raw, list) else []

            now = datetime.now()
            order_nos = []
            entry_sales_keys = []
            edit_mode = request.POST.get('edit_mode', 'single_edit')
            
            for entry in entries:
                twine = (entry.get("twine") or "").strip()
                if not twine:
                    continue
                ono = entry.get("order_no") or ""
                if ono:
                    order_nos.append(ono)
                sk = entry.get('sales_key')
                if sk:
                    entry_sales_keys.append(sk)

            if edit_mode == 'group_edit' and order_nos:
                Sales.objects.filter(order_no__in=order_nos).delete()
            elif edit_mode == 'single_edit' and entry_sales_keys:
                Sales.objects.filter(sales_key__in=entry_sales_keys).delete()

            for entry in entries:
                twine = (entry.get("twine") or "").strip()
                if not twine:
                    continue

                # Check if invoice_no is provided for update
                updated_invoice_no = None
                if entry.get("invoice_no"):
                    updated_invoice_no = str(entry.get("invoice_no")).strip()

                obj = Sales()

                obj.order_no = entry.get("order_no") or ""
                obj.invoice_no = entry.get("invoice_no") or ""
                obj.sales_entry_date = parse_date(entry.get("sales_entry_date")) or now.strftime('%Y-%m-%d')
                obj.customer = entry.get("customer") or ""
                obj.twine = twine
                obj.speification = entry.get("speification") or ""
                obj.prod_spec = entry.get("prod_spec") or ""
                obj.colour = entry.get("colour") or "White"
                obj.piece_weight = entry.get("piece_weight") or ""
                raw_pc = entry.get("piece_count")
                if raw_pc is not None and str(raw_pc).strip():
                    obj.piece_count = int(str(raw_pc).strip())
                else:
                    obj.piece_count = None
                obj.initial_weight = entry.get("initial_weight") or None
                obj.processed_weight = entry.get("processed_weight") or None
                obj.unit_price = entry.get("unit_price") or None
                obj.gst_rate = entry.get("gst_rate") or None
                obj.total_amount = entry.get("total_amount") or None
                obj.delivery_date = parse_date(entry.get("delivery_date"))
                obj.status = entry.get("status") or "ON_HOLD_PROCESSING"
                obj.payment_date = parse_date(entry.get("payment_date"))
                obj.remarks = entry.get("remarks") or ""
                ov = entry.get("twine_price_overrides")
                if isinstance(ov, dict) and ov:
                    obj.twine_price_overrides = json.dumps(ov)
                    obj._price_overrides = ov
                elif isinstance(ov, str) and ov.strip():
                    obj.twine_price_overrides = ov
                    try:
                        obj._price_overrides = json.loads(ov)
                    except (json.JSONDecodeError, TypeError):
                        pass
                else:
                    obj.twine_price_overrides = None
                cost_ov = entry.get("cost_rate_overrides")
                if isinstance(cost_ov, dict) and cost_ov:
                    obj.cost_rate_overrides = json.dumps(cost_ov)
                    obj._cost_rate_overrides = cost_ov
                elif isinstance(cost_ov, str) and cost_ov.strip():
                    obj.cost_rate_overrides = cost_ov
                    try:
                        obj._cost_rate_overrides = json.loads(cost_ov)
                    except (json.JSONDecodeError, TypeError):
                        pass
                else:
                    obj.cost_rate_overrides = None
                rm_mode = entry.get("raw_material_weight_mode")
                if isinstance(rm_mode, str) and rm_mode.strip().lower() in ('init', 'proc'):
                    obj.raw_material_weight_mode = rm_mode.strip().lower()
                else:
                    obj.raw_material_weight_mode = 'init'
                obj.created_at = now
                obj.updated_at = now

                # Calculate profit/loss
                obj.profit_loss = calculate_profit_loss(obj)

                # Allow invoice_no to be updated on existing sales
                if updated_invoice_no:
                    obj.invoice_no = updated_invoice_no

                obj.save()
                saved_count += 1

            if saved_count:
                messages.success(request, f"{saved_count} sale(s) saved successfully.")
        else:
            messages.error(request, "No sales data received.")

        if request.content_type == 'application/json':
            return JsonResponse({'saved_count': saved_count})
        return redirect('sales_entry')

    sales_json = []
    for s in sales_list:
        # Check if invoice_no is provided for update (in the context of the form)
        # We need to check if this specific sale is being updated
        updated_invoice_no = None
        
        # If the sale has an invoice_no that is not empty, use it
        if s.invoice_no:
            updated_invoice_no = s.invoice_no
        
        # Build the sales JSON with updated invoice_no support
        sales_json.append({
            'sales_key': s.sales_key,
            'order_no': s.order_no,
            'invoice_no': updated_invoice_no or s.invoice_no or '',
            'sales_entry_date': str(s.sales_entry_date) if s.sales_entry_date else '',
            'customer': s.customer or '',
            'twine': s.twine or '',
            'speification': s.speification or '',
            'prod_spec': getattr(s, 'prod_spec', '') or '',
            'colour': s.colour or 'White',
            'piece_weight': s.piece_weight or '',
            'piece_count': s.piece_count,
            'initial_weight': str(s.initial_weight) if s.initial_weight else '',
            'processed_weight': str(s.processed_weight) if s.processed_weight else '',
            'unit_price': str(s.unit_price) if s.unit_price else '',
            'gst_rate': str(s.gst_rate) if s.gst_rate else '',
            'total_amount': str(s.total_amount) if s.total_amount else '',
            'delivery_date': str(s.delivery_date) if s.delivery_date else '',
            'status': s.status or 'PENDING',
            'payment_date': str(s.payment_date) if s.payment_date else '',
            'remarks': s.remarks or '',
            'profit_loss': str(s.profit_loss) if s.profit_loss is not None else '',
            'twine_price_overrides': getattr(s, 'twine_price_overrides', None) or '',
            'cost_rate_overrides': getattr(s, 'cost_rate_overrides', None) or '',
            'raw_material_weight_mode': getattr(s, 'raw_material_weight_mode', None) or 'init',
            'profit_per_kg': (
                str(round(s.profit_loss / (s.processed_weight or s.initial_weight), 2))
                if s.profit_loss is not None and (s.processed_weight or s.initial_weight)
                else ''
            ),
        })
    # ── Values for the trailing "Twine" and "Profit/Loss" columns ─────────
    # Computed with the same routine that powers the Profit & Loss Breakdown
    # window, so the table figures always match the breakdown.
    pl_cache = {}
    for s in sales_list:
        pl_data, pl_error = _build_profit_loss_breakdown(s, pl_cache)
        if pl_data and not pl_error:
            s.pl_twine_breakdown = '|'.join(
                '{}({})'.format(row['material_code'], row['twine_for_sale'])
                for row in pl_data['twine_materials']['rows']
            )
            s.pl_twine_rows = [
                {'code': row['material_code'], 'kg': row['twine_for_sale']}
                for row in pl_data['twine_materials']['rows']
            ]
            # Values shown in the Profit/Loss cell: label, per-kg, per-day and
            # total. Taken from the same breakdown so the cell and the P&L
            # window always agree.
            pl_value = Decimal(str(pl_data['summary']['profit_loss']))
            s.pl_profit_loss = pl_value
            s.pl_profit_per_kg = Decimal(str(pl_data['summary']['profit_per_kg']))
            s.pl_profit_per_day = Decimal(str(pl_data['summary']['profit_per_day']))
        else:
            s.pl_twine_breakdown = ''
            s.pl_twine_rows = []
            # Fall back to the stored total when the live breakdown is
            # unavailable; per-kg/day simply won't be shown.
            s.pl_profit_loss = None
            s.pl_profit_per_kg = None
            s.pl_profit_per_day = None
            if s.profit_loss is not None:
                s.pl_profit_loss = Decimal(str(s.profit_loss))
                pl_weight = s.processed_weight or s.initial_weight
                if pl_weight:
                    s.pl_profit_per_kg = (s.pl_profit_loss / Decimal(str(pl_weight))).quantize(Decimal('0.01'))
    pl_by_key = {s.sales_key: s for s in sales_list}
    for item in sales_json:
        s = pl_by_key.get(item['sales_key'])
        if s is None:
            continue
        item['pl_twine_rows'] = s.pl_twine_rows
        item['pl_profit_loss'] = str(s.pl_profit_loss) if s.pl_profit_loss is not None else ''
        item['pl_profit_per_kg'] = str(s.pl_profit_per_kg) if s.pl_profit_per_kg is not None else ''
        item['pl_profit_per_day'] = str(s.pl_profit_per_day) if s.pl_profit_per_day is not None else ''
    from .models import ProductionTracker
    _pt_rows = pl_cache.get('pt_all_rows')
    if _pt_rows is not None:
        production_trackers = [
            {
                'pt_key': _pt.pt_key,
                'product': _pt.product,
                'system_spec': _pt.system_spec,
                'user_spec': _pt.user_spec,
                'mm': _pt.mm,
            }
            for _pt in _pt_rows
        ]
    else:
        production_trackers = list(ProductionTracker.objects.all().values('pt_key', 'product', 'system_spec', 'user_spec', 'mm'))
    return render(request, 'marania_invoice_app/sales_entry.html', {
        'sales': sales_list,
        'sales_json': json.dumps(sales_json),
        'products': products,
        'parties': parties,
        'production_trackers': json.dumps(production_trackers, default=str),
    })


def submit_invoice_from_spec(request):
    """Parse invoice specification and auto-create invoices for each customer."""
    if request.method == 'POST':
        try:
            import re
            from decimal import Decimal, ROUND_HALF_UP
            from datetime import date

            data = json.loads(request.body)
            spec_text = data.get('spec_text', '')

            if not spec_text:
                return JsonResponse({'success': False, 'error': 'No specification text provided'})

            # Parse the specification text
            lines = spec_text.strip().split('\n')
            customer_groups = {}
            current_customer = None
            product_dict = get_product_dict()

            for line in lines:
                line = line.strip()
                if not line:
                    continue

                # Check if line starts with a number followed by "Customer:"
                if re.match(r'^\d+\.\s+Customer:', line):
                    # Extract customer code and name
                    parts = line.split(':', 1)
                    if len(parts) == 2:
                        customer_info = parts[1].strip()
                        current_customer = customer_info
                        customer_groups[current_customer] = []
                elif current_customer and line:
                    # This is a specification line for the current customer
                    # Format: TWINE CODE/MM/MD/PROCESSED WEIGHT/PRICE/COLOUR
                    spec_parts = line.split('/')
                    if len(spec_parts) >= 6:
                        customer_groups[current_customer].append({
                            'twine_code': spec_parts[0].strip(),
                            'mm': spec_parts[1].strip(),
                            'md': spec_parts[2].strip(),
                            'processed_weight': spec_parts[3].strip(),
                            'price': spec_parts[4].strip(),
                            'colour': spec_parts[5].strip()
                        })

            # Create invoices for each customer
            created_invoices = []
            settings = CompanySettings.objects.get(id=1)

            for customer_info, items in customer_groups.items():
                if not items:
                    continue

                # Parse customer code (e.g., "AN-ASIAN NETS" -> code="AN", name="ASIAN NETS")
                customer_parts = customer_info.split('-', 1)
                customer_code = customer_parts[0].strip() if len(customer_parts) > 1 else customer_info
                customer_name = customer_parts[1].strip() if len(customer_parts) > 1 else customer_info

                # Get customer details from Parties model
                party = Parties.objects.filter(code=customer_code).first()
                if not party:
                    continue

                # Get next invoice number - auto genreated code disabled as its not working as expected
                #current_invoice_num = settings.current_invoice_number
                #invoice_number = f"INV-{current_invoice_num:04d}"

                next_invoice_number = get_next_invoice_number()
                formatted_number = f"{int(next_invoice_number):04d}"
                invoice_number =  company_settings.invoice_prefix + "-" + formatted_number + "-" + company_settings.finance_year


                # Create invoice
                invoice = Invoice.objects.create(
                    invoice_date=date.today(),
                    invoice_number=invoice_number,
                    customer_code=party.code,
                    customer_name=party.name,
                    customer_gst=party.gst or '',
                    customer_address=party.address_bill_to or '',
                    customer_contact=party.phone or '',
                    customer_email=party.email or '',
                    ship_to_customer_code=party.code,
                    ship_to_customer_name=party.name,
                    ship_to_customer_gst=party.gst or '',
                    ship_to_customer_address=party.address_ship_to or party.address_bill_to or '',
                    ship_to_customer_contact=party.phone or '',
                    ship_to_customer_email=party.email or '',
                    payment_status='Pending',
                    remark='Auto-generated from Sales Invoice Specification'
                )

                # Get default transportation (from pre-configured PartyTransportationDetail)
                default_link = (
                    PartyTransportationDetail.objects
                    .filter(party_id=party.code, is_default_transport=True)
                    .select_related('transportation_detail')
                    .first()
                )
                default_transport = default_link.transportation_detail if default_link else None
                if default_transport:
                    invoice.dispatched_through = default_transport.transporter_name or ''
                    invoice.destination = default_transport.delivery_place or ''
                    invoice.vehicle_name_number = " ".join(
                        x for x in [(default_transport.vehicle_type or '').strip(), (default_transport.vehicle_number or '').strip()] if x
                    )
                    invoice.transporter_gst = default_transport.transporter_gst or ''
                    invoice.save()

                # Create invoice items
                invoice_items = []
                total_quantity = Decimal('0.00')
                subtotal = Decimal('0.00')

                for item in items:
                    # Build specification from parts
                    #spec_text = #f"{item['mm']}MM-{item['md']}MD"
                    spec_text = f"{item['twine_code']}/{item['mm']}/{item['md']}/{item['processed_weight']}/{item['price']}/{item['colour']}"
                    product_description = product_dict[item['twine_code']]
                    product_description = product_description["display_name"]
                    product_description = f"{product_description}-{item['mm']}MM/{item['md']}MD"
                    item_colour = (item['colour']).upper()
                    if item_colour:
                        product_description = f"{product_description}/{item_colour}"

                    quantity = Decimal(item['processed_weight'] or '0')
                    price = Decimal(item['price'] or '0')
                    colour = (item.get('colour') or '').upper() # item['colour'] or ''

                    # Calculate GST
                    if party.is_within_state:
                        gst_rate = (settings.cgst or 0) + (settings.sgst or 0)
                    else:
                        gst_rate = settings.igst or 0

                    item_total = quantity * price
                    gst_amount = item_total * (Decimal(str(gst_rate)) / Decimal('100'))
                    item_total_with_gst = item_total + gst_amount

                    invoice_items.append(InvoiceItem(
                        invoice=invoice,
                        item_spec=spec_text,
                        item_code=item['twine_code'],
                        item_description= product_description, 
                        item_mesh_size=item['mm'],
                        item_mesh_depth=item['md'],
                        item_quantity=str(quantity),
                        item_price=str(price),
                        item_colour=colour,
                        item_hsn_code='',
                        item_gst_amount=str(gst_amount),
                        item_total_with_gst=str(item_total_with_gst)
                    ))

                    total_quantity += quantity
                    subtotal += item_total

                # Bulk create invoice items
                if invoice_items:
                    InvoiceItem.objects.bulk_create(invoice_items)

                # Calculate totals
                total_gst = subtotal * (Decimal(str(gst_rate)) / Decimal('100'))
                gross_total = subtotal + total_gst
                rounded_total = gross_total.quantize(Decimal('1'), rounding=ROUND_HALF_UP)
                round_off = rounded_total - gross_total
                gross_total = rounded_total

                # Update invoice with totals
                invoice.quantity_total = total_quantity
                invoice.subtotal = subtotal
                invoice.cgst_amount = total_gst / 2 if party.is_within_state else Decimal('0.00')
                invoice.sgst_amount = total_gst / 2 if party.is_within_state else Decimal('0.00')
                invoice.igst_amount = total_gst if not party.is_within_state else Decimal('0.00')
                invoice.round_off = round_off
                invoice.gross_total = gross_total
                invoice.save()

                # Increment invoice number
                settings.current_invoice_number += 1
                settings.save()

                created_invoices.append({
                    'invoice_number': invoice_number,
                    'customer': customer_name,
                    'items_count': len(items)
                })

            return JsonResponse({
                'success': True,
                'message': f'Successfully created {len(created_invoices)} invoices',
                'invoices': created_invoices
            })

        except Exception as e:
            import traceback
            return JsonResponse({'success': False, 'error': str(e), 'traceback': traceback.format_exc()})

    return JsonResponse({'success': False, 'error': 'Invalid request method'})


def copy_order_to_sales(request, order_key):
    try:
        order = Order.objects.prefetch_related('specifications').get(order_key=order_key)
    except Order.DoesNotExist:
        messages.error(request, "Order not found.")
        return redirect('order_entry')

    specs = order.specifications.all()
    if not specs:
        messages.error(request, "No specifications found for this order.")
        return redirect('order_entry')

    # Generate base sequence from max existing sales_sequence
    base_seq = (Sales.objects.aggregate(max_seq=Max('sales_sequence'))['max_seq'] or 0) + 1
    created_count = 0

    for index, spec in enumerate(specs, start=1):
        seq = base_seq + index - 1

        mesh_size = spec.mesh_size if spec else ''
        mesh_depth = spec.mesh_depth if spec else ''
        salvage = spec.salvage if spec else ''
        md_disp = mesh_depth if mesh_depth and 'MD' in mesh_depth.upper() else (mesh_depth + 'MD' if mesh_depth else '')
        sal_disp = salvage if salvage and 'SEL' in salvage.upper() else (salvage + 'Sel' if salvage else '')
        spec_text = f"{mesh_size}MM-{md_disp}-{sal_disp}" if mesh_size or md_disp or sal_disp else ""

        # Determine GST rate from party/company settings
        party = Parties.objects.filter(code=order.customer).first()
        settings = CompanySettings.objects.get(id=1)
        if party and party.is_within_state:
            gst_rate = (settings.cgst or 0) + (settings.sgst or 0)
        else:
            gst_rate = settings.igst or 0

        # Calculate unit price (exclude GST if is_gst_included)
        unit_price = order.unit_price
        if order.is_gst_included and order.unit_price and gst_rate:
            unit_price = round(order.unit_price / (1 + gst_rate / 100), 2)

        sales = Sales(
            sales_sequence=seq,
            order_no=order.order_number or f"{order.twine}-{seq}",
            sales_entry_date=now.strftime('%Y-%m-%d'),
            customer=order.customer or "",
            twine=order.twine or "",
            speification=spec_text,
            colour=spec.colour if spec else "White",
            piece_weight=spec.piece_weight if spec else "",
            piece_count=spec.no_of_pcs if spec else None,
            unit_price=unit_price,
            gst_rate=gst_rate,
            status='ON_HOLD_PROCESSING',
        )
        sales.save()
        created_count += 1


def copy_orders_to_sales(request):
    if request.method == 'POST':
        import json
        try:
            data = json.loads(request.body)
            order_keys = data.get('order_keys', [])
        except (json.JSONDecodeError, TypeError):
            order_keys = request.POST.getlist('order_keys')

        if not order_keys:
            messages.error(request, "No orders selected.")
            return redirect('order_entry')

        copied_count = 0
        for ok in order_keys:
            try:
                order = Order.objects.prefetch_related('specifications').get(order_key=ok)
            except Order.DoesNotExist:
                continue

            specs = order.specifications.all()
            if not specs:
                continue

            # Generate base sequence from max existing sales_sequence
            base_seq = (Sales.objects.aggregate(max_seq=Max('sales_sequence'))['max_seq'] or 0) + 1

            for index, spec in enumerate(specs, start=1):
                seq = base_seq + index - 1

                mesh_size = spec.mesh_size if spec else ''
                mesh_depth = spec.mesh_depth if spec else ''
                salvage = spec.salvage if spec else ''
                md_disp = mesh_depth if mesh_depth and 'MD' in mesh_depth.upper() else (mesh_depth + 'MD' if mesh_depth else '')
                sal_disp = salvage if salvage and 'SEL' in salvage.upper() else (salvage + 'Sel' if salvage else '')
                spec_text = f"{mesh_size}MM-{md_disp}-{sal_disp}" if mesh_size or md_disp or sal_disp else ""

                now = datetime.now()

                party = Parties.objects.filter(code=order.customer).first()
                settings = CompanySettings.objects.get(id=1)
                if party and party.is_within_state:
                    gst_rate = (settings.cgst or 0) + (settings.sgst or 0)
                else:
                    gst_rate = settings.igst or 0

                unit_price = order.unit_price
                if order.is_gst_included and order.unit_price and gst_rate:
                    unit_price = round(order.unit_price / (1 + gst_rate / 100), 2)

                sales = Sales(
                    sales_sequence=seq,
                    order_no=order.order_number or f"{order.twine}-{seq}",
                    sales_entry_date=now.strftime('%Y-%m-%d'),
                    customer=order.customer or "",
                    twine=order.twine or "",
                    speification=spec_text,
                    prod_spec=order.prod_spec or "",
                    colour=spec.colour if spec else "White",
                    piece_weight=spec.piece_weight if spec else "",
                    piece_count=spec.no_of_pcs if spec else None,
                    unit_price=unit_price,
                    gst_rate=gst_rate,
                    status='ON_HOLD_PROCESSING',
                )
                sales.save()
                copied_count += 1

        messages.success(request, f"{copied_count} order(s) copied to Sales successfully.")
    return redirect('order_entry')


def purchase_entry(request):
    purchases = Purchase.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete":
            pk = request.POST.get("purchase_key")
            if pk:
                Purchase.objects.filter(purchase_key=pk).delete()
                messages.success(request, "Purchase deleted successfully.")
            return redirect('purchase_entry')

        drafts_raw = request.POST.get("drafts_data")
        saved_count = 0
        if drafts_raw:
            try:
                entries = json.loads(drafts_raw)
                if not isinstance(entries, list):
                    entries = []
            except json.JSONDecodeError:
                entries = []

            for entry in entries:
                vendor = (entry.get("vendor") or "").strip()
                if not vendor:
                    continue

                subtotal = entry.get("subtotal") or 0
                gst_percent = entry.get("gst_percent") or 0
                gst_amount = entry.get("gst_amount") or 0
                total_amount = entry.get("total_amount") or 0
                amount_paid = entry.get("amount_paid") or 0
                try:
                    subtotal = float(subtotal)
                    gst_percent = float(gst_percent)
                    gst_amount = float(gst_amount)
                    total_amount = float(total_amount)
                    amount_paid = float(amount_paid)
                except (ValueError, TypeError):
                    subtotal = gst_amount = total_amount = amount_paid = 0

                balance = round(total_amount - amount_paid, 2)
                payment_status = entry.get("payment_status") or "PENDING"
                if total_amount > 0 and round(amount_paid, 2) >= round(total_amount, 2):
                    payment_status = "PAID"
                elif amount_paid > 0:
                    payment_status = "PARTIALLY_PAID"

                purchase_key = entry.get("purchase_key") or ""
                if purchase_key:
                    Purchase.objects.filter(purchase_key=purchase_key).update(
                        invoice_no=entry.get("invoice_no") or "",
                        delivery_date=entry.get("delivery_date") or None,
                        payment_date=entry.get("payment_date") or None,
                        vendor=vendor,
                        is_twine=entry.get("is_twine") in (True, "True", "true", "on"),
                        material=entry.get("material") or "",
                        material_code=entry.get("material_code") or "",
                        order_description=entry.get("order_description") or "",
                        quantity_weight=entry.get("quantity_weight") or None,
                        unit=entry.get("unit") or "KG",
                        unit_price=entry.get("unit_price") or None,
                        subtotal=subtotal,
                        gst_percent=gst_percent,
                        gst_amount=gst_amount,
                        total_amount=total_amount,
                        amount_paid=amount_paid,
                        payment_status=payment_status,
                        balance=balance,
                        comments=entry.get("comments") or "",
                    )
                else:
                    Purchase.objects.create(
                        invoice_no=entry.get("invoice_no") or "",
                        delivery_date=entry.get("delivery_date") or None,
                        payment_date=entry.get("payment_date") or None,
                        vendor=vendor,
                        is_twine=entry.get("is_twine") in (True, "True", "true", "on"),
                        material=entry.get("material") or "",
                        material_code=entry.get("material_code") or "",
                        order_description=entry.get("order_description") or "",
                        quantity_weight=entry.get("quantity_weight") or None,
                        unit=entry.get("unit") or "KG",
                        unit_price=entry.get("unit_price") or None,
                        subtotal=subtotal,
                        gst_percent=gst_percent,
                        gst_amount=gst_amount,
                        total_amount=total_amount,
                        amount_paid=amount_paid,
                        payment_status=payment_status,
                        balance=balance,
                        comments=entry.get("comments") or "",
                    )
                saved_count += 1

        if saved_count:
            messages.success(request, f'{saved_count} purchase(s) saved successfully.')
        return redirect('purchase_entry')

    parties = Parties.objects.all()
    materials = Materials.objects.all()
    materials_list = list(Purchase.objects.exclude(material__isnull=True).exclude(material='').values_list('material', flat=True).distinct().order_by('material'))
    purchases_json = json.dumps(list(purchases.values(
        'purchase_key', 'invoice_no', 'delivery_date', 'payment_date', 'vendor',
        'is_twine', 'material', 'material_code', 'order_description', 'quantity_weight', 'unit',
        'unit_price', 'subtotal', 'gst_percent', 'gst_amount', 'total_amount',
        'amount_paid', 'payment_status', 'balance', 'comments',
    )), default=str)

    context = {
        "purchases": purchases,
        "purchases_json": purchases_json,
        "parties": parties,
        "materials": materials,
        "materials_list": materials_list,
    }
    return render(request, "marania_invoice_app/purchase_entry.html", context)


def payment_receipt_entry(request):
    receipts = PaymentReceipt.objects.all()
    parties = Parties.objects.all()
    invoices = Invoice.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete":
            pk = request.POST.get("payment_id")
            if pk:
                PaymentReceipt.objects.filter(payment_id=pk).delete()
                messages.success(request, "Payment receipt deleted.")
            return redirect('payment_receipt_entry')

        drafts_raw = request.POST.get("drafts_data")
        if not drafts_raw and request.content_type == 'application/json':
            try:
                body = json.loads(request.body)
                drafts_raw = body.get('drafts_data')
            except (json.JSONDecodeError, AttributeError):
                drafts_raw = None

        saved_count = 0
        if drafts_raw:
            if isinstance(drafts_raw, str):
                try:
                    entries = json.loads(drafts_raw)
                    if not isinstance(entries, list):
                        entries = []
                except json.JSONDecodeError:
                    entries = []
            else:
                entries = drafts_raw if isinstance(drafts_raw, list) else []

            now = datetime.now()
            today_str = now.strftime('%Y%m%d')
            base = f'RCPT-{today_str}-'
            batch_seq = 0
            for entry in entries:
                customer = (entry.get("customer") or "").strip()
                if not customer:
                    continue

                pk = entry.get("payment_id")
                if pk is not None:
                    pk = str(pk).strip()
                else:
                    pk = ""
                is_update = bool(pk)

                if is_update:
                    try:
                        obj = PaymentReceipt.objects.get(payment_id=pk)
                    except PaymentReceipt.DoesNotExist:
                        obj = PaymentReceipt()
                else:
                    obj = PaymentReceipt()

                # Always generate receipt_no server-side for new records
                if is_update and (entry.get("receipt_no") or "").strip():
                    obj.receipt_no = entry.get("receipt_no").strip()
                else:
                    if batch_seq == 0:
                        existing = PaymentReceipt.objects.filter(
                            receipt_no__startswith=base
                        ).values_list('receipt_no', flat=True)
                        for r in existing:
                            parts = r.split('-')
                            try:
                                seq = int(parts[-1])
                                if seq > batch_seq:
                                    batch_seq = seq
                            except (ValueError, IndexError):
                                pass
                    batch_seq += 1
                    obj.receipt_no = base + str(batch_seq).zfill(3)
                party_code = customer.split('-')[0] if '-' in customer else customer
                party = Parties.objects.filter(code=party_code).first()
                if party:
                    obj.customer = party
                obj.payment_date = parse_date(entry.get("payment_date")) or now.strftime('%Y-%m-%d')
                obj.total_received = entry.get("total_received") or 0
                obj.transaction_type = entry.get("transaction_type") or "Payment"
                obj.payment_mode = entry.get("payment_mode") or "Cash"
                obj.reference_no = entry.get("reference_no") or ""
                obj.allocation_status = entry.get("allocation_status") or "Unallocated"
                obj.remarks = entry.get("remarks") or ""
                obj.display_comment = entry.get("display_comment") or ""
                obj.updated_at = now
                # Retry save with incremented seq on unique constraint collision
                for _ in range(3):
                    try:
                        obj.save()
                        break
                    except IntegrityError as e:
                        if not is_update and 'receipt_no' in str(e):
                            batch_seq += 1
                            obj.receipt_no = base + str(batch_seq).zfill(3)
                            continue
                        raise
                saved_count += 1

            if saved_count:
                messages.success(request, f"{saved_count} receipt(s) saved successfully.")
        else:
            messages.error(request, "No receipt data received.")

        if request.content_type == 'application/json':
            return JsonResponse({'saved_count': saved_count})
        return redirect('payment_receipt_entry')

    receipts_json = []
    for r in receipts:
        receipts_json.append({
            'payment_id': r.payment_id,
            'receipt_no': r.receipt_no or '',
            'customer': str(r.customer) if r.customer else '',
            'customer_code': r.customer.code if r.customer else '',
            'payment_date': str(r.payment_date) if r.payment_date else '',
            'total_received': str(r.total_received) if r.total_received else '',
            'transaction_type': r.transaction_type or 'Payment',
            'payment_mode': r.payment_mode or '',
            'reference_no': r.reference_no or '',
            'allocation_status': r.allocation_status or 'Unallocated',
            'remarks': r.remarks or '',
            'display_comment': r.display_comment or '',
        })

    # Compute outstanding balance per customer.
    # NOTE: This must stay synchronized with outstanding_payment_list_view
    # and payment_allocation_entry's balance_history: per-document netting
    # with each line floored at 0, and Credit opening balances subtracted.
    from django.db.models import Sum, Q
    customer_balance = {}
    for p in parties:
        code = p.code

        # Opening balances: per-document (amount - allocations), floored at 0.
        # Dr adds, Cr subtracts. This also tolerates legacy rows whose
        # amount was zeroed on full allocation (balance goes negative -> 0).
        ob_net = 0.0
        for ob in OpeningBalance.objects.filter(customer__code=code):
            ob_alloc = PaymentAllocation.objects.filter(
                opening_balance=ob
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            ob_bal = float(ob.amount) - float(ob_alloc)
            if ob_bal > 0:
                if ob.balance_type == 'Credit':
                    ob_net -= ob_bal
                else:
                    ob_net += ob_bal

        # Invoices: per-invoice (gross_total - allocations), floored at 0
        inv_net = 0.0
        for inv in Invoice.objects.filter(customer_code=code):
            inv_alloc = PaymentAllocation.objects.filter(
                invoice=inv
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            inv_bal = float(inv.gross_total) - float(inv_alloc)
            if inv_bal > 0:
                inv_net += inv_bal

        # Expenses billed to customer: per-expense, floored at 0
        exp_net = 0.0
        for exp in Expense.objects.filter(bill_to='Customer'):
            vendor = exp.vendor or ''
            if vendor and vendor != 'Not Applicable':
                exp_code = vendor.split('-')[0].strip()
                if exp_code == code:
                    exp_alloc = PaymentAllocation.objects.filter(
                        expense=exp
                    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                    exp_bal = float(exp.expense_amount) - float(exp_alloc)
                    if exp_bal > 0:
                        exp_net += exp_bal

        # Settlement invoices: per-document, floored at 0
        si_net = 0.0
        for si in SettlementInvoice.objects.filter(customer__code=code):
            si_alloc = PaymentAllocation.objects.filter(
                settlement_invoice=si
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            si_bal = float(si.amount) - float(si_alloc)
            if si_bal > 0:
                si_net += si_bal

        # Unallocated payment receipts (payments + adjustments not yet applied)
        unalloc_payments = 0
        for receipt in PaymentReceipt.objects.filter(customer__code=code):
            r_alloc = PaymentAllocation.objects.filter(
                payment=receipt
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            available = float(receipt.total_received) - float(r_alloc)
            if available > 0:
                ttype = receipt.transaction_type or 'Payment'
                if ttype == 'Adjustment(Dr)':
                    unalloc_payments -= available
                else:
                    unalloc_payments += available

        balance = ob_net + inv_net + exp_net + si_net - unalloc_payments
        customer_balance[code] = round(balance, 2)

    return render(request, 'marania_invoice_app/payment_receipt_entry.html', {
        'receipts': receipts,
        'receipts_json': json.dumps(receipts_json),
        'parties': parties,
        'customer_balance_json': json.dumps(customer_balance),
    })


def payment_allocation_entry(request):
    parties = Parties.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "delete":
            pk = request.POST.get("allocation_id")
            if pk:
                alloc = PaymentAllocation.objects.filter(allocation_id=pk).first()
                if alloc:
                    invoice = alloc.invoice
                    expense_obj = alloc.expense
                    ob = alloc.opening_balance
                    si_obj = alloc.settlement_invoice
                    alloc.delete()
                    if invoice:
                        update_invoice_payment_status(invoice)
                    if expense_obj:
                        update_expense_payment_status(expense_obj)
                    if si_obj:
                        update_settlement_invoice_status(si_obj)
                messages.success(request, "Payment allocation deleted.")
            return redirect('payment_allocation_entry')

        if action == "save_allocations":
            payment_ids_str = request.POST.get("payment_ids", "")
            allocation_date = request.POST.get("allocation_date")
            remarks = request.POST.get("remarks", "")
            invoice_nos = request.POST.getlist("invoice_number[]")
            alloc_amts = request.POST.getlist("allocated_amount[]")

            payment_ids = [pid.strip() for pid in payment_ids_str.split(",") if pid.strip()]
            if not payment_ids:
                messages.error(request, "No payment receipts selected.")
                return redirect('payment_allocation_entry')

            receipts = PaymentReceipt.objects.filter(payment_id__in=payment_ids).order_by('payment_date')
            if not receipts.exists():
                messages.error(request, "Payment receipts not found.")
                return redirect('payment_allocation_entry')

            # Build available balance per receipt.
            # A debit adjustment reduces the customer's available credit rather
            # of adding to it, so it is treated as an offset against payment
            # credits (e.g. an unallocated Adjustment(Dr) of 181,777 cancels an
            # unallocated payment credit of 181,777).
            receipt_avail = {}
            dr_offset_total = 0
            for r in receipts:
                total_alloc = PaymentAllocation.objects.filter(
                    payment=r
                ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                unallocated = r.total_received - total_alloc
                if r.transaction_type == 'Adjustment(Dr)':
                    # Debit adjustment: reduces available credit.
                    dr_offset_total += unallocated
                elif unallocated > 0:
                    receipt_avail[r.payment_id] = unallocated

            # Net available credit = payment credits - debit adjustments.
            net_available = sum(receipt_avail.values()) - dr_offset_total
            if net_available <= 0:
                messages.warning(
                    request,
                    "No net available credit: the selected debit adjustment(s) "
                    "offset the unallocated payment credit(s). Nothing to allocate."
                )
                return redirect('payment_allocation_entry')

            if not receipt_avail:
                messages.warning(request, "Selected receipts have no available balance.")
                return redirect('payment_allocation_entry')

            now = datetime.now()
            sorted_pids = sorted(receipt_avail.keys())
            saved = 0
            affected_invoices = set()
            affected_expenses = set()
            affected_obs = set()
            affected_sis = set()
            # Cap total allocation at the net available credit so debit
            # adjustments are not exceeded.
            net_remaining = net_available

            for i, inv_no in enumerate(invoice_nos):
                if net_remaining <= 0:
                    break
                amt_str = alloc_amts[i] if i < len(alloc_amts) else ""
                if not amt_str:
                    continue
                try:
                    amt = Decimal(str(amt_str))
                except Exception:
                    continue
                if amt <= 0:
                    continue

                remaining_amt = amt

                # Determine if this is an opening balance, expense, or invoice
                if inv_no.startswith('OBAL-'):
                    ob_id = inv_no.replace('OBAL-', '')
                    ob_obj = OpeningBalance.objects.filter(opening_balance_id=ob_id).first()
                    if not ob_obj:
                        continue
                    affected_obs.add(ob_obj)
                    target_invoice = None
                    target_expense = None
                    target_ob = ob_obj
                    target_si = None
                elif inv_no.startswith('EXP-'):
                    exp_id = inv_no.replace('EXP-', '')
                    expense_obj = Expense.objects.filter(expense_id=exp_id).first()
                    if not expense_obj:
                        continue
                    affected_expenses.add(expense_obj)
                    target_invoice = None
                    target_expense = expense_obj
                    target_ob = None
                    target_si = None
                elif inv_no.startswith('SI-'):
                    si_id = inv_no.replace('SI-', '')
                    si_obj = SettlementInvoice.objects.filter(settlement_id=si_id).first()
                    if not si_obj:
                        continue
                    affected_sis.add(si_obj)
                    target_invoice = None
                    target_expense = None
                    target_ob = None
                    target_si = si_obj
                else:
                    invoice_obj = Invoice.objects.filter(invoice_number=inv_no).first()
                    if not invoice_obj:
                        continue
                    affected_invoices.add(invoice_obj)
                    target_invoice = invoice_obj
                    target_expense = None
                    target_ob = None
                    target_si = None

                # Allocate from receipts in order
                for pid in sorted_pids:
                    if remaining_amt <= 0:
                        break
                    avail = receipt_avail[pid]
                    if avail <= 0:
                        continue
                    take = min(remaining_amt, avail)
                    receipt_obj = PaymentReceipt.objects.get(payment_id=pid)

                    filter_kwargs = {'payment': receipt_obj}
                    if target_ob:
                        filter_kwargs['opening_balance'] = target_ob
                        filter_kwargs['invoice__isnull'] = True
                        filter_kwargs['expense__isnull'] = True
                        filter_kwargs['settlement_invoice__isnull'] = True
                    elif target_expense:
                        filter_kwargs['expense'] = target_expense
                        filter_kwargs['invoice__isnull'] = True
                        filter_kwargs['opening_balance__isnull'] = True
                        filter_kwargs['settlement_invoice__isnull'] = True
                    elif target_si:
                        filter_kwargs['settlement_invoice'] = target_si
                        filter_kwargs['invoice__isnull'] = True
                        filter_kwargs['expense__isnull'] = True
                        filter_kwargs['opening_balance__isnull'] = True
                    else:
                        filter_kwargs['invoice'] = target_invoice
                        filter_kwargs['expense__isnull'] = True
                        filter_kwargs['opening_balance__isnull'] = True
                        filter_kwargs['settlement_invoice__isnull'] = True

                    # Use filter-based get_or_create since nullable FKs
                    existing = PaymentAllocation.objects.filter(**filter_kwargs).first()
                    if existing:
                        alloc = existing
                        alloc.allocated_amount = (alloc.allocated_amount or 0) + take
                        alloc.allocation_date = parse_date(allocation_date) or now.strftime('%Y-%m-%d')
                    else:
                        alloc = PaymentAllocation(
                            payment=receipt_obj,
                            invoice=target_invoice,
                            expense=target_expense,
                            opening_balance=target_ob,
                            settlement_invoice=target_si,
                            allocated_amount=take,
                            allocation_date=parse_date(allocation_date) or now.strftime('%Y-%m-%d'),
                        )
                    alloc.remarks = remarks
                    alloc.updated_at = now
                    alloc.save()

                    receipt_avail[pid] -= take
                    remaining_amt -= take
                    net_remaining -= take
                    saved += 1

            # Update allocation_status for all involved receipts
            for r in receipts:
                total_alloc = PaymentAllocation.objects.filter(
                    payment=r
                ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                if total_alloc >= r.total_received:
                    r.allocation_status = 'Fully Allocated'
                elif total_alloc > 0:
                    r.allocation_status = 'Partially Allocated'
                else:
                    r.allocation_status = 'Unallocated'
                r.save()

            # Update payment_status for all affected invoices
            for inv in affected_invoices:
                update_invoice_payment_status(inv)
            for exp in affected_expenses:
                update_expense_payment_status(exp)
            for si in affected_sis:
                update_settlement_invoice_status(si)
            # Update opening balance amount to 0 if fully paid
            for ob in affected_obs:
                total_alloc = PaymentAllocation.objects.filter(
                    opening_balance=ob
                ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                if total_alloc >= ob.amount:
                    ob.amount = 0
                    ob.save()

            # If a customer's payment credits and debit adjustments net to zero,
            # mark all their receipts as Fully Allocated so they disappear from
            # both the payment allocation module and the outstanding payment list.
            customer_codes = set()
            for r in receipts:
                if r.customer:
                    customer_codes.add(r.customer.code)
            for cc in customer_codes:
                customer_receipts = list(PaymentReceipt.objects.filter(customer__code=cc))
                credits = 0.0
                debits = 0.0
                for cr in customer_receipts:
                    ca = PaymentAllocation.objects.filter(
                        payment=cr
                    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                    cavail = float(cr.total_received) - float(ca)
                    if cr.transaction_type == 'Adjustment(Dr)':
                        debits += cavail
                    else:
                        credits += cavail
                if credits > 0 and abs(credits - debits) < 0.005:
                    for cr in customer_receipts:
                        if cr.allocation_status != 'Fully Allocated':
                            cr.allocation_status = 'Fully Allocated'
                            cr.save()

            if saved:
                messages.success(request, f"{saved} allocation(s) saved.")
            else:
                messages.warning(request, "No allocations to save.")
            return redirect('payment_allocation_entry')

    # GET: build split-panel data
    payments_qs = PaymentReceipt.objects.all()

    # Collect all payments with available != 0, grouped by customer, so we can
    # net payment credits against debit adjustments per customer. If a
    # customer's credits and debits fully offset (net == 0), none of their
    # receipts should show as unallocated.
    customer_payments = {}
    for p in payments_qs:
        total_alloc = PaymentAllocation.objects.filter(
            payment=p
        ).aggregate(total=Sum('allocated_amount'))['total'] or 0
        available = p.total_received - total_alloc
        if available == 0:
            continue
        code = p.customer.code if p.customer else None
        customer_payments.setdefault(code, []).append({
            'payment': p,
            'available': available,
            'is_debit_adjustment': p.transaction_type == 'Adjustment(Dr)',
        })

    payment_data = []
    for code, items in customer_payments.items():
        credits = sum(item['available'] for item in items if not item['is_debit_adjustment'])
        debits = sum(item['available'] for item in items if item['is_debit_adjustment'])
        net = credits - debits

        # Fully offset (or over-offset): nothing truly unallocated for this
        # customer, so don't show any receipts.
        if net <= 0:
            continue

        for item in items:
            p = item['payment']
            ttype = p.transaction_type or 'Payment'
            prefix = ''
            if ttype == 'Adjustment(Cr)':
                prefix = 'Adj(Cr) '
            elif ttype == 'Adjustment(Dr)':
                prefix = 'Adj(Dr) '
            # Hide receipts already marked fully allocated.
            if p.allocation_status == 'Fully Allocated':
                continue
            payment_data.append({
                'payment_id': p.payment_id,
                'receipt_no': p.receipt_no or '',
                'payment_date': str(p.payment_date) if p.payment_date else '',
                'customer': str(p.customer) if p.customer else '',
                'customer_code': p.customer.code if p.customer else '',
                'total_received': str(p.total_received),
                'available': str(item['available']),
                'transaction_type': ttype,
                'is_debit_adjustment': item['is_debit_adjustment'],
                'allocation_status': p.allocation_status,
                'display_label': prefix + (p.receipt_no or ''),
                'display_comment': p.display_comment or '',
            })

    invoice_data = []

    # Opening balances first (top of right panel)
    ob_qs = OpeningBalance.objects.all()
    for ob in ob_qs:
        total_alloc = PaymentAllocation.objects.filter(
            opening_balance=ob
        ).aggregate(total=Sum('allocated_amount'))['total'] or 0
        balance = ob.amount - total_alloc
        if balance > 0:
            ob_num = ob.ob_number or f"OBAL-{ob.opening_balance_id}"
            customer_code = ob.customer.code if ob.customer else ''
            invoice_data.append({
                'invoice_number': f'OBAL-{ob.opening_balance_id}',
                'invoice_date': str(ob.opening_date) if ob.opening_date else '',
                'customer_code': customer_code,
                'gross_total': str(ob.amount),
                'balance': str(balance),
                'type': 'opening_balance',
                'ob_id': ob.opening_balance_id,
                'ob_number': ob_num,
                'display_comment': ob.display_comment or '',
            })

    # Then invoices
    invoices_qs = Invoice.objects.all()
    for inv in invoices_qs:
        total_alloc = PaymentAllocation.objects.filter(
            invoice=inv
        ).aggregate(total=Sum('allocated_amount'))['total'] or 0
        balance = inv.gross_total - total_alloc
        if balance > 0:
            invoice_data.append({
                'invoice_number': inv.invoice_number or '',
                'invoice_date': str(inv.invoice_date) if inv.invoice_date else '',
                'customer_code': inv.customer_code or '',
                'gross_total': str(inv.gross_total),
                'balance': str(balance),
                'type': 'invoice',
            })

    # Then customer expenses (bill_to=Customer) with outstanding balance
    expense_qs = Expense.objects.filter(bill_to='Customer')
    for e in expense_qs:
        total_alloc = PaymentAllocation.objects.filter(
            expense=e
        ).aggregate(total=Sum('allocated_amount'))['total'] or 0
        balance = e.expense_amount - total_alloc
        if balance > 0:
            vendor = e.vendor or ''
            customer_code = ''
            if vendor and vendor != 'Not Applicable':
                customer_code = vendor.split('-')[0].strip()
            invoice_data.append({
                'invoice_number': f'EXP-{e.expense_id}',
                'invoice_date': str(e.expense_date) if e.expense_date else '',
                'customer_code': customer_code,
                'gross_total': str(e.expense_amount),
                'balance': str(balance),
                'type': 'expense',
                'expense_id': e.expense_id,
                'expense_category': e.expense_category or '',
                'display_comment': e.display_comment or '',
            })

    # Then settlement invoices with outstanding balance
    si_qs = SettlementInvoice.objects.all()
    for si in si_qs:
        total_alloc = PaymentAllocation.objects.filter(
            settlement_invoice=si
        ).aggregate(total=Sum('allocated_amount'))['total'] or 0
        balance = si.amount - total_alloc
        if balance > 0:
            customer_code = si.customer.code if si.customer else ''
            invoice_data.append({
                'invoice_number': f'SI-{si.settlement_id}',
                'invoice_date': str(si.settlement_date) if si.settlement_date else '',
                'customer_code': customer_code,
                'gross_total': str(si.amount),
                'balance': str(balance),
                'type': 'settlement_invoice',
                'settlement_id': si.settlement_id,
                'settlement_invoice_number': si.settlement_invoice_number or '',
                'description': si.description or '',
                'display_comment': si.display_comment or '',
            })

    # Existing allocations for reference
    existing_allocations = PaymentAllocation.objects.select_related('payment', 'invoice', 'expense', 'opening_balance', 'settlement_invoice').all()

    # Eligible customers for allocation: only customers with unallocated receipts or outstanding balances
    eligible_codes = set()
    for p in payment_data:
        code = (p.get('customer_code') or '').strip()
        if code:
            eligible_codes.add(code)
    for inv in invoice_data:
        code = (inv.get('customer_code') or '').strip()
        if code:
            eligible_codes.add(code)
    parties = Parties.objects.filter(code__in=eligible_codes).order_by('name')

    # Build outstanding summary per customer (only unallocated items)
    balance_history = {}
    for party in parties:
        code = party.code
        entries = []

        # Opening balances with outstanding balance > 0
        for ob in OpeningBalance.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                opening_balance=ob
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(ob.amount) - float(alloc_total)
            if balance > 0:
                dr_cr = 'Dr' if ob.balance_type == 'Debit' else 'Cr'
                comment = ob.display_comment or ''
                desc = 'Opening Balance'
                if comment:
                    desc += f' ({comment})'
                entries.append({
                    'entry_date': str(ob.opening_date),
                    'description': desc,
                    'type': dr_cr,
                    'amount': balance,
                })

        # Unpaid invoices (balance > 0)
        for inv in Invoice.objects.filter(customer_code=code):
            alloc_total = PaymentAllocation.objects.filter(
                invoice=inv
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(inv.gross_total) - float(alloc_total)
            if balance > 0:
                entries.append({
                    'entry_date': str(inv.invoice_date) if inv.invoice_date else '',
                    'description': 'Invoice issued',
                    'type': 'Dr',
                    'amount': balance,
                })

        # Customer expenses with outstanding balance > 0
        for exp in Expense.objects.filter(bill_to='Customer'):
            vendor = exp.vendor or ''
            if vendor and vendor != 'Not Applicable':
                exp_code = vendor.split('-')[0].strip()
                if exp_code == code:
                    alloc_total = PaymentAllocation.objects.filter(
                        expense=exp
                    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                    balance = float(exp.expense_amount) - float(alloc_total)
                    if balance > 0:
                        comment = exp.display_comment or ''
                        desc = exp.expense_category or 'Expense'
                        if comment:
                            desc += f' ({comment})'
                        entries.append({
                            'entry_date': str(exp.expense_date) if exp.expense_date else '',
                            'description': desc,
                            'type': 'Dr',
                            'amount': balance,
                        })

        # Settlement invoices with outstanding balance > 0
        for si in SettlementInvoice.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                settlement_invoice=si
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(si.amount) - float(alloc_total)
            if balance > 0:
                desc = 'Settlement Invoice Issued'
                comment = si.display_comment or ''
                if comment:
                    desc += f' ({comment})'
                entries.append({
                    'entry_date': str(si.settlement_date) if si.settlement_date else '',
                    'invoice_ref': si.settlement_invoice_number or '',
                    'description': desc,
                    'type': 'Dr',
                    'amount': balance,
                })

        # Unallocated payment receipts (available balance > 0)
        for receipt in PaymentReceipt.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                payment=receipt
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            available = float(receipt.total_received) - float(alloc_total)
            if available > 0 and receipt.allocation_status != 'Fully Allocated':
                ttype = receipt.transaction_type or 'Payment'
                comment = receipt.display_comment or ''
                if ttype == 'Payment':
                    desc = 'Payment Received'
                    entry_type = 'Cr'
                elif ttype == 'Adjustment(Cr)':
                    desc = 'Payment Adjustment(Cr)'
                    entry_type = 'Cr'
                elif ttype == 'Adjustment(Dr)':
                    desc = 'Payment Adjustment(Dr)'
                    entry_type = 'Dr'
                else:
                    desc = 'Received Payment'
                    entry_type = 'Cr'
                if comment:
                    desc += f' ({comment})'
                entries.append({
                    'entry_date': str(receipt.payment_date) if receipt.payment_date else '',
                    'description': desc,
                    'type': entry_type,
                    'amount': available,
                })

        # Sort by date
        entries.sort(key=lambda e: e['entry_date'])

        # Compute running balance
        running = 0.0
        for e in entries:
            if e['type'] == 'Dr':
                running += e['amount']
            else:
                running -= e['amount']
            e['running_balance'] = round(running, 2)
            e['amount'] = round(e['amount'], 2)

        balance_history[code.lower()] = entries

    # Build all allocation items per customer (including fully allocated) for Allocation Summary
    all_allocation_items = {}
    for party in parties:
        code = party.code
        items = []

        # Opening balances
        for ob in OpeningBalance.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                opening_balance=ob
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(ob.amount) - float(alloc_total)
            ob_num = ob.ob_number or f"OBAL-{ob.opening_balance_id}"
            comment = ob.display_comment or ''
            desc = 'Opening Balance'
            if comment:
                desc += f' ({comment})'
            dr_cr = 'Dr' if ob.balance_type == 'Debit' else 'Cr'
            items.append({
                'entry_date': str(ob.opening_date),
                'invoice_ref': f'OBAL-{ob.opening_balance_id}',
                'description': desc,
                'type': dr_cr,
                'amount': balance,
                'gross_total': float(ob.amount),
                'allocated': float(alloc_total),
                'balance': balance,
                'is_fully_allocated': balance <= 0,
            })

        # Invoices
        for inv in Invoice.objects.filter(customer_code=code):
            alloc_total = PaymentAllocation.objects.filter(
                invoice=inv
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(inv.gross_total) - float(alloc_total)
            items.append({
                'entry_date': str(inv.invoice_date) if inv.invoice_date else '',
                'invoice_ref': inv.invoice_number or '',
                'description': 'Invoice issued',
                'type': 'Dr',
                'amount': balance,
                'gross_total': float(inv.gross_total),
                'allocated': float(alloc_total),
                'balance': balance,
                'is_fully_allocated': balance <= 0,
            })

        # Customer expenses
        for exp in Expense.objects.filter(bill_to='Customer'):
            vendor = exp.vendor or ''
            if vendor and vendor != 'Not Applicable':
                exp_code = vendor.split('-')[0].strip()
                if exp_code == code:
                    alloc_total = PaymentAllocation.objects.filter(
                        expense=exp
                    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                    balance = float(exp.expense_amount) - float(alloc_total)
                    comment = exp.display_comment or ''
                    desc = exp.expense_category or 'Expense'
                    if comment:
                        desc += f' ({comment})'
                    items.append({
                        'entry_date': str(exp.expense_date) if exp.expense_date else '',
                        'invoice_ref': f'EXP-{exp.expense_id}',
                        'description': desc,
                        'type': 'Dr',
                        'amount': balance,
                        'gross_total': float(exp.expense_amount),
                        'allocated': float(alloc_total),
                        'balance': balance,
                        'is_fully_allocated': balance <= 0,
                    })

        # Settlement invoices
        for si in SettlementInvoice.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                settlement_invoice=si
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(si.amount) - float(alloc_total)
            comment = si.display_comment or ''
            desc = 'Settlement Invoice Issued'
            if comment:
                desc += f' ({comment})'
            items.append({
                'entry_date': str(si.settlement_date) if si.settlement_date else '',
                'invoice_ref': f'SI-{si.settlement_id}',
                'settlement_invoice_number': si.settlement_invoice_number or f'SI-{si.settlement_id}',
                'description': desc,
                'type': 'Dr',
                'amount': balance,
                'gross_total': float(si.amount),
                'allocated': float(alloc_total),
                'balance': balance,
                'is_fully_allocated': balance <= 0,
            })

        # Payment receipts
        for receipt in PaymentReceipt.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                payment=receipt
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            available = float(receipt.total_received) - float(alloc_total)
            ttype = receipt.transaction_type or 'Payment'
            comment = receipt.display_comment or ''
            if ttype == 'Payment':
                desc = 'Payment Received'
                entry_type = 'Cr'
            elif ttype == 'Adjustment(Cr)':
                desc = 'Payment Adjustment(Cr)'
                entry_type = 'Cr'
            elif ttype == 'Adjustment(Dr)':
                desc = 'Payment Adjustment(Dr)'
                entry_type = 'Dr'
            else:
                desc = 'Received Payment'
                entry_type = 'Cr'
            if comment:
                desc += f' ({comment})'
            items.append({
                'entry_date': str(receipt.payment_date) if receipt.payment_date else '',
                'invoice_ref': receipt.receipt_no or '',
                'description': desc,
                'type': entry_type,
                'amount': available,
                'gross_total': float(receipt.total_received),
                'allocated': float(alloc_total),
                'balance': available,
                'is_fully_allocated': available <= 0,
            })

        # Sort by date
        items.sort(key=lambda e: e['entry_date'])
        all_allocation_items[code.lower()] = items

    return render(request, 'marania_invoice_app/payment_allocation_entry.html', {
        'parties': parties,
        'payment_data_json': json.dumps(payment_data),
        'invoice_data_json': json.dumps(invoice_data),
        'existing_allocations': existing_allocations,
        'balance_history_json': json.dumps(balance_history, default=str),
        'all_allocation_items_json': json.dumps(all_allocation_items, default=str),
    })


def opening_balance_entry(request):
    balances = OpeningBalance.objects.all()
    parties = Parties.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete":
            pk = request.POST.get("opening_balance_id")
            if pk:
                OpeningBalance.objects.filter(opening_balance_id=pk).delete()
                messages.success(request, "Opening balance deleted.")
            return redirect('opening_balance_entry')

        drafts_raw = request.POST.get("drafts_data")
        if not drafts_raw and request.content_type == 'application/json':
            try:
                body = json.loads(request.body)
                drafts_raw = body.get('drafts_data')
            except (json.JSONDecodeError, AttributeError):
                drafts_raw = None

        saved_count = 0
        if drafts_raw:
            if isinstance(drafts_raw, str):
                try:
                    entries = json.loads(drafts_raw)
                    if not isinstance(entries, list):
                        entries = []
                except json.JSONDecodeError:
                    entries = []
            else:
                entries = drafts_raw if isinstance(drafts_raw, list) else []

            now = datetime.now()
            last_created_id = None
            for entry in entries:
                pk = entry.get("opening_balance_id")
                if pk is not None:
                    pk = str(pk).strip()
                else:
                    pk = ""
                is_update = bool(pk)

                if is_update:
                    try:
                        obj = OpeningBalance.objects.get(opening_balance_id=pk)
                    except OpeningBalance.DoesNotExist:
                        obj = OpeningBalance()
                else:
                    obj = OpeningBalance()

                obj.opening_date = parse_date(entry.get("opening_date")) or now.strftime('%Y-%m-%d')
                customer_val = entry.get("customer") or ""
                if customer_val:
                    party_code = customer_val.split('-')[0] if '-' in customer_val else customer_val
                    party = Parties.objects.filter(code=party_code).first()
                    if party:
                        obj.customer = party
                obj.amount = entry.get("amount") or 0
                obj.balance_type = entry.get("balance_type") or 'Debit'
                obj.reference_no = entry.get("reference_no") or ""
                obj.remarks = entry.get("remarks") or ""
                obj.display_comment = entry.get("display_comment") or ""
                obj.status = entry.get("status") or "Draft"
                obj.updated_at = now
                obj.save()
                # Generate ob_number for new records
                if not is_update and not obj.ob_number:
                    date_str = str(obj.opening_date) if obj.opening_date else now.strftime('%Y%m%d')
                    date_prefix = date_str.replace('-', '')
                    obj.ob_number = f"OB-{date_prefix}-{obj.opening_balance_id}"
                    obj.save(update_fields=['ob_number'])
                last_created_id = obj.opening_balance_id
                saved_count += 1

            if saved_count:
                msg = f"{saved_count} opening balance(s) saved successfully."
                if last_created_id:
                    obj = OpeningBalance.objects.filter(opening_balance_id=last_created_id).first()
                    if obj and obj.ob_number:
                        msg += f" OB Number: {obj.ob_number}"
                messages.success(request, msg)
        else:
            messages.error(request, "No opening balance data received.")

        if request.content_type == 'application/json':
            return JsonResponse({'saved_count': saved_count})
        url = reverse('opening_balance_entry')
        if last_created_id:
            obj = OpeningBalance.objects.filter(opening_balance_id=last_created_id).first()
            ob_num = obj.ob_number if obj else ''
            url += f'?created={last_created_id}&ob_number={ob_num}'
        return redirect(url)

    balances_json = []
    for b in balances:
        balances_json.append({
            'opening_balance_id': b.opening_balance_id,
            'ob_number': b.ob_number or '',
            'opening_date': str(b.opening_date) if b.opening_date else '',
            'customer': str(b.customer) if b.customer else '',
            'amount': str(b.amount) if b.amount else '',
            'balance_type': b.balance_type or 'Debit',
            'reference_no': b.reference_no or '',
            'remarks': b.remarks or '',
            'display_comment': b.display_comment or '',
            'status': b.status or 'Draft',
        })

    return render(request, 'marania_invoice_app/opening_balance_entry.html', {
        'balances': balances,
        'balances_json': json.dumps(balances_json),
        'parties': parties,
    })


def expense_entry(request):
    from datetime import date
    expenses = Expense.objects.all()
    parties = Parties.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete":
            pk = request.POST.get("expense_id")
            if pk:
                Expense.objects.filter(expense_id=pk).delete()
                messages.success(request, "Expense deleted.")
            return redirect('expense_entry')

        drafts_raw = request.POST.get("drafts_data")
        if not drafts_raw and request.content_type == 'application/json':
            try:
                body = json.loads(request.body)
                drafts_raw = body.get('drafts_data')
            except (json.JSONDecodeError, AttributeError):
                drafts_raw = None

        saved_count = 0
        if drafts_raw:
            if isinstance(drafts_raw, str):
                try:
                    entries = json.loads(drafts_raw)
                    if not isinstance(entries, list):
                        entries = []
                except json.JSONDecodeError:
                    entries = []
            else:
                entries = drafts_raw if isinstance(drafts_raw, list) else []

            now = datetime.now()
            for entry in entries:
                pk = entry.get("expense_id")
                if pk is not None:
                    pk = str(pk).strip()
                else:
                    pk = ""
                is_update = bool(pk)

                if is_update:
                    try:
                        obj = Expense.objects.get(expense_id=pk)
                    except Expense.DoesNotExist:
                        obj = Expense()
                else:
                    obj = Expense()

                obj.expense_date = parse_date(entry.get("expense_date")) or now.strftime('%Y-%m-%d')
                obj.expense_category = entry.get("expense_category") or "Miscellaneous"
                obj.expense_amount = Decimal(str(entry.get("expense_amount") or 0))
                obj.description = entry.get("description") or ""
                obj.display_comment = entry.get("display_comment") or ""
                obj.payment_method = entry.get("payment_method") or "Cash"
                obj.vendor = entry.get("vendor") or ""
                obj.amount_paid = Decimal(str(entry.get("amount_paid") or 0))
                obj.balance_amount = obj.expense_amount - obj.amount_paid
                if obj.balance_amount <= 0:
                    obj.payment_status = 'Paid'
                elif obj.amount_paid > 0:
                    obj.payment_status = 'Partially Paid'
                else:
                    obj.payment_status = 'Pending'
                obj.bill_to = entry.get("bill_to") or "Company"
                obj.updated_at = now
                obj.save()
                saved_count += 1

            if saved_count:
                messages.success(request, f"{saved_count} expense(s) saved successfully.")
        else:
            messages.error(request, "No expense data received.")

        if request.content_type == 'application/json':
            return JsonResponse({'saved_count': saved_count})
        return redirect('expense_entry')

    expenses_json = []
    for e in expenses:
        expenses_json.append({
            'expense_id': e.expense_id,
            'expense_date': str(e.expense_date) if e.expense_date else '',
            'expense_category': e.expense_category or '',
            'expense_amount': str(e.expense_amount) if e.expense_amount else '',
            'description': e.description or '',
            'display_comment': e.display_comment or '',
            'payment_method': e.payment_method or '',
            'vendor': e.vendor or '',
            'amount_paid': str(e.amount_paid) if e.amount_paid else '',
            'balance_amount': str(e.balance_amount) if e.balance_amount else '',
            'payment_status': e.payment_status or 'Pending',
            'bill_to': e.bill_to or 'Company',
        })

    return render(request, 'marania_invoice_app/expense_entry.html', {
        'expenses': expenses,
        'expenses_json': json.dumps(expenses_json),
        'parties': parties,
    })


def settlement_invoice_entry(request):
    from datetime import date
    settlements = SettlementInvoice.objects.all()
    parties = Parties.objects.all()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete":
            pk = request.POST.get("settlement_id")
            if pk:
                SettlementInvoice.objects.filter(settlement_id=pk).delete()
                messages.success(request, "Settlement invoice deleted.")
            return redirect('settlement_invoice_entry')

        drafts_raw = request.POST.get("drafts_data")
        if not drafts_raw and request.content_type == 'application/json':
            try:
                body = json.loads(request.body)
                drafts_raw = body.get('drafts_data')
            except (json.JSONDecodeError, AttributeError):
                drafts_raw = None

        saved_count = 0
        if drafts_raw:
            if isinstance(drafts_raw, str):
                try:
                    entries = json.loads(drafts_raw)
                    if not isinstance(entries, list):
                        entries = []
                except json.JSONDecodeError:
                    entries = []
            else:
                entries = drafts_raw if isinstance(drafts_raw, list) else []

            now = datetime.now()
            for entry in entries:
                pk = entry.get("settlement_id")
                if pk is not None:
                    pk = str(pk).strip()
                else:
                    pk = ""
                is_update = bool(pk)

                if is_update:
                    try:
                        obj = SettlementInvoice.objects.get(settlement_id=pk)
                    except SettlementInvoice.DoesNotExist:
                        obj = SettlementInvoice()
                else:
                    obj = SettlementInvoice()
                    obj.settlement_invoice_number = _generate_settlement_invoice_number()

                obj.settlement_date = parse_date(entry.get("settlement_date")) or now.strftime('%Y-%m-%d')
                customer_code = entry.get("customer_code") or ""
                if customer_code:
                    obj.customer = Parties.objects.filter(code=customer_code).first()
                obj.amount = Decimal(str(entry.get("amount") or 0))
                obj.description = entry.get("description") or ""
                obj.display_comment = entry.get("display_comment") or ""
                obj.status = entry.get("status") or "Pending"
                obj.updated_at = now
                obj.save()
                saved_count += 1

            if saved_count:
                messages.success(request, f"{saved_count} settlement invoice(s) saved successfully.")
        else:
            messages.error(request, "No settlement invoice data received.")

        if request.content_type == 'application/json':
            return JsonResponse({'saved_count': saved_count})
        return redirect('settlement_invoice_entry')

    settlements_json = []
    for s in settlements:
        settlements_json.append({
            'settlement_id': s.settlement_id,
            'settlement_invoice_number': s.settlement_invoice_number or '',
            'settlement_date': str(s.settlement_date) if s.settlement_date else '',
            'customer_code': s.customer.code if s.customer else '',
            'customer_name': s.customer.name if s.customer else '',
            'amount': str(s.amount) if s.amount else '',
            'description': s.description or '',
            'display_comment': s.display_comment or '',
            'status': s.status or 'Pending',
        })

    return render(request, 'marania_invoice_app/settlement_invoice_entry.html', {
        'settlements': settlements,
        'settlements_json': json.dumps(settlements_json),
        'parties': parties,
    })


def _generate_settlement_invoice_number():
    from datetime import date
    today = date.today()
    prefix = f"SI-{today.strftime('%Y%m')}-"
    last = SettlementInvoice.objects.filter(
        settlement_invoice_number__startswith=prefix
    ).order_by('-settlement_invoice_number').first()
    if last:
        last_num = int(last.settlement_invoice_number.split('-')[-1])
        new_num = last_num + 1
    else:
        new_num = 1
    return f"{prefix}{new_num:04d}"


def profit_loss_entry(request):
    profit_losses = ProfitLoss.objects.all()

    # AJAX: calculate fresh values for a month (same logic as Generate) + return saved values for comparison
    if request.method == "GET" and request.GET.get("action") == "calculate":
        from django.http import JsonResponse
        month_year_raw = request.GET.get("month_year") or ""
        month = year = None
        if month_year_raw:
            try:
                parts = month_year_raw.split("-")
                year = int(parts[0]); month = int(parts[1])
            except Exception:
                month = year = None
        if not (month and year):
            return JsonResponse({"ok": False, "error": "Invalid month_year"}, status=400)

        sales_revenue = Decimal("0")
        other_income = Decimal("0")
        salary_expense = Decimal("0")
        purchase_expense = Decimal("0")
        other_expenses = Decimal("0")
        inhouse_material_value = Decimal("0")
        material_sales_profit = Decimal("0")

        sales_start = datetime(year, month, 1)
        sales_end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)

        sales_qs = Sales.objects.filter(
            sales_entry_date__gte=sales_start,
            sales_entry_date__lt=sales_end,
        )
        sales_revenue = sales_qs.aggregate(total=Sum('total_amount'))['total'] or Decimal('0')

        salary_categories = ['Employee Salary', 'Mechanic Salary']
        expense_qs = Expense.objects.filter(
            expense_date__gte=sales_start,
            expense_date__lt=sales_end,
            expense_category__in=salary_categories,
        )
        salary_expense = expense_qs.aggregate(total=Sum('expense_amount'))['total'] or Decimal('0')

        purchase_expense, material_sales_profit, _pe_breakdown = _consumption_purchase_expense_and_profit(year, month)

        non_salary_categories = ['Miscellaneous', 'Electricity', 'Spare Parts', 'Transportation', 'Net Processing']
        other_qs = Expense.objects.filter(
            expense_date__gte=sales_start,
            expense_date__lt=sales_end,
            expense_category__in=non_salary_categories,
            bill_to='Company',
        )
        other_expenses = other_qs.aggregate(total=Sum('expense_amount'))['total'] or Decimal('0')

        twine_stock_items = TwineInventory.objects.filter(month=month, year=year)
        inhouse_material_value = Decimal("0")
        for stock_item in twine_stock_items:
            stock_qty = stock_item.balance or Decimal("0")
            if stock_qty <= 0:
                continue
            material_code = (stock_item.twine or "").split("-")[0].strip()
            if not material_code:
                continue
            latest_purchase = Purchase.objects.filter(
                material_code=material_code,
                is_twine=True
            ).order_by("-delivery_date", "-purchase_key").first()
            if latest_purchase and latest_purchase.unit_price is not None:
                unit_price = latest_purchase.unit_price
                gst_percent = latest_purchase.gst_percent or Decimal("0")
                material_value = stock_qty * (unit_price + (unit_price * gst_percent / Decimal("100")))
                inhouse_material_value += material_value

        total_income = sales_revenue
        total_expenses = salary_expense + purchase_expense + other_expenses
        profit_loss_amount = total_income - total_expenses
        if profit_loss_amount > 0:
            profit_loss_status = "PROFIT"
        elif profit_loss_amount < 0:
            profit_loss_status = "LOSS"
        else:
            profit_loss_status = "NO PROFIT / NO LOSS"

        calc = {
            "month": month, "year": year,
            "month_year": f"{year}-{month:02d}",
            "sales_revenue": str(sales_revenue),
            "other_income": "0",
            "salary_expense": str(salary_expense),
            "purchase_expense": str(purchase_expense),
            "other_expenses": str(other_expenses),
            "inhouse_material_value": str(inhouse_material_value),
            "material_sales_profit": str(material_sales_profit),
            "total_income": str(total_income),
            "total_expenses": str(total_expenses),
            "profit_loss_amount": str(profit_loss_amount),
            "profit_loss_status": profit_loss_status,
        }

        saved = None
        existing = ProfitLoss.objects.filter(month=month, year=year).first()
        if existing:
            saved = {
                "pl_key": existing.pl_key,
                "month": existing.month, "year": existing.year,
                "month_year": f"{existing.year}-{existing.month:02d}",
                "sales_revenue": str(existing.sales_revenue),
                "other_income": str(existing.other_income),
                "salary_expense": str(existing.salary_expense),
                "purchase_expense": str(existing.purchase_expense),
                "other_expenses": str(existing.other_expenses),
                "inhouse_material_value": str(existing.inhouse_material_value),
                "material_sales_profit": str(existing.material_sales_profit),
                "total_income": str(existing.total_income),
                "total_expenses": str(existing.total_expenses),
                "profit_loss_amount": str(existing.profit_loss_amount),
                "profit_loss_status": existing.profit_loss_status,
            }
        return JsonResponse({"ok": True, "calc": calc, "saved": saved})

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "delete":
            pk = request.POST.get("pl_key")
            if pk:
                ProfitLoss.objects.filter(pl_key=pk).delete()
                messages.success(request, "Profit/Loss entry deleted successfully.")
            return redirect("profit_loss_entry")

        if action == "generate":
            month_year_raw = request.POST.get("month_year") or ""
            month = None
            year = None
            if month_year_raw:
                try:
                    parts = month_year_raw.split("-")
                    year = int(parts[0])
                    month = int(parts[1])
                except (ValueError, IndexError, TypeError):
                    month = year = None

            sales_revenue = Decimal("0")
            other_income = Decimal("0")
            salary_expense = Decimal("0")
            purchase_expense = Decimal("0")
            other_expenses = Decimal("0")
            inhouse_material_value = Decimal("0")
            material_sales_profit = Decimal("0")

            if month and year:
                sales_start = datetime(year, month, 1)
                if month == 12:
                    sales_end = datetime(year + 1, 1, 1)
                else:
                    sales_end = datetime(year, month + 1, 1)

                sales_qs = Sales.objects.filter(
                    sales_entry_date__gte=sales_start,
                    sales_entry_date__lt=sales_end,
                )

                sales_revenue = sales_qs.aggregate(total=Sum('total_amount'))['total'] or Decimal('0')

                salary_categories = ['Employee Salary', 'Mechanic Salary']
                expense_qs = Expense.objects.filter(
                    expense_date__gte=sales_start,
                    expense_date__lt=sales_end,
                    expense_category__in=salary_categories,
                )
                salary_expense = expense_qs.aggregate(total=Sum('expense_amount'))['total'] or Decimal('0')

                # Purchase expense: twine consumed in Sales for the month x latest price
                purchase_expense, material_sales_profit, _pe_breakdown = _consumption_purchase_expense_and_profit(year, month)

                non_salary_categories = ['Miscellaneous', 'Electricity', 'Spare Parts', 'Transportation', 'Net Processing']
                other_qs = Expense.objects.filter(
                    expense_date__gte=sales_start,
                    expense_date__lt=sales_end,
                    expense_category__in=non_salary_categories,
                    bill_to='Company',
                )
                other_expenses = other_qs.aggregate(total=Sum('expense_amount'))['total'] or Decimal('0')

                # Calculate in-house material value from twine stock balance × latest purchase price + GST
                twine_stock_items = TwineInventory.objects.filter(month=month, year=year)
                inhouse_material_value = Decimal("0")
                for stock_item in twine_stock_items:
                    stock_qty = stock_item.balance or Decimal("0")
                    if stock_qty <= 0:
                        continue
                    # Extract material_code from twine field (e.g., "20JINETS-something" -> "20JINETS")
                    material_code = (stock_item.twine or "").split("-")[0].strip()
                    if not material_code:
                        continue
                    # Get latest purchase price for this twine
                    latest_purchase = Purchase.objects.filter(
                        material_code=material_code,
                        is_twine=True
                    ).order_by("-delivery_date", "-purchase_key").first()
                    if latest_purchase and latest_purchase.unit_price is not None:
                        unit_price = latest_purchase.unit_price
                        gst_percent = latest_purchase.gst_percent or Decimal("0")
                        # Material Value = Stock Qty × [Unit Price + (Unit Price × GST Rate / 100)]
                        material_value = stock_qty * (unit_price + (unit_price * gst_percent / Decimal("100")))
                        inhouse_material_value += material_value

            pl_json = json.dumps([{
                "pl_key": "",
                "month": month,
                "year": year,
                "month_year": f"{year}-{month:02d}" if (year and month) else "",
                "sales_revenue": str(sales_revenue),
                "other_income": "0",
                "salary_expense": str(salary_expense),
                "purchase_expense": str(purchase_expense),
                "other_expenses": str(other_expenses),
                "inhouse_material_value": str(inhouse_material_value),
                "material_sales_profit": str(material_sales_profit),
                "total_income": str(sales_revenue),
                "total_expenses": str(salary_expense + purchase_expense + other_expenses),
                "profit_loss_amount": str(sales_revenue - (salary_expense + purchase_expense + other_expenses)),
                "profit_loss_status": "NO PROFIT / NO LOSS",
            }])

            return render(request, "marania_invoice_app/profit_loss_entry.html", {
                "profit_losses": profit_losses,
                "pl_json": pl_json,
            })

        month_year_raw = request.POST.get("month_year") or ""
        pl_key = request.POST.get("pl_key") or ""
        month = None
        year = None
        if month_year_raw:
            try:
                parts = month_year_raw.split("-")
                year = int(parts[0])
                month = int(parts[1])
            except (ValueError, IndexError, TypeError):
                month = year = None

        sales_revenue = Decimal(request.POST.get("sales_revenue") or "0")
        other_income = Decimal(request.POST.get("other_income") or "0")
        salary_expense = Decimal(request.POST.get("salary_expense") or "0")
        purchase_expense = Decimal(request.POST.get("purchase_expense") or "0")
        other_expenses = Decimal(request.POST.get("other_expenses") or "0")
        inhouse_material_value = Decimal(request.POST.get("inhouse_material_value") or "0")
        material_sales_profit = Decimal(request.POST.get("material_sales_profit") or "0")

        try:
            month = int(month) if month else None
            year = int(year) if year else None
        except (ValueError, TypeError):
            month = year = None

        try:
            sales_revenue = Decimal(sales_revenue)
            other_income = Decimal(other_income)
            salary_expense = Decimal(salary_expense)
            purchase_expense = Decimal(purchase_expense)
            other_expenses = Decimal(other_expenses)
            inhouse_material_value = Decimal(inhouse_material_value)
            material_sales_profit = Decimal(material_sales_profit)
        except Exception:
            sales_revenue = other_income = salary_expense = purchase_expense = other_expenses = inhouse_material_value = material_sales_profit = Decimal("0")

        total_income = sales_revenue + other_income
        total_expenses = salary_expense + purchase_expense + other_expenses
        profit_loss_amount = total_income - total_expenses

        if profit_loss_amount > 0:
            profit_loss_status = "PROFIT"
        elif profit_loss_amount < 0:
            profit_loss_status = "LOSS"
        else:
            profit_loss_status = "NO PROFIT / NO LOSS"

        data = {
            "month": month,
            "year": year,
            "sales_revenue": sales_revenue,
            "other_income": other_income,
            "salary_expense": salary_expense,
            "purchase_expense": purchase_expense,
            "other_expenses": other_expenses,
            "inhouse_material_value": inhouse_material_value,
            "material_sales_profit": material_sales_profit,
            "total_income": total_income,
            "total_expenses": total_expenses,
            "profit_loss_amount": profit_loss_amount,
            "profit_loss_status": profit_loss_status,
        }

        if pl_key:
            ProfitLoss.objects.filter(pl_key=pl_key).update(**data)
        else:
            # Check if a record with the same month and year already exists
            existing_pl = ProfitLoss.objects.filter(month=month, year=year).first()
            if existing_pl:
                ProfitLoss.objects.filter(pl_key=existing_pl.pl_key).update(**data)
            else:
                ProfitLoss.objects.create(**data)

        messages.success(request, "Profit/Loss entry saved successfully.")
        return redirect("profit_loss_entry")

    pl_data = []
    for pl in profit_losses:
        month_name = ""
        if pl.month:
            month_names = {1:"Jan",2:"Feb",3:"Mar",4:"Apr",5:"May",6:"Jun",7:"Jul",8:"Aug",9:"Sep",10:"Oct",11:"Nov",12:"Dec"}
            month_name = month_names.get(pl.month, "")
        pl_data.append({
            "pl_key": pl.pl_key,
            "month": pl.month,
            "year": pl.year,
            "month_year": f"{pl.year}-{pl.month:02d}" if (pl.year and pl.month) else "",
            "sales_revenue": str(pl.sales_revenue),
            "other_income": str(pl.other_income),
            "salary_expense": str(pl.salary_expense),
            "purchase_expense": str(pl.purchase_expense),
            "other_expenses": str(pl.other_expenses),
            "inhouse_material_value": str(pl.inhouse_material_value),
            "material_sales_profit": str(pl.material_sales_profit),
            "total_income": str(pl.total_income),
            "total_expenses": str(pl.total_expenses),
            "profit_loss_amount": str(pl.profit_loss_amount),
            "profit_loss_status": pl.profit_loss_status,
        })

    pl_json = json.dumps(pl_data)

    return render(request, "marania_invoice_app/profit_loss_entry.html", {
        "profit_losses": profit_losses,
        "pl_json": pl_json,
    })



def get_other_expenses_breakdown(request):
    from .models import Expense
    from datetime import datetime
    from django.http import JsonResponse

    month_year = request.GET.get("month_year", "")
    try:
        parts = month_year.split("-")
        year = int(parts[0])
        month = int(parts[1])
    except (ValueError, IndexError, TypeError):
        return JsonResponse({"success": False, "error": "Invalid month format"})

    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1)
    else:
        end = datetime(year, month + 1, 1)

    non_salary_categories = ['Miscellaneous', 'Electricity', 'Spare Parts', 'Transportation', 'Net Processing']
    expenses = Expense.objects.filter(
        expense_date__gte=start,
        expense_date__lt=end,
        expense_category__in=non_salary_categories,
        bill_to='Company',
    ).order_by('expense_category', 'expense_date')

    breakdown = []
    for exp in expenses:
        breakdown.append({
            "expense_id": exp.expense_id,
            "expense_date": exp.expense_date.strftime("%Y-%m-%d") if exp.expense_date else "",
            "expense_category": exp.expense_category or "",
            "expense_amount": str(exp.expense_amount or 0),
            "description": exp.description or "",
            "display_comment": exp.display_comment or "",
            "vendor": exp.vendor or "",
            "payment_method": exp.payment_method or "",
            "payment_status": exp.payment_status or "",
        })

    return JsonResponse({"success": True, "data": breakdown})


def get_material_value_breakdown(request):
    from datetime import datetime
    from decimal import Decimal
    from django.http import JsonResponse

    month_year = request.GET.get("month_year", "")
    try:
        parts = month_year.split("-")
        year = int(parts[0])
        month = int(parts[1])
    except (ValueError, IndexError, TypeError):
        return JsonResponse({"success": False, "error": "Invalid month format"})

    twine_stock_items = TwineInventory.objects.filter(month=month, year=year)
    breakdown = []
    for stock_item in twine_stock_items:
        stock_qty = stock_item.balance or Decimal("0")
        if stock_qty <= 0:
            continue
        # Extract material_code from twine field
        material_code = (stock_item.twine or "").split("-")[0].strip()
        if not material_code:
            continue
        # Get latest purchase price for this twine
        latest_purchase = Purchase.objects.filter(
            material_code=material_code,
            is_twine=True
        ).order_by("-delivery_date", "-purchase_key").first()
        if latest_purchase and latest_purchase.unit_price is not None:
            unit_price = latest_purchase.unit_price
            gst_percent = latest_purchase.gst_percent or Decimal("0")
            material_value = stock_qty * (unit_price + (unit_price * gst_percent / Decimal("100")))
            breakdown.append({
                "twine": stock_item.twine or "",
                "stock_qty": str(stock_qty),
                "unit_price": str(unit_price),
                "gst_rate": str(gst_percent),
                "material_value": str(material_value.quantize(Decimal("0.01"))),
            })

    return JsonResponse({"success": True, "data": breakdown})


def _sales_twine_consumption(year, month):
    """Live per-material twine consumption (kg) from Sales P&L breakdowns for a month.

    Uses the same breakdown as the Sales Profit & Loss window: for each sale in
    the month with a Prod.Spec, sums twine_for_sale per material_code.
    Returns {material_code: Decimal total_kg}.
    """
    from .models import Sales as _Sales
    from decimal import Decimal
    totals = {}
    if not year or not month:
        return totals
    cache = {}
    try:
        qs = _Sales.objects.filter(sales_entry_date__year=year, sales_entry_date__month=month)
    except Exception:
        return totals
    for sale in qs:
        if not getattr(sale, 'prod_spec', None):
            continue
        data, error = _build_profit_loss_breakdown(sale, cache)
        if error or not data:
            continue
        for row in data['twine_materials']['rows']:
            code = (row.get('material_code') or '').strip()
            if not code:
                continue
            try:
                kg = Decimal(str(row.get('twine_for_sale') or '0'))
            except Exception:
                continue
            totals[code] = totals.get(code, Decimal('0')) + kg
    # Round to 2dp
    return {k: v.quantize(Decimal('0.01')) for k, v in totals.items()}


def _consumption_purchase_expense_and_profit(year, month):
    """Purchase expense (consumption-based) + Material Sales Profit for a month.

    Purchase expense = sum over twines consumed in Sales for the month of
    (twine_for_sale_kg x latest twin price incl. GST), e.g. 20JINETS 147.17 x price.
    Material Sales Profit = sum of per-sale P&L profit_loss (Sales breakdowns).
    Returns (purchase_expense Decimal, material_sales_profit Decimal, breakdown list).
    """
    from .models import Sales as _Sales
    from decimal import Decimal
    if not year or not month:
        return Decimal('0'), Decimal('0'), []
    cache = {}
    consumption = {}
    material_profit = Decimal('0')
    allocated = {}
    try:
        qs = _Sales.objects.filter(sales_entry_date__year=year, sales_entry_date__month=month)
    except Exception:
        return Decimal('0'), Decimal('0'), []
    for sale in qs:
        if not getattr(sale, 'prod_spec', None):
            continue
        data, error = _build_profit_loss_breakdown(sale, cache)
        if error or not data:
            continue
        try:
            sale_profit = Decimal(str(data['summary']['profit_loss']))
        except Exception:
            sale_profit = Decimal('0')
        material_profit += sale_profit
        sale_rows = data['twine_materials']['rows']
        sale_cost_sum = Decimal('0')
        for row in sale_rows:
            try:
                sale_cost_sum += Decimal(str(row.get('line_cost') or '0'))
            except Exception:
                pass
        for row in sale_rows:
            code = (row.get('material_code') or '').strip()
            if not code:
                continue
            try:
                kg = Decimal(str(row.get('twine_for_sale') or '0'))
            except Exception:
                continue
            consumption[code] = consumption.get(code, Decimal('0')) + kg
            try:
                line_cost = Decimal(str(row.get('line_cost') or '0'))
                share = (line_cost / sale_cost_sum) if sale_cost_sum else Decimal('0')
                allocated[code] = allocated.get(code, Decimal('0')) + (sale_profit * share)
            except Exception:
                pass
    purchase_expense = Decimal('0')
    breakdown = []
    price_cache = {}
    for code in sorted(consumption.keys()):
        kg = consumption[code].quantize(Decimal('0.01'))
        price = _get_latest_twine_price(code, price_cache)
        if price is None:
            price = Decimal('0')
        cost = (kg * price).quantize(Decimal('0.01'))
        purchase_expense += cost
        breakdown.append({
            "material_code": code,
            "qty_kg": str(kg),
            "price_per_kg": str(price.quantize(Decimal('0.01'))),
            "line_cost": str(cost),
            "profit_loss": str(allocated.get(code, Decimal('0')).quantize(Decimal('0.01'))),
        })
    return purchase_expense.quantize(Decimal('0.01')), material_profit.quantize(Decimal('0.01')), breakdown


def get_purchase_expense_breakdown(request):
    month_year = request.GET.get("month_year", "")
    try:
        year = int(month_year.split("-")[0]); month = int(month_year.split("-")[1])
    except (ValueError, IndexError, TypeError):
        return JsonResponse({"success": False, "error": "Invalid month format"})
    purchase_expense, _, breakdown = _consumption_purchase_expense_and_profit(year, month)
    return JsonResponse({"success": True, "data": breakdown, "total": str(purchase_expense)})


def get_material_sales_profit_breakdown(request):
    month_year = request.GET.get("month_year", "")
    try:
        year = int(month_year.split("-")[0]); month = int(month_year.split("-")[1])
    except (ValueError, IndexError, TypeError):
        return JsonResponse({"success": False, "error": "Invalid month format"})
    _, material_profit, breakdown = _consumption_purchase_expense_and_profit(year, month)
    return JsonResponse({"success": True, "data": breakdown, "material_sales_profit": str(material_profit)})


def sales_twine_consumption_api(request):
    my = request.GET.get("month_year", "")
    try:
        y, m = int(my.split("-")[0]), int(my.split("-")[1])
    except (ValueError, IndexError, TypeError):
        return JsonResponse({"success": False, "error": "Invalid month_year, expected YYYY-MM"})
    cons = _sales_twine_consumption(y, m)
    return JsonResponse({
        "success": True,
        "month_year": my,
        "consumption": {k: str(v) for k, v in cons.items()},
    })


def twine_inventory_entry(request):
    from .models import TwineInventory, Materials
    from datetime import datetime, timedelta
    from decimal import Decimal
    from django.http import JsonResponse
    import json
    import math as _math

    twine_inventories = TwineInventory.objects.all()
    materials = Materials.objects.all()

    # Distinct available periods / years (for filters + summary selector)
    _period_pairs = sorted(
        {(t.year, t.month) for t in TwineInventory.objects.all() if t.year and t.month}
    )
    available_periods = [f"{y}-{m:02d}" for (y, m) in _period_pairs]
    available_years = sorted({str(y) for (y, m) in _period_pairs})

    # Table period filter (GET): exact year/month, range from->to, or all.
    # ?year=YYYY &month=M[&...], ?from=YYYY-MM &to=YYYY-MM
    _f_year = request.GET.get("year", "").strip()
    _f_month = request.GET.get("month", "").strip()
    _f_from = request.GET.get("from", "").strip()
    _f_to = request.GET.get("to", "").strip()
    try:
        if _f_from and _f_to:
            _fp = _f_from.split("-"); _tp = _f_to.split("-")
            _fy, _fm, _ty, _tm = int(_fp[0]), int(_fp[1]), int(_tp[0]), int(_tp[1])
            if (_fy, _fm) <= (_ty, _tm):
                twine_inventories = [
                    t for t in twine_inventories
                    if t.year and t.month and (_fy, _fm) <= (t.year, t.month) <= (_ty, _tm)
                ]
        elif _f_from:
            _fp = _f_from.split("-"); _fy, _fm = int(_fp[0]), int(_fp[1])
            twine_inventories = [
                t for t in twine_inventories
                if t.year and t.month and (t.year, t.month) >= (_fy, _fm)
            ]
        elif _f_to:
            _tp = _f_to.split("-"); _ty, _tm = int(_tp[0]), int(_tp[1])
            twine_inventories = [
                t for t in twine_inventories
                if t.year and t.month and (t.year, t.month) <= (_ty, _tm)
            ]
        elif _f_year and _f_month:
            twine_inventories = [
                t for t in twine_inventories
                if t.year == int(_f_year) and t.month == int(_f_month)
            ]
        elif _f_year:
            twine_inventories = [t for t in twine_inventories if t.year == int(_f_year)]
        elif _f_month:
            twine_inventories = [t for t in twine_inventories if t.month == int(_f_month)]
    except (ValueError, IndexError, TypeError):
        pass

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "save_calculated":
            # Recompute live values server-side and save to the selected record(s)
            def _calc_live_for_entry(entry, summary_year, summary_month):
                twine_full = (entry.twine or '').strip()
                twine_code = twine_full.split('-')[0].strip() if '-' in twine_full else twine_full
                opening_val = float(entry.opening_stock or 0)
                stock_val = 0.0
                try:
                    from .models import Materials as _M, Product as _P
                    _mat = _M.objects.filter(code=twine_code).first()
                    _syns = [twine_code]
                    if _mat and _mat.name:
                        _syns.append(_mat.name)
                    _syns.extend(list(_P.objects.filter(material__code=twine_code).values_list('code', flat=True)))
                    for _pur in Purchase.objects.filter(is_twine=True, delivery_date__year=summary_year, delivery_date__month=summary_month):
                        _mc = _pur.material_code or ''
                        _m = _pur.material or ''
                        _match = False
                        if _mc and _mc in _syns:
                            _match = True
                        elif _m and any(s in _m for s in _syns):
                            _match = True
                        elif _m and twine_code in _m:
                            _match = True
                        elif _mc and _mat and _mat.name and _mat.name in _mc:
                            _match = True
                        if _match and _pur.quantity_weight:
                            stock_val += float(_pur.quantity_weight)
                except Exception:
                    stock_val = float(entry.stock_in or 0)
                waste_val = float(entry.waste_used or 0)
                cons = _sales_twine_consumption(summary_year, summary_month)
                sales_val = float(cons.get(twine_code, 0) or 0)
                balance_val = opening_val + stock_val - sales_val - waste_val
                daily_val = float(entry.daily_usage or 0)
                if daily_val > 0 and balance_val > 0:
                    days_val = _math.ceil(balance_val / daily_val)
                elif daily_val > 0 and balance_val <= 0:
                    days_val = 0
                else:
                    days_val = None
                # est stock out date (same basis as refresh)
                est_stock_out_date = None
                if daily_val > 0 and balance_val > 0:
                    from datetime import date as _date, timedelta as _td
                    est_stock_out_date = _date.today() + _td(days=int(days_val)) if days_val is not None else None
                return stock_val, sales_val, balance_val, days_val, est_stock_out_date

            pk = request.POST.get("ti_key")
            month_year_raw = request.POST.get("summary_month_year") or ""
            updated = 0
            if pk:
                entry = TwineInventory.objects.filter(ti_key=pk).first()
                if entry and entry.month and entry.year:
                    s_in, s_out, bal, days, est_dt = _calc_live_for_entry(entry, entry.year, entry.month)
                    entry.stock_in = Decimal(str(round(s_in, 2)))
                    entry.sales_out = Decimal(str(round(s_out, 2)))
                    entry.balance = Decimal(str(round(bal, 2)))
                    entry.days_left = days
                    if est_dt is not None:
                        entry.est_stock_out_date = est_dt
                    entry.save()
                    updated = 1
            elif month_year_raw:
                try:
                    parts = month_year_raw.split("-")
                    y = int(parts[0]); m = int(parts[1])
                except Exception:
                    y = m = None
                if y and m:
                    for entry in TwineInventory.objects.filter(month=m, year=y):
                        s_in, s_out, bal, days, est_dt = _calc_live_for_entry(entry, y, m)
                        entry.stock_in = Decimal(str(round(s_in, 2)))
                        entry.sales_out = Decimal(str(round(s_out, 2)))
                        entry.balance = Decimal(str(round(bal, 2)))
                        entry.days_left = days
                        if est_dt is not None:
                            entry.est_stock_out_date = est_dt
                        entry.save()
                        updated += 1
            if updated:
                messages.success(request, f"Calculated twine inventory values saved ({updated} record(s)).")
            else:
                messages.warning(request, "No twine inventory record(s) updated.")
            # preserve selected summary period
            redirect_month_year = month_year_raw or request.POST.get("month_year") or ""
            if redirect_month_year:
                from django.urls import reverse as _reverse
                return redirect(f"{_reverse('twine_inventory_entry')}?month_year={redirect_month_year}")
            return redirect("twine_inventory_entry")

        if action == "delete":
            pk = request.POST.get("ti_key")
            if pk:
                TwineInventory.objects.filter(ti_key=pk).delete()
                messages.success(request, "Twine Inventory entry deleted successfully.")
            return redirect("twine_inventory_entry")

        if action == "carry_forward":
            month_year_raw = request.POST.get("month_year") or ""
            if month_year_raw:
                try:
                    parts = month_year_raw.split("-")
                    year = int(parts[0])
                    month = int(parts[1])
                except (ValueError, IndexError, TypeError):
                    month = year = None
            
            if month and year:
                # Calculate previous month and year
                prev_month = month - 1
                prev_year = year
                if prev_month == 0:
                    prev_month = 12
                    prev_year = year - 1
                
                # Get all entries from previous month
                prev_entries = TwineInventory.objects.filter(month=prev_month, year=prev_year)
                
                if prev_entries.exists():
                    # Carry forward each entry
                    for prev_ti in prev_entries:
                        # Check if entry already exists for current month and twine
                        existing_ti = TwineInventory.objects.filter(month=month, year=year, twine=prev_ti.twine).first()
                        if not existing_ti:
                            # Create new entry with previous month's balance as opening stock
                            TwineInventory.objects.create(
                                month=month,
                                year=year,
                                twine=prev_ti.twine,
                                opening_stock=prev_ti.balance,
                                stock_in=Decimal("0"),
                                sales_out=Decimal("0"),
                                waste_used=Decimal("0"),
                                daily_usage=prev_ti.daily_usage,
                                usage_basis=prev_ti.usage_basis,
                                days_left=None,
                                est_stock_out_date=None,
                                remark=f"Carried forward from {prev_year}-{prev_month:02d}"
                            )
                    messages.success(request, f"Carried forward {prev_entries.count()} entries from previous month.")
                else:
                    messages.warning(request, "No entries found in previous month to carry forward.")
            else:
                messages.error(request, "Invalid Year-Month selected.")
            return redirect("twine_inventory_entry")

        if action == "carry_forward_selected":
            selected_keys_json = request.POST.get("selected_keys") or "[]"
            target_month = request.POST.get("target_month") or ""
            
            try:
                selected_keys = json.loads(selected_keys_json)
            except json.JSONDecodeError:
                return JsonResponse({"success": False, "error": "Invalid selected keys format"})
            
            if not selected_keys:
                return JsonResponse({"success": False, "error": "No items selected"})
            
            # Parse target month
            try:
                parts = target_month.split("-")
                target_year = int(parts[0])
                target_month_num = int(parts[1])
            except (ValueError, IndexError, TypeError):
                return JsonResponse({"success": False, "error": "Invalid target month format"})
            
            # Get selected inventory entries
            selected_entries = TwineInventory.objects.filter(ti_key__in=selected_keys)
            
            if not selected_entries.exists():
                return JsonResponse({"success": False, "error": "Selected entries not found"})
            
            carried_count = 0
            for entry in selected_entries:
                # Check if entry already exists for target month and twine
                existing_ti = TwineInventory.objects.filter(
                    month=target_month_num,
                    year=target_year,
                    twine=entry.twine
                ).first()
                
                if not existing_ti:
                    # Create new entry with current balance as opening stock
                    TwineInventory.objects.create(
                        month=target_month_num,
                        year=target_year,
                        twine=entry.twine,
                        opening_stock=entry.balance,
                        stock_in=Decimal("0"),
                        sales_out=Decimal("0"),
                        waste_used=Decimal("0"),
                        daily_usage=entry.daily_usage,
                        usage_basis=entry.usage_basis,
                        days_left=None,
                        est_stock_out_date=None,
                        remark=f"Carried forward from {entry.year}-{entry.month:02d}"
                    )
                    carried_count += 1
            
            return JsonResponse({
                "success": True,
                "message": f"Carried forward {carried_count} entries to {target_year}-{target_month_num:02d}"
            })

        month_year_raw = request.POST.get("month_year") or ""
        ti_key = request.POST.get("ti_key") or ""
        month = None
        year = None
        if month_year_raw:
            try:
                parts = month_year_raw.split("-")
                year = int(parts[0])
                month = int(parts[1])
            except (ValueError, IndexError, TypeError):
                month = year = None

        twine = request.POST.get("twine") or ""
        opening_stock = Decimal(request.POST.get("opening_stock") or "0")
        stock_in = Decimal(request.POST.get("stock_in") or "0")
        sales_out = Decimal(request.POST.get("sales_out") or "0")
        waste_used = Decimal(request.POST.get("waste_used") or "0")
        daily_usage = Decimal(request.POST.get("daily_usage") or "0")
        usage_basis = request.POST.get("usage_basis") or "Average"
        days_left = request.POST.get("days_left") or None
        est_stock_out_date = request.POST.get("est_stock_out_date") or None
        remark = request.POST.get("remark") or ""

        try:
            month = int(month) if month else None
            year = int(year) if year else None
        except (ValueError, TypeError):
            month = year = None

        try:
            opening_stock = Decimal(opening_stock)
            stock_in = Decimal(stock_in)
            sales_out = Decimal(sales_out)
            waste_used = Decimal(waste_used)
            daily_usage = Decimal(daily_usage)
        except Exception:
            opening_stock = stock_in = sales_out = waste_used = daily_usage = Decimal("0")

        try:
            days_left = int(days_left) if days_left else None
        except (ValueError, TypeError):
            days_left = None

        if est_stock_out_date:
            try:
                est_stock_out_date = datetime.strptime(est_stock_out_date, "%Y-%m-%d").date()
            except (ValueError, TypeError):
                est_stock_out_date = None

        data = {
            "month": month,
            "year": year,
            "twine": twine,
            "opening_stock": opening_stock,
            "stock_in": stock_in,
            "sales_out": sales_out,
            "waste_used": waste_used,
            "balance": opening_stock + stock_in - sales_out - waste_used,
            "daily_usage": daily_usage,
            "usage_basis": usage_basis,
            "days_left": days_left,
            "est_stock_out_date": est_stock_out_date,
            "remark": remark,
        }

        if ti_key:
            TwineInventory.objects.filter(ti_key=ti_key).update(**data)
        else:
            # Check if a record with the same month, year, and twine already exists
            existing_ti = TwineInventory.objects.filter(month=month, year=year, twine=twine).first()
            if existing_ti:
                TwineInventory.objects.filter(ti_key=existing_ti.ti_key).update(**data)
            else:
                # Preserve the opening stock submitted by the user (changing it
                # must not be overwritten with the previous month's balance).
                TwineInventory.objects.create(**data)

        messages.success(request, "Twine Inventory entry saved successfully.")
        return redirect("twine_inventory_entry")

    ti_data = []
    for ti in twine_inventories:
        ti_data.append({
            "ti_key": ti.ti_key,
            "month": ti.month,
            "year": ti.year,
            "month_year": f"{ti.year}-{ti.month:02d}" if (ti.year and ti.month) else "",
            "twine": ti.twine or "",
            "opening_stock": str(ti.opening_stock),
            "stock_in": str(ti.stock_in),
            "sales_out": str(ti.sales_out),
            "waste_used": str(ti.waste_used),
            "balance": str(ti.balance),
            "daily_usage": str(ti.daily_usage),
            "usage_basis": ti.usage_basis,
            "days_left": ti.days_left,
            "est_stock_out_date": ti.est_stock_out_date.strftime("%Y-%m-%d") if ti.est_stock_out_date else "",
            "remark": ti.remark or "",
        })

    ti_json = json.dumps(ti_data)

    # Full unfiltered dataset for client-side dynamic summary banner updates
    ti_all_data = []
    for ti in TwineInventory.objects.all():
        ti_all_data.append({
            "ti_key": ti.ti_key,
            "month": ti.month,
            "year": ti.year,
            "month_year": f"{ti.year}-{ti.month:02d}" if (ti.year and ti.month) else "",
            "twine": ti.twine or "",
            "opening_stock": str(ti.opening_stock),
            "stock_in": str(ti.stock_in),
            "sales_out": str(ti.sales_out),
            "waste_used": str(ti.waste_used),
            "balance": str(ti.balance),
            "daily_usage": str(ti.daily_usage),
            "usage_basis": ti.usage_basis,
            "days_left": ti.days_left,
            "est_stock_out_date": ti.est_stock_out_date.strftime("%Y-%m-%d") if ti.est_stock_out_date else "",
            "remark": ti.remark or "",
        })
    ti_all_json = json.dumps(ti_all_data)

    # Monthly summary banner: default to latest available period (not wall-clock
    # month, which may have no records); honor ?summary=YYYY-MM override.
    import math as _math
    _sel_summary = request.GET.get("summary", "").strip()
    if _period_pairs:
        _latest_y, _latest_m = _period_pairs[-1]
    else:
        from datetime import date as _date
        _today = _date.today()
        _latest_y, _latest_m = _today.year, _today.month
    summary_year, summary_month = _latest_y, _latest_m
    if _sel_summary:
        try:
            _sp = _sel_summary.split("-")
            _sy, _sm = int(_sp[0]), int(_sp[1])
            if 1 <= _sm <= 12:
                summary_year, summary_month = _sy, _sm
        except (ValueError, IndexError, TypeError):
            pass
    selected_summary = f"{summary_year}-{summary_month:02d}"
    _summary_consumption = _sales_twine_consumption(summary_year, summary_month)
    inventory_summary = []
    for e in TwineInventory.objects.filter(month=summary_month, year=summary_year).order_by('twine'):
        twine_full = (e.twine or '').strip()
        twine_code = twine_full.split('-')[0].strip() if '-' in twine_full else twine_full
        opening_val = float(e.opening_stock or 0)
        # Compute Stock In live from Purchase (is_twine) for this month+material
        stock_val = 0.0
        try:
            from .models import Materials as _M, Product as _P
            _mat = _M.objects.filter(code=twine_code).first()
            _syns = [twine_code]
            if _mat and _mat.name:
                _syns.append(_mat.name)
            _syns.extend(list(_P.objects.filter(material__code=twine_code).values_list('code', flat=True)))
            for _pur in Purchase.objects.filter(is_twine=True, delivery_date__year=summary_year, delivery_date__month=summary_month):
                _mc = _pur.material_code or ''
                _m = _pur.material or ''
                _match = False
                if _mc and _mc in _syns:
                    _match = True
                elif _m and any(s in _m for s in _syns):
                    _match = True
                elif _m and twine_code in _m:
                    _match = True
                elif _mc and _mat and _mat.name and _mat.name in _mc:
                    _match = True
                if _match and _pur.quantity_weight:
                    stock_val += float(_pur.quantity_weight)
        except Exception:
            stock_val = float(e.stock_in or 0)
        waste_val = float(e.waste_used or 0)
        sales_val = float(_summary_consumption.get(twine_code, 0) or 0)
        # Calculated (live) values
        calc_stock_in = stock_val
        calc_sales_out = sales_val
        calc_balance = opening_val + calc_stock_in - calc_sales_out - waste_val
        daily_val = float(e.daily_usage or 0)
        # Recalculate days_left from calculated balance when possible
        if daily_val > 0 and calc_balance > 0:
            calc_days_left = _math.ceil(calc_balance / daily_val)
        elif daily_val > 0 and calc_balance <= 0:
            calc_days_left = 0
        else:
            calc_days_left = None

        # Saved values (from DB record)
        saved_stock_in = float(e.stock_in or 0)
        saved_sales_out = float(e.sales_out or 0)
        saved_balance = float(e.balance or 0)
        saved_days_left = e.days_left

        def _diff(a,b): 
            try:
                return abs(float(a) - float(b)) >= 0.005
            except Exception:
                return str(a) != str(b)

        inventory_summary.append({
            'ti_key': e.ti_key,
            'twine_code': twine_code,
            'twine': twine_full,
            'opening_stock': opening_val,
            # show saved as main; expose calculated for diff display
            'stock_in': saved_stock_in,
            'sales_out': saved_sales_out,
            'waste_used': waste_val,
            'balance': saved_balance,
            'daily_usage': daily_val,
            'days_left': saved_days_left,
            'calc_stock_in': calc_stock_in,
            'calc_sales_out': calc_sales_out,
            'calc_balance': calc_balance,
            'calc_days_left': calc_days_left,
            'diff_stock_in': _diff(calc_stock_in, saved_stock_in),
            'diff_sales_out': _diff(calc_sales_out, saved_sales_out),
            'diff_balance': _diff(calc_balance, saved_balance),
            'diff_days_left': (calc_days_left != saved_days_left),
            'has_diff': _diff(calc_stock_in, saved_stock_in) or _diff(calc_sales_out, saved_sales_out) or _diff(calc_balance, saved_balance) or (calc_days_left != saved_days_left),
        })

    summary_has_diff = any(x.get('has_diff') for x in inventory_summary)
    return render(request, "marania_invoice_app/twine_inventory_entry.html", {
        "twine_inventories": twine_inventories,
        "ti_json": ti_json,
        "materials": materials,
        "inventory_summary": inventory_summary,
        "summary_has_diff": summary_has_diff,
        "summary_month": summary_month,
        "summary_year": summary_year,
        "available_periods": available_periods,
        "available_years": available_years,
        "selected_summary": selected_summary,
        "filter_year": _f_year,
        "filter_month": _f_month,
        "filter_from": _f_from,
        "filter_to": _f_to,
        "ti_all_json": ti_all_json,
    })


def get_twine_inventory_data(request):
    from .models import Purchase, Sales, Materials, TwineInventory, Product
    from decimal import Decimal

    month_year = request.GET.get("month_year", "")
    material_code = request.GET.get("material_code", "")
    twine_value = request.GET.get("twine", "")

    stock_in = Decimal("0")
    sales_out = Decimal("0")
    opening_stock = Decimal("0")
    debug_info = []

    # Parse month_year to get year and month
    try:
        parts = month_year.split("-")
        year = int(parts[0])
        month = int(parts[1])
    except (ValueError, IndexError, TypeError):
        year = month = None

    debug_info.append(f"Request: month_year={month_year}, material_code={material_code}, parsed_year={year}, parsed_month={month}")

    # If the selected month + twine already has a saved inventory record,
    # return those saved values so the entry form can be used for updates.
    if year and month:
        if not material_code and twine_value and "-" in twine_value:
            material_code = twine_value.split("-")[0].strip()
        current_inventory = None
        if twine_value:
            current_inventory = TwineInventory.objects.filter(
                year=year, month=month, twine=twine_value
            ).first()
        if not current_inventory and material_code:
            current_inventory = (
                TwineInventory.objects.filter(year=year, month=month, twine__istartswith=material_code + "-").first()
                or TwineInventory.objects.filter(year=year, month=month, twine__iexact=material_code).first()
            )
        if current_inventory:
            debug_info.append(
                f"Using saved inventory: ti_key={current_inventory.ti_key}, "
                f"opening_stock={current_inventory.opening_stock}, stock_in={current_inventory.stock_in}, "
                f"sales_out={current_inventory.sales_out}, waste_used={current_inventory.waste_used}, "
                f"daily_usage={current_inventory.daily_usage}"
            )
            return JsonResponse({
                "saved": True,
                "ti_key": current_inventory.ti_key,
                "month_year": f"{current_inventory.year}-{current_inventory.month:02d}",
                "twine": current_inventory.twine or twine_value,
                "opening_stock": str(current_inventory.opening_stock or 0),
                "stock_in": str(current_inventory.stock_in or 0),
                "sales_out": str(current_inventory.sales_out or 0),
                "waste_used": str(current_inventory.waste_used or 0),
                "balance": str(current_inventory.balance or 0),
                "daily_usage": str(current_inventory.daily_usage or 0),
                "usage_basis": current_inventory.usage_basis or "Average",
                "days_left": current_inventory.days_left if current_inventory.days_left is not None else "",
                "est_stock_out_date": current_inventory.est_stock_out_date.strftime("%Y-%m-%d") if current_inventory.est_stock_out_date else "",
                "remark": current_inventory.remark or "",
                "debug": debug_info,
            })

    usage_basis_prev = "Average"
    if year and month and material_code:
        # Get material name for matching
        material_name = None
        try:
            material = Materials.objects.get(code=material_code)
            material_name = material.name
            debug_info.append(f"Material found: code={material.code}, name={material.name}, displayname={material.displayname}")
        except Materials.DoesNotExist:
            debug_info.append("Material not found in Materials table")
        
        # Build synonyms list dynamically from Product-Material relationship
        # Get all Product codes that reference this Material
        synonyms = [material_code]
        if material_name:
            synonyms.append(material_name)
        
        # Find all Products that have this material as their foreign key
        products_with_this_material = Product.objects.filter(material__code=material_code)
        product_codes = list(products_with_this_material.values_list('code', flat=True))
        synonyms.extend(product_codes)
        
        debug_info.append(f"Product codes for material {material_code}: {product_codes}")
        debug_info.append(f"Synonyms for matching: {synonyms}")
        
        # Calculate Stock In from Purchase module
        # Filter purchases where is_twine=True and delivery_date is in the selected month
        purchases = Purchase.objects.filter(
            is_twine=True,
            delivery_date__year=year,
            delivery_date__month=month
        )
        debug_info.append(f"Purchases in month: {purchases.count()} found")
        
        for purchase in purchases:
            debug_info.append(f"  - purchase_key={purchase.purchase_key}, material_code={purchase.material_code}, material={purchase.material}, delivery_date={purchase.delivery_date}, quantity_weight={purchase.quantity_weight}, is_twine={purchase.is_twine}")
            
            # Check if purchase matches any synonym
            match_found = False
            if purchase.material_code and purchase.material_code in synonyms:
                match_found = True
                debug_info.append(f"    -> Matched by material_code")
            elif purchase.material and any(synonym in purchase.material for synonym in synonyms):
                match_found = True
                debug_info.append(f"    -> Matched by material field")
            # Also check if material_code appears in material field (partial match)
            elif purchase.material and material_code in purchase.material:
                match_found = True
                debug_info.append(f"    -> Matched by material_code in material field (partial)")
            # Also check if material name appears in material_code field
            elif purchase.material_code and material_name and material_name in purchase.material_code:
                match_found = True
                debug_info.append(f"    -> Matched by material_name in material_code field")
            
            if match_found and purchase.quantity_weight:
                stock_in += purchase.quantity_weight
                debug_info.append(f"    -> Added quantity_weight: {purchase.quantity_weight}")

        # Calculate Sales Out from Sales module: live per-material consumption via P&L breakdowns
        _cons = _sales_twine_consumption(year, month)
        sales_out = _cons.get(material_code, Decimal("0"))
        debug_info.append(f"Sales consumption (P&L twine_for_sale sum) for {material_code}: {sales_out} (all: {_cons})")

        # Calculate Opening Stock from previous month's Balance
        # Calculate previous month and year
        prev_month = month - 1
        prev_year = year
        if prev_month == 0:
            prev_month = 12
            prev_year = year - 1
        
        debug_info.append(f"Looking for previous month: {prev_year}-{prev_month:02d}")
        
        # Get previous month's inventory entry — match by exact twine, then by
        # code prefix (handles display-name differences in the stored twine string)
        prev_inventory = None
        if twine_value:
            prev_inventory = TwineInventory.objects.filter(
                year=prev_year, month=prev_month, twine=twine_value
            ).first()
        if not prev_inventory and material_code:
            prev_inventory = (
                TwineInventory.objects.filter(year=prev_year, month=prev_month, twine__istartswith=material_code + "-").first()
                or TwineInventory.objects.filter(year=prev_year, month=prev_month, twine__iexact=material_code).first()
            )
        
        daily_usage_prev = Decimal("0")
        if prev_inventory:
            opening_stock = prev_inventory.balance
            daily_usage_prev = prev_inventory.daily_usage or Decimal("0")
            usage_basis_prev = prev_inventory.usage_basis or "Average"
            debug_info.append(f"Found previous inventory: ti_key={prev_inventory.ti_key}, balance={prev_inventory.balance}, daily_usage={daily_usage_prev}")
        else:
            debug_info.append("No previous inventory found for this twine")

    fallback_balance = opening_stock + stock_in - sales_out
    return JsonResponse({
        "saved": False,
        "ti_key": "",
        "month_year": f"{year}-{month:02d}" if (year and month) else "",
        "twine": twine_value,
        "stock_in": str(stock_in),
        "sales_out": str(sales_out),
        "opening_stock": str(opening_stock),
        "waste_used": "0",
        "balance": str(fallback_balance),
        "daily_usage": str(daily_usage_prev),
        "usage_basis": usage_basis_prev,
        "days_left": "",
        "est_stock_out_date": "",
        "remark": "",
        "debug": debug_info,
    })


def refresh_twine_inventory(request):
    from .models import Purchase, Sales, Materials, TwineInventory, Product
    from decimal import Decimal

    month_year = request.GET.get("month_year", "")

    try:
        parts = month_year.split("-")
        year = int(parts[0])
        month = int(parts[1])
    except (ValueError, IndexError, TypeError):
        return JsonResponse({"success": False, "error": "Invalid month format"})

    entries = TwineInventory.objects.filter(month=month, year=year)
    if not entries.exists():
        return JsonResponse({"success": False, "error": "No entries found for this month"})

    _consumption = _sales_twine_consumption(year, month)
    results = []
    for entry in entries:
        material_code = entry.twine.split("-")[0].strip() if entry.twine else ""
        material_name = None
        try:
            material = Materials.objects.get(code=material_code)
            material_name = material.name
        except Materials.DoesNotExist:
            pass

        synonyms = [material_code]
        if material_name:
            synonyms.append(material_name)
        products_with_this_material = Product.objects.filter(material__code=material_code)
        product_codes = list(products_with_this_material.values_list('code', flat=True))
        synonyms.extend(product_codes)

        stock_in = Decimal("0")
        purchases = Purchase.objects.filter(
            is_twine=True, delivery_date__year=year, delivery_date__month=month
        )
        for purchase in purchases:
            match_found = False
            if purchase.material_code and purchase.material_code in synonyms:
                match_found = True
            elif purchase.material and any(s in purchase.material for s in synonyms):
                match_found = True
            elif purchase.material and material_code in purchase.material:
                match_found = True
            elif purchase.material_code and material_name and material_name in purchase.material_code:
                match_found = True
            if match_found and purchase.quantity_weight:
                stock_in += purchase.quantity_weight

        sales_out = _consumption.get(material_code, Decimal("0"))

        opening_stock = entry.opening_stock or Decimal("0")
        daily_usage = entry.daily_usage or Decimal("0")

        balance = opening_stock + stock_in - sales_out - (entry.waste_used or Decimal("0"))

        days_left = None
        est_stock_out_date = None
        if daily_usage > 0 and balance > 0:
            from datetime import date, timedelta
            days_left = int((balance / daily_usage).quantize(Decimal("1")))
            est_date = date.today() + timedelta(days=days_left)
            est_stock_out_date = est_date.strftime("%Y-%m-%d")

        TwineInventory.objects.filter(ti_key=entry.ti_key).update(
            stock_in=stock_in,
            sales_out=sales_out,
            balance=balance,
            daily_usage=daily_usage,
            days_left=days_left,
            est_stock_out_date=est_stock_out_date,
        )

        results.append({
            "ti_key": entry.ti_key,
            "twine": entry.twine or "",
            "opening_stock": str(opening_stock),
            "stock_in": str(stock_in),
            "sales_out": str(sales_out),
            "daily_usage": str(daily_usage),
            "balance": str(balance),
            "days_left": days_left,
            "est_stock_out_date": est_stock_out_date or "",
        })

    return JsonResponse({"success": True, "data": results})


def invoice_aging_report(request):
    from .models import (
        Invoice, PaymentAllocation, PaymentReceipt, OpeningBalance,
        Expense, SettlementInvoice, Parties,
    )
    from datetime import date, timedelta
    from decimal import Decimal
    from collections import defaultdict
    import csv
    from django.http import HttpResponse

    # Get filter parameters
    group_by = request.GET.get('group_by', 'customer')  # customer, age, none
    export_format = request.GET.get('export', None)  # csv, pdf, or None
    show_credit = request.GET.get('show_credit', '1') != '0'

    # Pre-aggregate allocation totals (avoids N+1 queries)
    def _alloc_map(field):
        out = {}
        for row in PaymentAllocation.objects.filter(**{field + '__isnull': False}).values(field).annotate(total=Sum('allocated_amount')):
            out[row[field]] = row['total'] or Decimal('0')
        return out

    inv_alloc = _alloc_map('invoice__invoice_number')
    pay_alloc = _alloc_map('payment_id')
    ob_alloc = _alloc_map('opening_balance_id')
    exp_alloc = _alloc_map('expense_id')
    si_alloc = _alloc_map('settlement_invoice_id')

    party_names = {p.code: p.name for p in Parties.objects.all()}

    # Build open items and customer credits using the SAME rules as Outstanding Payment List:
    #   Debit / open items: Opening Balance (Debit), Invoices, Customer Expenses, Settlement Invoices, Adjustment(Dr) receipts
    #   Credits: Opening Balance (Credit), unallocated receipt balances (Payment / Adjustment(Cr))
    aging_data = []
    credit_by_customer = defaultdict(lambda: Decimal('0'))
    today = date.today()
    q2 = Decimal('0.01')

    def _age_bucket(age_days):
        if age_days <= 30:
            return '0-30 Days'
        elif age_days <= 60:
            return '31-60 Days'
        elif age_days <= 90:
            return '61-90 Days'
        elif age_days <= 120:
            return '91-120 Days'
        return '120+ Days'

    def _add_item(ref, dt, code, name, gross, allocated, outstanding, item_type, desc=''):
        if dt:
            age_days = (today - dt).days
        else:
            age_days = 0
        aging_data.append({
            'invoice_number': ref,
            'invoice_date': dt,
            'customer_code': code,
            'customer_name': name,
            'item_type': item_type,
            'description': desc,
            'gross_total': gross,
            'total_allocated': allocated,
            'outstanding': outstanding,
            'age_days': age_days,
            'age_bucket': _age_bucket(age_days),
            'payment_status': item_type,
            'customer_credit': Decimal('0.00'),
            'projected_covered': Decimal('0.00'),
            'projected_remaining': outstanding,
            'coverage': 'none',
        })

    # 1) Opening Balances (both Debit = open item, Credit = customer credit)
    for ob in OpeningBalance.objects.all():
        code = ob.customer_id or ''
        if not code:
            continue
        alloc = ob_alloc.get(ob.opening_balance_id, Decimal('0'))
        balance = (ob.amount or Decimal('0')) - alloc
        if balance <= 0:
            continue
        comment = ob.display_comment or ''
        desc = 'Opening Balance' + (f' ({comment})' if comment else '')
        if (ob.balance_type or 'Debit') == 'Credit':
            credit_by_customer[code] += balance
            continue
        ref = ob.ob_number or f'OBAL-{ob.opening_balance_id}'
        _add_item(ref, ob.opening_date, code, party_names.get(code, ''), ob.amount or Decimal('0'), alloc, balance, 'Opening Balance', desc)

    # 2) Invoices (open balance > 0; same as Outstanding Payment List — status-independent)
    for inv in Invoice.objects.all():
        code = inv.customer_code or ''
        alloc = inv_alloc.get(inv.invoice_number, Decimal('0'))
        outstanding = (inv.gross_total or Decimal('0')) - alloc
        if outstanding <= 0:
            continue
        _add_item(inv.invoice_number, inv.invoice_date, code, inv.customer_name or party_names.get(code, ''),
                  inv.gross_total or Decimal('0'), alloc, outstanding, 'Invoice', 'Invoice issued')

    # 3) Customer Expenses
    for exp in Expense.objects.filter(bill_to='Customer'):
        vendor = exp.vendor or ''
        if not vendor or vendor == 'Not Applicable':
            continue
        code = vendor.split('-')[0].strip()
        alloc = exp_alloc.get(exp.expense_id, Decimal('0'))
        outstanding = (exp.expense_amount or Decimal('0')) - alloc
        if outstanding <= 0:
            continue
        comment = exp.display_comment or ''
        desc = (exp.expense_category or 'Expense') + (f' ({comment})' if comment else '')
        _add_item(f'EXP-{exp.expense_id}', exp.expense_date, code, party_names.get(code, ''),
                  exp.expense_amount or Decimal('0'), alloc, outstanding, 'Expense', desc)

    # 4) Settlement Invoices
    for si in SettlementInvoice.objects.all():
        code = si.customer_id or ''
        alloc = si_alloc.get(si.settlement_id, Decimal('0'))
        outstanding = (si.amount or Decimal('0')) - alloc
        if outstanding <= 0:
            continue
        comment = si.display_comment or ''
        desc = 'Settlement Invoice Issued' + (f' ({comment})' if comment else '')
        _add_item(si.settlement_invoice_number, si.settlement_date, code, party_names.get(code, ''),
                  si.amount or Decimal('0'), alloc, outstanding, 'Settlement', desc)

    # 5) Payment Receipts: unallocated balance = credit (Payment / Adjustment(Cr)) or open item (Adjustment(Dr))
    for receipt in PaymentReceipt.objects.all():
        code = receipt.customer_id or ''
        if not code:
            continue
        alloc = pay_alloc.get(receipt.payment_id, Decimal('0'))
        available = (receipt.total_received or Decimal('0')) - alloc
        if available <= 0:
            continue
        if receipt.allocation_status == 'Fully Allocated':
            continue
        ttype = receipt.transaction_type or 'Payment'
        if ttype == 'Adjustment(Dr)':
            comment = receipt.display_comment or ''
            desc = 'Payment Adjustment(Dr)' + (f' ({comment})' if comment else '')
            _add_item(receipt.receipt_no, receipt.payment_date, code, party_names.get(code, ''),
                      available, Decimal('0'), available, 'Adjustment (Dr)', desc)
        else:
            credit_by_customer[code] += available

    # Projected FIFO coverage: apply each customer's credit to oldest open items first.
    # Projection only; does NOT change actual allocations or invoice status.
    by_customer = defaultdict(list)
    for item in aging_data:
        by_customer[item['customer_code'] or ''].append(item)

    for code, items in by_customer.items():
        # Stable chronological order (oldest first) — matches Outstanding Payment List ordering
        items.sort(key=lambda x: x['invoice_date'] or date.min)
        credit = credit_by_customer.get(code, Decimal('0'))
        net_credit = credit if credit > 0 else Decimal('0')
        remaining_credit = net_credit
        for it in items:
            out = it['outstanding'] or Decimal('0')
            if show_credit and out > 0 and remaining_credit > 0:
                covered = min(out, remaining_credit)
                remaining_credit -= covered
            else:
                covered = Decimal('0')
            covered = covered.quantize(q2)
            remaining = (out - covered) if out > 0 else out
            it['customer_credit'] = credit.quantize(q2)
            it['projected_covered'] = covered
            it['projected_remaining'] = remaining
            if covered <= 0:
                it['coverage'] = 'none'
            elif covered >= out:
                it['coverage'] = 'full'
            else:
                it['coverage'] = 'partial'

    # Customer / age filters + export column-set options
    customer_filter = request.GET.get('customer', '')
    export_columns = request.GET.get('export_columns', 'full')
    if export_columns not in ('full', 'customer_detail', 'customer_summary'):
        export_columns = 'full'

    age_range = request.GET.get('age_range', 'all') or 'all'
    min_age_raw = (request.GET.get('min_age') or '').strip()
    max_age_raw = (request.GET.get('max_age') or '').strip()
    preset_bounds = {
        'above_30': (31, None, 'Above 30 Days'),
        'above_60': (61, None, 'Above 60 Days (2 Months)'),
        'above_90': (91, None, 'Above 90 Days'),
        'above_120': (121, None, 'Above 120 Days'),
        '0_30': (0, 30, '0-30 Days'),
        '31_60': (31, 60, '31-60 Days'),
        '61_90': (61, 90, '61-90 Days'),
        '91_120': (91, 120, '91-120 Days'),
        '120_plus': (121, None, '120+ Days'),
    }
    if age_range not in preset_bounds and age_range not in ('all', 'custom'):
        age_range = 'all'
    min_days = None
    max_days = None
    age_filter_label = ''
    if age_range in preset_bounds:
        min_days, max_days, age_filter_label = preset_bounds[age_range]
    elif age_range == 'custom' or (age_range == 'all' and (min_age_raw or max_age_raw)):
        if age_range == 'all' and (min_age_raw or max_age_raw):
            age_range = 'custom'
        try:
            min_days = int(min_age_raw) if min_age_raw else None
        except ValueError:
            min_days = None
        try:
            max_days = int(max_age_raw) if max_age_raw else None
        except ValueError:
            max_days = None
        parts = []
        if min_days is not None:
            parts.append(f'Min {min_days} Days')
        if max_days is not None:
            parts.append(f'Max {max_days} Days')
        age_filter_label = ' & '.join(parts) if parts else ''

    # Customer dropdown: customers present in this report (open items or credit-only)
    customer_options_map = {}
    for item in aging_data:
        code = item['customer_code'] or ''
        if code:
            customer_options_map.setdefault(code, item['customer_name'] or party_names.get(code, ''))
    for code, credit in credit_by_customer.items():
        if credit > 0 and code and code not in customer_options_map:
            customer_options_map[code] = party_names.get(code, '')
    customer_options = [{'code': k, 'name': v} for k, v in customer_options_map.items()]
    customer_options.sort(key=lambda x: (x['name'] or '').lower())

    if customer_filter:
        aging_data = [i for i in aging_data if (i['customer_code'] or '') == customer_filter]
    if min_days is not None or max_days is not None:
        aging_data = [
            i for i in aging_data
            if (min_days is None or i['age_days'] >= min_days)
            and (max_days is None or i['age_days'] <= max_days)
        ]

    display_by_customer = defaultdict(list)
    for item in aging_data:
        display_by_customer[item['customer_code'] or ''].append(item)

    # Group data based on selection
    customer_group_summary = {}
    if group_by == 'customer':
        grouped_data = {}
        for item in aging_data:
            customer_key = f"{item['customer_code']}-{item['customer_name']}"
            if customer_key not in grouped_data:
                grouped_data[customer_key] = []
            grouped_data[customer_key].append(item)
        for customer_key, items in grouped_data.items():
            code = items[0]['customer_code'] or ''
            credit = credit_by_customer.get(code, Decimal('0'))
            grp_out = sum((i['outstanding'] or Decimal('0')) for i in items)
            credit_pos = credit if credit > 0 else Decimal('0')
            customer_group_summary[customer_key] = {
                'outstanding': grp_out,
                'credit': credit,
                'net': grp_out - credit_pos if grp_out > credit_pos else Decimal('0'),
                'excess': credit_pos - grp_out if credit_pos > grp_out else Decimal('0'),
                'projected_remaining': sum((i['projected_remaining'] or Decimal('0')) for i in items),
            }
        # Ensure rows within each customer group are in chronological order
        for customer_key, items in grouped_data.items():
            items.sort(key=lambda x: x['invoice_date'] or date.min)
    elif group_by == 'age':
        grouped_data = {}
        for item in aging_data:
            if item['age_bucket'] not in grouped_data:
                grouped_data[item['age_bucket']] = []
            grouped_data[item['age_bucket']].append(item)
        for bucket, items in grouped_data.items():
            items.sort(key=lambda x: x['invoice_date'] or date.min)
    else:
        grouped_data = None  # No grouping
        aging_data.sort(key=lambda x: x['invoice_date'] or date.min)

    # Customers that have unallocated credit but no open debit items in this report
    unallocated_only_customers = []
    for code, credit in credit_by_customer.items():
        if customer_filter and code != customer_filter:
            continue
        if credit > 0 and code not in display_by_customer:
            unallocated_only_customers.append({
                'customer_code': code,
                'unallocated_credit': credit.quantize(q2),
            })
    unallocated_only_customers.sort(key=lambda x: str(x['customer_code']))

    # Calculate summary statistics
    total_outstanding = sum(item['outstanding'] for item in aging_data)
    total_invoices = len(aging_data)

    # Per-customer net after unallocated credit (matches Outstanding Payment List net balance)
    total_credit_in_report = Decimal('0')
    net_outstanding = Decimal('0')
    excess_credit = Decimal('0')
    for code, items in display_by_customer.items():
        cust_out = sum((i['outstanding'] or Decimal('0')) for i in items)
        credit = credit_by_customer.get(code, Decimal('0'))
        credit_pos = credit if credit > 0 else Decimal('0')
        total_credit_in_report += credit_pos
        if cust_out > credit_pos:
            net_outstanding += cust_out - credit_pos
        elif credit_pos > cust_out:
            excess_credit += credit_pos - cust_out

    # Per-customer summary rows (used by the 'Customer Summary' downloadable column set)
    summary_codes = list(display_by_customer.keys())
    if not customer_filter:
        for c in unallocated_only_customers:
            if c['customer_code'] not in summary_codes:
                summary_codes.append(c['customer_code'])
    customer_summary_rows = []
    for code in summary_codes:
        items = display_by_customer.get(code, [])
        cust_out = sum((i['outstanding'] or Decimal('0')) for i in items)
        credit = credit_by_customer.get(code, Decimal('0'))
        credit_pos = credit if credit > 0 else Decimal('0')
        name = items[0]['customer_name'] if items else party_names.get(code, '')
        customer_summary_rows.append({
            'customer_code': code,
            'customer_name': name,
            'open_items': len(items),
            'outstanding': cust_out,
            'credit': credit,
            'net': cust_out - credit_pos if cust_out > credit_pos else Decimal('0'),
            'excess': credit_pos - cust_out if credit_pos > cust_out else Decimal('0'),
        })
    customer_summary_rows.sort(key=lambda r: (r['customer_name'] or '').lower())

    # Calculate outstanding by age buckets
    age_bucket_totals = {
        '0_30_Days': sum(item['outstanding'] for item in aging_data if item['age_bucket'] == '0-30 Days'),
        '31_60_Days': sum(item['outstanding'] for item in aging_data if item['age_bucket'] == '31-60 Days'),
        '61_90_Days': sum(item['outstanding'] for item in aging_data if item['age_bucket'] == '61-90 Days'),
        '91_120_Days': sum(item['outstanding'] for item in aging_data if item['age_bucket'] == '91-120 Days'),
        '120_plus_Days': sum(item['outstanding'] for item in aging_data if item['age_bucket'] == '120+ Days'),
    }

    # Export to CSV
    if export_format == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="invoice_aging_report.csv"'
        writer = csv.writer(response)

        if export_columns == 'customer_summary':
            writer.writerow([
                'Customer Code', 'Customer Name', 'Open Items', 'Total Outstanding',
                'Unallocated Credit', 'Net After Credit (Projected)', 'Excess Credit'
            ])
            for row in customer_summary_rows:
                writer.writerow([
                    row['customer_code'], row['customer_name'], row['open_items'],
                    row['outstanding'], row['credit'], row['net'], row['excess'],
                ])
        elif export_columns == 'customer_detail':
            writer.writerow([
                'Reference Number', 'Date', 'Customer Code', 'Customer Name', 'Type',
                'Outstanding', 'Projected Remaining', 'Age Days', 'Age Bucket'
            ])
            for item in aging_data:
                writer.writerow([
                    item['invoice_number'],
                    item['invoice_date'],
                    item['customer_code'],
                    item['customer_name'],
                    item['item_type'],
                    item['outstanding'],
                    item['projected_remaining'],
                    item['age_days'],
                    item['age_bucket'],
                ])
        else:
            writer.writerow([
                'Reference Number', 'Date', 'Customer Code', 'Customer Name', 'Type',
                'Gross Total', 'Total Allocated', 'Outstanding', 'Age Days',
                'Age Bucket', 'Customer Unallocated Credit',
                'Projected Coverage', 'Projected Remaining'
            ])
            for item in aging_data:
                writer.writerow([
                    item['invoice_number'],
                    item['invoice_date'],
                    item['customer_code'],
                    item['customer_name'],
                    item['item_type'],
                    item['gross_total'],
                    item['total_allocated'],
                    item['outstanding'],
                    item['age_days'],
                    item['age_bucket'],
                    item['customer_credit'],
                    item['coverage'],
                    item['projected_remaining'],
                ])

        return response

    # Export to PDF
    if export_format == 'pdf':
        from django.template.loader import render_to_string
        from weasyprint import HTML

        html_string = render_to_string('marania_invoice_app/invoice_aging_report_pdf.html', {
            'aging_data': aging_data,
            'grouped_data': grouped_data,
            'customer_group_summary': customer_group_summary,
            'group_by': group_by,
            'today': today,
            'show_credit': show_credit,
            'total_outstanding': total_outstanding,
            'total_unallocated_credit': total_credit_in_report,
            'net_outstanding': net_outstanding,
            'unallocated_only_customers': unallocated_only_customers,
            'export_columns': export_columns,
            'customer_summary_rows': customer_summary_rows,
            'selected_customer': customer_filter,
            'age_filter_label': age_filter_label,
        })

        html = HTML(string=html_string)
        pdf_file = html.write_pdf()

        response = HttpResponse(pdf_file, content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="invoice_aging_report.pdf"'
        return response

    # Render HTML page
    return render(request, 'marania_invoice_app/invoice_aging_report.html', {
        'aging_data': aging_data,
        'grouped_data': grouped_data,
        'customer_group_summary': customer_group_summary,
        'group_by': group_by,
        'today': today,
        'show_credit': show_credit,
        'total_outstanding': total_outstanding,
        'total_invoices': total_invoices,
        'total_unallocated_credit': total_credit_in_report,
        'net_outstanding': net_outstanding,
        'excess_credit': excess_credit,
        'unallocated_only_customers': unallocated_only_customers,
        'age_bucket_totals': age_bucket_totals,
        'customer_options': customer_options,
        'selected_customer': customer_filter,
        'export_columns': export_columns,
        'age_range': age_range,
        'min_age_value': min_age_raw if age_range == 'custom' else '',
        'max_age_value': max_age_raw if age_range == 'custom' else '',
        'age_filter_label': age_filter_label,
    })

def _format_inr(value):
    """Format a number with Indian digit grouping, e.g. 156768 -> 1,56,768.00"""
    from decimal import Decimal
    try:
        val = Decimal(str(value or 0))
    except Exception:
        val = Decimal('0')
    negative = val < 0
    val = abs(val).quantize(Decimal('0.01'))
    sval = f"{val:.2f}"
    int_part, dec_part = sval.split('.')
    if len(int_part) > 3:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        int_part = ','.join(groups + [last3])
    return ('-' if negative else '') + int_part + '.' + dec_part


def customer_statement_view(request):
    """Statement Preparation — customer ledger account for a date range."""
    from .models import (
        Parties, Invoice, PaymentReceipt, OpeningBalance, Expense,
        SettlementInvoice, CompanySettings,
    )
    from datetime import date, datetime, timedelta
    from decimal import Decimal
    import csv
    from django.http import HttpResponse
    from django.utils.dateparse import parse_date

    today = date.today()
    customer_code = (request.GET.get('customer') or '').strip()
    start_raw = (request.GET.get('start_date') or '').strip()
    end_raw = (request.GET.get('end_date') or '').strip()
    export_format = request.GET.get('export') or ''
    show_remarks = request.GET.get('show_remarks') == '1'

    default_start = today.replace(day=1)
    start_date = parse_date(start_raw) if start_raw else None
    end_date = parse_date(end_raw) if end_raw else None
    date_error = ''
    if start_raw and not start_date:
        date_error = 'Invalid start date.'
    if end_raw and not end_date:
        date_error = 'Invalid end date.'
    if not start_date and not date_error:
        start_date = default_start
    if start_date and end_date and end_date < start_date:
        date_error = 'End date cannot be before Start date.'

    parties = Parties.objects.all().order_by('name')
    selected_party = Parties.objects.filter(code=customer_code).first() if customer_code else None
    company = CompanySettings.objects.first()

    statement = None
    if selected_party and not date_error:
        q2 = Decimal('0.01')
        transactions = []
        code = selected_party.code

        # 1) Opening Balance records
        for ob in OpeningBalance.objects.filter(customer__code=code).exclude(status='Cancelled'):
            if not ob.opening_date:
                continue
            amt = Decimal(ob.amount or 0)
            comment = ob.display_comment or ''
            desc = 'Opening Balance' + (f' ({comment})' if comment else '')
            is_debit = (ob.balance_type or 'Debit') != 'Credit'
            transactions.append({
                'date': ob.opening_date,
                'particulars': desc,
                'vtype': 'Opening Balance',
                'vno': ob.ob_number or f'OBAL-{ob.opening_balance_id}',
                'debit': amt if is_debit else Decimal('0'),
                'credit': Decimal('0') if is_debit else amt,
                'rank': 0,
            })

        # 2) Sales Invoices (Debit)
        for inv in Invoice.objects.filter(customer_code=code).exclude(payment_status='Cancelled'):
            if not inv.invoice_date:
                continue
            amt = Decimal(inv.gross_total or 0)
            remark = (inv.remark or '').strip()
            desc = 'Sales GST' + (f' - {remark}' if (show_remarks and remark) else '')
            transactions.append({
                'date': inv.invoice_date,
                'particulars': desc,
                'vtype': 'Sales GST',
                'vno': inv.invoice_number or '',
                'debit': amt,
                'credit': Decimal('0'),
                'rank': 1,
            })

        # 3) Customer Expenses (Debit)
        for exp in Expense.objects.filter(bill_to='Customer'):
            vendor = exp.vendor or ''
            if not vendor or vendor == 'Not Applicable':
                continue
            if vendor.split('-')[0].strip() != code:
                continue
            if not exp.expense_date:
                continue
            amt = Decimal(exp.expense_amount or 0)
            comment = exp.display_comment or ''
            desc = exp.expense_category or 'Expense'
            if comment:
                desc += f' - {comment}'
            transactions.append({
                'date': exp.expense_date,
                'particulars': desc,
                'vtype': 'Expense',
                'vno': f'EXP-{exp.expense_id}',
                'debit': amt,
                'credit': Decimal('0'),
                'rank': 2,
            })

        # 4) Settlement Invoices (Debit)
        for si in SettlementInvoice.objects.filter(customer__code=code).exclude(status='Cancelled'):
            if not si.settlement_date:
                continue
            amt = Decimal(si.amount or 0)
            comment = si.display_comment or ''
            desc = 'Settlement Invoice' + (f' - {comment}' if comment else '')
            transactions.append({
                'date': si.settlement_date,
                'particulars': desc,
                'vtype': 'Settlement',
                'vno': si.settlement_invoice_number or '',
                'debit': amt,
                'credit': Decimal('0'),
                'rank': 3,
            })

        # 5) Payment Receipts — Payment / Adjustment(Cr) = Credit, Adjustment(Dr) = Debit
        for receipt in PaymentReceipt.objects.filter(customer__code=code):
            if not receipt.payment_date:
                continue
            amt = Decimal(receipt.total_received or 0)
            ttype = receipt.transaction_type or 'Payment'
            comment = receipt.display_comment or ''
            if ttype == 'Adjustment(Cr)':
                desc = 'Payment Adjustment (Cr)'
                is_debit = False
                vtype = 'Adjustment (Cr)'
                rank = 5
            elif ttype == 'Adjustment(Dr)':
                desc = 'Payment Adjustment (Dr)'
                is_debit = True
                vtype = 'Adjustment (Dr)'
                rank = 5
            else:
                desc = 'Payment Received'
                is_debit = False
                vtype = 'Receipt'
                rank = 4
            if receipt.payment_mode:
                desc += f' - {receipt.payment_mode}'
            if comment:
                desc += f' - {comment}'
            transactions.append({
                'date': receipt.payment_date,
                'particulars': desc,
                'vtype': vtype,
                'vno': receipt.receipt_no or '',
                'debit': amt if is_debit else Decimal('0'),
                'credit': Decimal('0') if is_debit else amt,
                'rank': rank,
            })

        transactions.sort(key=lambda t: (t['date'], t['rank']))

        # Opening balance = net of all transactions before start date
        opening_balance = Decimal('0.00')
        for t in transactions:
            if t['date'] < start_date:
                opening_balance += (t['debit'] or Decimal('0')) - (t['credit'] or Decimal('0'))
        opening_balance = opening_balance.quantize(q2)

        # Period transactions
        period_txns = [
            t for t in transactions
            if t['date'] >= start_date and (end_date is None or t['date'] <= end_date)
        ]

        running = opening_balance
        rows = []
        total_debit = Decimal('0.00')
        total_credit = Decimal('0.00')
        for t in period_txns:
            debit = (t['debit'] or Decimal('0')).quantize(q2)
            credit = (t['credit'] or Decimal('0')).quantize(q2)
            running += debit - credit
            total_debit += debit
            total_credit += credit
            bal_type = 'Dr' if running > 0 else ('Cr' if running < 0 else '')
            rows.append({
                'date': t['date'],
                'particulars': t['particulars'],
                'to_by': 'To' if debit > 0 else 'By',
                'vtype': t['vtype'],
                'vno': t['vno'],
                'debit': debit,
                'credit': credit,
                'debit_display': _format_inr(debit) if debit else '',
                'credit_display': _format_inr(credit) if credit else '',
                'balance': abs(running),
                'balance_display': _format_inr(abs(running)),
                'balance_type': bal_type,
            })

        closing_balance = running.quantize(q2)
        closing_type = 'Dr' if closing_balance > 0 else ('Cr' if closing_balance < 0 else '')
        opening_type = 'Dr' if opening_balance > 0 else ('Cr' if opening_balance < 0 else '')
        opening_debit = opening_balance if opening_balance > 0 else Decimal('0')
        opening_credit = -opening_balance if opening_balance < 0 else Decimal('0')

        statement = {
            'customer': selected_party,
            'start_date': start_date,
            'end_date': end_date,
            'opening_balance': opening_balance,
            'opening_debit_display': _format_inr(opening_debit) if opening_debit else '',
            'opening_credit_display': _format_inr(opening_credit) if opening_credit else '',
            'opening_balance_display': _format_inr(abs(opening_balance)),
            'opening_type': opening_type,
            'rows': rows,
            'total_debit': total_debit,
            'total_credit': total_credit,
            'total_debit_display': _format_inr(total_debit),
            'total_credit_display': _format_inr(total_credit),
            'closing_balance': closing_balance,
            'closing_balance_display': _format_inr(abs(closing_balance)),
            'closing_type': closing_type,
        }

        # CSV download
        if export_format == 'csv':
            response = HttpResponse(content_type='text/csv')
            safe_code = (code or 'customer').replace(' ', '_')
            response['Content-Disposition'] = f'attachment; filename="statement_{safe_code}_{start_date}_{end_date or "open"}.csv"'
            writer = csv.writer(response)
            writer.writerow(['Customer', selected_party.name])
            writer.writerow(['Period', f"{start_date.strftime('%d-%b-%Y')} to {end_date.strftime('%d-%b-%Y') if end_date else 'Open-ended'}"])
            writer.writerow([])
            writer.writerow(['Date', 'Particulars', 'Transaction Type', 'Document No.', 'Debit', 'Credit', 'Balance', 'Dr/Cr'])
            writer.writerow([
                start_date.strftime('%d-%b-%Y'), 'Opening Balance', '', '',
                opening_debit if opening_debit else '', opening_credit if opening_credit else '',
                abs(opening_balance), opening_type,
            ])
            for r in rows:
                writer.writerow([
                    r['date'].strftime('%d-%b-%Y'), f"{r['to_by']} {r['particulars']}", r['vtype'], r['vno'],
                    r['debit'] if r['debit'] else '', r['credit'] if r['credit'] else '',
                    r['balance'], r['balance_type'],
                ])
            writer.writerow([])
            writer.writerow(['', '', '', 'Total', total_debit, total_credit, '', ''])
            writer.writerow(['', '', '', 'Closing Balance', '', '', abs(closing_balance), closing_type])
            return response

        # PDF download
        if export_format == 'pdf':
            from django.template.loader import render_to_string
            from weasyprint import HTML
            html_string = render_to_string('marania_invoice_app/customer_statement_pdf.html', {
                'company': company,
                'statement': statement,
                'generated_on': today,
            })
            pdf_file = HTML(string=html_string).write_pdf()
            response = HttpResponse(pdf_file, content_type='application/pdf')
            safe_code = (code or 'customer').replace(' ', '_')
            response['Content-Disposition'] = f'attachment; filename="statement_{safe_code}_{start_date}_{end_date or "open"}.pdf"'
            return response

    return render(request, 'marania_invoice_app/customer_statement.html', {
        'parties': parties,
        'selected_code': customer_code,
        'selected_party': selected_party,
        'start_date': start_date,
        'end_date': end_date,
        'date_error': date_error,
        'company': company,
        'statement': statement,
        'today': today,
        'show_remarks': show_remarks,
    })


def trend_analytics(request):
    from datetime import date, datetime, timedelta
    from decimal import Decimal
    import csv
    from django.http import HttpResponse
    from django.core.paginator import Paginator
    
    from marania_invoice_app.analytics.services.product_parser import ProductParser
    from marania_invoice_app.analytics.services.specification_parser import SpecificationParser
    from marania_invoice_app.analytics.services.trend_analytics import TrendAnalyticsService
    from marania_invoice_app.analytics.services.season_analyzer import SeasonAnalyzer
    from marania_invoice_app.analytics.services.recommendation_engine import RecommendationEngine
    from marania_invoice_app.analytics.services.models import TrendFilters
    
    # Initialize services
    product_parser = ProductParser()
    spec_parser = SpecificationParser()
    trend_service = TrendAnalyticsService()
    season_analyzer = SeasonAnalyzer()
    recommendation_engine = RecommendationEngine()
    
    # Get filter parameters from request
    start_date_str = request.GET.get('start_date', '')
    end_date_str = request.GET.get('end_date', '')
    product_codes = request.GET.getlist('product_codes')
    mm_values = request.GET.getlist('mm_values')
    md_values = request.GET.getlist('md_values')
    customers = request.GET.getlist('customers')
    metric = request.GET.get('metric', 'sales')
    
    # Export format
    export_format = request.GET.get('export')
    
    # Pagination
    page = request.GET.get('page', 1)
    page_size = request.GET.get('page_size', 25)
    
    # Set default dates if not provided (last 5 years)
    if not start_date_str:
        end_date_default = date.today()
        start_date_default = end_date_default - timedelta(days=365*5)
        start_date_str = start_date_default.isoformat()
        end_date_str = end_date_default.isoformat()
    
    # Parse dates
    start_date = None
    end_date = None
    if start_date_str:
        try:
            start_date = date.fromisoformat(start_date_str)
        except ValueError:
            pass
    if end_date_str:
        try:
            end_date = date.fromisoformat(end_date_str)
        except ValueError:
            pass
    
    # Create filters object
    filters = TrendFilters(
        start_date=start_date,
        end_date=end_date,
        product_codes=product_codes,
        mm_values=[Decimal(mm) if mm else None for mm in mm_values],
        md_values=[Decimal(md) if md else None for md in md_values],
        customers=customers,
        statuses=[],
        metric=metric
    )
    
    # Get base queryset
    from marania_invoice_app.models import Sales
    sales_queryset = Sales.objects.all()
    
    # Apply filters
    filtered_queryset = trend_service.apply_filters(sales_queryset, filters)
    
    # Normalize sales data
    normalized_sales = trend_service.normalize_sales(filtered_queryset)

    # Previous equivalent period for comparison
    previous_normalized_sales = []
    prev_profit_map = {}
    prev_start = None
    prev_end = None
    if start_date and end_date:
        try:
            duration_days = (end_date - start_date).days
            prev_end = start_date - timedelta(days=1)
            prev_start = prev_end - timedelta(days=duration_days)
            prev_filters = TrendFilters(
                start_date=prev_start,
                end_date=prev_end,
                product_codes=product_codes,
                mm_values=[Decimal(mm) if mm else None for mm in mm_values],
                md_values=[Decimal(md) if md else None for md in md_values],
                customers=customers,
                statuses=[],
                metric=metric,
            )
            prev_qs = trend_service.apply_filters(Sales.objects.all(), prev_filters)
            previous_normalized_sales = trend_service.normalize_sales(prev_qs)
            prev_profit_map = {s.sales_key: (s.profit_loss or Decimal('0')) for s in prev_qs}
        except Exception:
            previous_normalized_sales = []
            prev_profit_map = {}
    
    # Apply MM/MD filters (post-normalization since we need parsed values)
    if filters.mm_values:
        normalized_sales = [s for s in normalized_sales if s.mm in filters.mm_values]
    if filters.md_values:
        normalized_sales = [s for s in normalized_sales if s.md in filters.md_values]
    
    # Calculate analytics
    summary = trend_service.get_summary(normalized_sales)
    monthly_trend = trend_service.get_monthly_trend(normalized_sales, metric)
    product_trends = trend_service.get_product_trends(normalized_sales, metric, top_n=10)
    spec_trends = trend_service.get_specification_trends(normalized_sales, metric, top_n=10)
    product_spec_matrix = trend_service.get_product_specification_matrix(normalized_sales)
    data_quality = trend_service.get_data_quality(normalized_sales)
    
            # Best-Performing Product Analysis with period selection + forecasting
    from datetime import date as _date

    _best_mode = request.GET.get('best_mode', 'monthly')
    if _best_mode not in ('monthly', 'quarterly'):
        _best_mode = 'monthly'

    # Available periods
    _available_years = sorted(set(s.sales_entry_date.year for s in normalized_sales))
    if _best_mode == 'quarterly':
        _available_periods = []
        for y in _available_years:
            for q in (1,2,3,4):
                _available_periods.append(f"{y}-Q{q}")
        # add next 2 quarters
        _today = _date.today()
        for i in range(0, 3):
            m = _today.month + i*3
            y = _today.year
            while m > 12:
                m -= 12; y += 1
            q = (m-1)//3 + 1
            label = f"{y}-Q{q}"
            if label not in _available_periods:
                _available_periods.append(label)
    else:
        _available_periods = []
        for y in _available_years:
            for m in range(1, 13):
                _available_periods.append(f"{y}-{m:02d}")
        # add next 6 months
        _today = _date.today()
        for i in range(1, 7):
            m = _today.month + i
            y = _today.year
            while m > 12:
                m -= 12; y += 1
            label = f"{y}-{m:02d}"
            if label not in _available_periods:
                _available_periods.append(label)

    # Selected periods: from request GET (best_periods) or default current+next month
    _selected = request.GET.getlist('best_periods')
    if not _selected:
        _today = _date.today()
        if _best_mode == 'quarterly':
            q = (_today.month-1)//3 + 1
            _selected = [f"{_today.year}-Q{q}", f"{_today.year}-Q{q if q<4 else 1}"] if False else [f"{_today.year}-Q{q}"]
            # add next quarter
            nq = q+1 if q<4 else 1
            ny = _today.year if q<4 else _today.year+1
            _selected.append(f"{ny}-Q{nq}")
        else:
            _selected = [f"{_today.year}-{_today.month:02d}"]
            # next month
            nm = _today.month + 1
            ny = _today.year
            if nm > 12:
                nm -= 12; ny += 1
            _selected.append(f"{ny}-{nm:02d}")

    # Helper to parse period to (year, month_start, month_end)
    def _parse_period(p):
        p = p.strip()
        if '-Q' in p:
            y, q = p.split('-Q')
            y = int(y); q = int(q)
            ms = (q-1)*3 + 1
            me = q*3
            return ('quarterly', y, ms, me, q)
        parts = p.split('-')
        y = int(parts[0]); m = int(parts[1])
        return ('monthly', y, m, m, None)

                    # Monthly/Quarterly Best-Performing Product Analysis
    _best_mode = request.GET.get('best_mode', 'monthly')
    if _best_mode not in ('monthly', 'quarterly'):
        _best_mode = 'monthly'

    _all_years = sorted(set(s.sales_entry_date.year for s in normalized_sales))

    # Historical range filter (default: last 5 years)
    _best_start_year_str = request.GET.get('best_start_year', '')
    _best_end_year_str = request.GET.get('best_end_year', '')
    _cur_year = date.today().year
    if _best_start_year_str:
        try:
            _best_start_year = int(_best_start_year_str)
        except (ValueError, TypeError):
            _best_start_year = _cur_year if _cur_year in _all_years else ((_all_years[-1] if _all_years else None))
    else:
        _best_start_year = _cur_year if (_all_years and _cur_year in _all_years) else ((_all_years[-1] if _all_years else None))
    if _best_end_year_str:
        try:
            _best_end_year = int(_best_end_year_str)
        except (ValueError, TypeError):
            _best_end_year = _cur_year if _all_years else None
    else:
        _best_end_year = _cur_year if (_all_years and _cur_year in _all_years) else ((_all_years[-1] if _all_years else None))
    if _best_start_year is not None and _best_end_year is not None and _best_start_year > _best_end_year:
        _best_start_year, _best_end_year = _best_end_year, _best_start_year

    def _period_key(sale):
        if _best_mode == 'quarterly':
            q = (sale.sales_entry_date.month - 1) // 3 + 1
            return (sale.sales_entry_date.year, q)
        return (sale.sales_entry_date.year, sale.sales_entry_date.month)

    def _period_label(pk):
        if _best_mode == 'quarterly':
            return f"{pk[0]}-Q{pk[1]}"
        return f"{pk[0]}-{pk[1]:02d}"

    def _period_months(pk):
        if _best_mode == 'quarterly':
            q = pk[1]
            return list(range((q-1)*3+1, q*3+1))
        return [pk[1]]

    # Build profit lookup
    _profit_map = {s.sales_key: (s.profit_loss or Decimal('0')) for s in filtered_queryset}

    # Aggregate
    monthly_groups = {}
    for sale in normalized_sales:
        pk = _period_key(sale)
        prod = sale.product_code or 'Unknown'
        spec = sale.normalized_specification or sale.specification or 'Unknown'
        weight = sale.processed_weight if sale.processed_weight > 0 else sale.initial_weight
        profit = _profit_map.get(sale.sales_key, Decimal('0')) or Decimal('0')
        cust = sale.customer or ''
        if pk not in monthly_groups:
            monthly_groups[pk] = {}
        if prod not in monthly_groups[pk]:
            monthly_groups[pk][prod] = {'product': prod, 'sales': Decimal('0'), 'weight': Decimal('0'), 'orders': 0, 'profit': Decimal('0'), 'specs': {}, 'customers': {}}
        monthly_groups[pk][prod]['sales'] += sale.total_amount
        monthly_groups[pk][prod]['weight'] += weight
        monthly_groups[pk][prod]['orders'] += 1
        monthly_groups[pk][prod]['profit'] += profit
        if cust:
            monthly_groups[pk][prod]['customers'][cust] = monthly_groups[pk][prod]['customers'].get(cust, Decimal('0')) + sale.total_amount
        if spec not in monthly_groups[pk][prod]['specs']:
            monthly_groups[pk][prod]['specs'][spec] = {'spec': spec, 'sales': Decimal('0'), 'weight': Decimal('0'), 'orders': 0, 'profit': Decimal('0'), 'customers': {}}
        monthly_groups[pk][prod]['specs'][spec]['sales'] += sale.total_amount
        monthly_groups[pk][prod]['specs'][spec]['weight'] += weight
        monthly_groups[pk][prod]['specs'][spec]['orders'] += 1
        monthly_groups[pk][prod]['specs'][spec]['profit'] += profit
        if cust:
            monthly_groups[pk][prod]['specs'][spec]['customers'][cust] = monthly_groups[pk][prod]['specs'][spec]['customers'].get(cust, Decimal('0')) + sale.total_amount

    # Top customer helper
    def _top_customer(cust_dict):
        if not cust_dict:
            return ''
        return max(cust_dict.items(), key=lambda kv: kv[1])[0]

    # Build historical results
    monthly_best_products = []
    for pk in sorted(monthly_groups.keys()):
        if _best_start_year is not None and pk[0] < _best_start_year:
            continue
        if _best_end_year is not None and pk[0] > _best_end_year:
            continue
        products = sorted(monthly_groups[pk].values(), key=lambda p: (p['sales'], p['profit']), reverse=True)
        if not products:
            continue
        top_product = products[0]['product']
        for p in products:
            for sp in p['specs'].values():
                sp['top_customer'] = _top_customer(sp['customers'])
            p['top_specs'] = sorted(p['specs'].values(), key=lambda s: (s['sales'], s['profit']), reverse=True)[:3]
            p['is_top'] = (p['product'] == top_product)
        monthly_best_products.append({
            'period': _period_label(pk),
            'year': pk[0],
            'month_num': pk[1],
            'mode': _best_mode,
            'products': products,
        })

    # Projection length (months) - configurable: 3, 6, 9, 12 or custom
    try:
        _proj_months = int(request.GET.get('proj_months', 3))
    except (ValueError, TypeError):
        _proj_months = 3
    if _proj_months < 1:
        _proj_months = 1
    if _proj_months > 36:
        _proj_months = 36

    # Forecast: next N months (or corresponding quarters) based on prior year same period + recent momentum
    _today = date.today()
    _forecast_periods = []
    if _best_mode == 'quarterly':
        _n_quarters = max(1, (_proj_months + 2) // 3)
        q = (_today.month - 1) // 3 + 1
        for i in range(1, _n_quarters + 1):
            nq = q + i
            ny = _today.year
            while nq > 4:
                nq -= 4; ny += 1
            _forecast_periods.append((ny, nq))
    else:
        for i in range(1, _proj_months + 1):
            m = _today.month + i
            y = _today.year
            while m > 12:
                m -= 12; y += 1
            _forecast_periods.append((y, m))

    # Recent momentum: average monthly sales per product over last 3 months
    _recent_cutoff = _today.replace(day=1)
    # compute per-product recent sales (last 3 months)
    _recent_products = {}
    for sale in normalized_sales:
        # last 3 months relative to today
        months_back = (_today.year - sale.sales_entry_date.year) * 12 + (_today.month - sale.sales_entry_date.month)
        if 1 <= months_back <= 3:
            prod = sale.product_code or 'Unknown'
            _recent_products[prod] = _recent_products.get(prod, Decimal('0')) + sale.total_amount

    # prior 3-month average (months 4-6 back)
    _prior_products = {}
    for sale in normalized_sales:
        months_back = (_today.year - sale.sales_entry_date.year) * 12 + (_today.month - sale.sales_entry_date.month)
        if 4 <= months_back <= 6:
            prod = sale.product_code or 'Unknown'
            _prior_products[prod] = _prior_products.get(prod, Decimal('0')) + sale.total_amount

    projected_best_products = []
    for (fy, fm) in _forecast_periods:
        # prior year same period
        if _best_mode == 'quarterly':
            q = fm
            ms = (q-1)*3 + 1; me = q*3
            prior_year = fy - 1
            prior_key = (prior_year, q)
        else:
            ms = me = fm
            prior_year = fy - 1
            prior_key = (prior_year, fm)

        # Use prior year actual data if available
        if prior_key in monthly_groups:
            products = [dict(p) for p in monthly_groups[prior_key].values()]
            # apply momentum
            for p in products:
                prod = p['product']
                recent = _recent_products.get(prod, Decimal('0'))
                prior = _prior_products.get(prod, Decimal('0'))
                if prior > 0:
                    momentum = (recent - prior) / prior
                elif recent > 0:
                    momentum = Decimal('0.1')
                else:
                    momentum = Decimal('0')
                # forecast = prior_year_sales * (1 + momentum), capped
                p['sales'] = p['sales'] * (Decimal('1') + momentum)
                p['profit'] = p['profit'] * (Decimal('1') + momentum)
                p['weight'] = p['weight'] * (Decimal('1') + momentum)
                p['orders'] = int(p['orders'] * (1 + float(momentum)))
                # top specs with momentum
                for sp in p['specs'].values() if isinstance(p['specs'], dict) else []:
                    pass
                p['top_specs'] = sorted(p['specs'].values(), key=lambda s: (s['sales'], s['profit']), reverse=True)[:3] if isinstance(p['specs'], dict) else []
                for sp in p['top_specs']:
                    sp['top_customer'] = _top_customer(sp.get('customers', {}))
                # confidence
                years_with = len(set(s.sales_entry_date.year for s in normalized_sales if (s.product_code or 'Unknown')==prod and ms <= s.sales_entry_date.month <= me))
                if years_with >= 2:
                    p['confidence'] = 'High'
                elif years_with == 1:
                    p['confidence'] = 'Medium'
                else:
                    p['confidence'] = 'Low'
            products = sorted(products, key=lambda p: (p['sales'], p['profit']), reverse=True)
            if products:
                top_product = products[0]['product']
                for p in products:
                    p['is_top'] = (p['product'] == top_product)
            has_data = True
        else:
            products = []
            has_data = False

        if _best_mode == 'quarterly':
            label = f"{fy}-Q{fm}"
        else:
            label = f"{fy}-{fm:02d}"
        projected_best_products.append({
            'period': label,
            'year': fy,
            'month_num': fm,
            'products': products,
            'has_data': has_data,
            'from_year': fy - 1,
        })

    # Growth indicator for historical: compare to prior year
    for block in monthly_best_products:
        ym = block['period']
        if '-Q' in ym:
            y, q = ym.split('-Q')
            y = int(y); q = int(q)
            m = (q-1)*3 + 1
        else:
            y, m = int(ym.split('-')[0]), int(ym.split('-')[1])
        prior_key = (y-1, m)
        # find prior block products
        prior_block = None
        # Look up prior year in the full (unfiltered) monthly_groups
        if prior_key in monthly_groups:
            prior_products = sorted(monthly_groups[prior_key].values(), key=lambda p: (p['sales'], p['profit']), reverse=True)
            prior_block = {'products': prior_products}
        for p in block['products']:
            if prior_block:
                prior_p = next((pp for pp in prior_block['products'] if pp['product']==p['product']), None)
                if prior_p and prior_p['sales'] > 0:
                    p['growth'] = (p['sales'] - prior_p['sales']) / prior_p['sales'] * 100
                else:
                    p['growth'] = None
            else:
                p['growth'] = None

    # Display period filter (optional second filter section)
    _display_periods = request.GET.getlist('display_periods')
    if not _display_periods:
        # default: show only the last 2 available historical periods
        _default_periods = [b['period'] for b in monthly_best_products]
        if len(_default_periods) > 2:
            _display_periods = _default_periods[-2:]
        else:
            _display_periods = _default_periods
    # available display periods = historical periods in range + next 6 months (forecast)
    _avail_display_labels = [b['period'] for b in monthly_best_products]
    _today = date.today()
    for _i in range(1, 7):
        _m = _today.month + _i
        _y = _today.year
        while _m > 12:
            _m -= 12; _y += 1
        if _best_mode == 'quarterly':
            _q = (_m - 1) // 3 + 1
            _lbl = f"{_y}-Q{_q}"
        else:
            _lbl = f"{_y}-{_m:02d}"
        if _lbl not in _avail_display_labels:
            _avail_display_labels.append(_lbl)
    available_display_periods = _avail_display_labels
    if _display_periods:
        _disp_set = set(_display_periods)
        monthly_best_products = [b for b in monthly_best_products if b['period'] in _disp_set]
    selected_display_periods = _display_periods

# Calculate top 10 customers
    # Previous period sales/profit by customer
    _prev_cust_sales = {}
    _prev_cust_profit = {}
    for _s in (previous_normalized_sales or []):
        if _s.customer:
            _prev_cust_sales[_s.customer] = _prev_cust_sales.get(_s.customer, Decimal('0')) + (_s.total_amount or Decimal('0'))
            _prev_cust_profit[_s.customer] = _prev_cust_profit.get(_s.customer, Decimal('0')) + (prev_profit_map.get(_s.sales_key, Decimal('0')) or Decimal('0'))

    customer_data = {}
    for sale in normalized_sales:
        if sale.customer:
            if sale.customer not in customer_data:
                customer_data[sale.customer] = {
                    'customer': sale.customer,
                    'sales': Decimal('0'),
                    'quantity': Decimal('0'),
                    'profit': Decimal('0'),
                    'orders': 0,
                    'specifications': {}
                }
            customer_data[sale.customer]['sales'] += sale.total_amount or Decimal('0')
            _w = sale.processed_weight if sale.processed_weight and sale.processed_weight > 0 else sale.initial_weight or Decimal('0')
            customer_data[sale.customer]['quantity'] += _w
            customer_data[sale.customer]['profit'] += (_profit_map.get(sale.sales_key, Decimal('0')) or Decimal('0'))
            customer_data[sale.customer]['orders'] += 1
            full_spec = f"{sale.product_code}-{sale.normalized_specification}" if sale.product_code and sale.normalized_specification and sale.normalized_specification != "Unknown" else (sale.product_code or sale.normalized_specification or "Unknown")
            weight = sale.processed_weight if sale.processed_weight and sale.processed_weight > 0 else sale.initial_weight or Decimal('0')
            if full_spec not in customer_data[sale.customer]['specifications']:
                customer_data[sale.customer]['specifications'][full_spec] = Decimal('0')
            customer_data[sale.customer]['specifications'][full_spec] += weight

    for customer in customer_data.values():
        _cs = customer['sales']
        _ps = _prev_cust_sales.get(customer['customer'], Decimal('0'))
        if _ps and _ps > 0:
            customer['growth'] = (customer['sales'] - _ps) / _ps * 100
        else:
            customer['growth'] = None
        customer['margin'] = (customer['profit'] / customer['sales'] * 100) if customer['sales'] else None
        # trend
        if _ps == 0 and customer['sales'] > 0:
            customer['trend'] = 'New Demand'
        elif customer['growth'] is None:
            customer['trend'] = 'Stable'
        elif customer['growth'] > 5:
            customer['trend'] = 'Rising'
        elif customer['growth'] < -5:
            customer['trend'] = 'Declining'
        else:
            customer['trend'] = 'Stable'

    top_customers = sorted(
        customer_data.values(),
        key=lambda x: x['sales'],
        reverse=True
    )

    for customer in top_customers:
        spec_strings = [f"{spec}({weight:.2f} kg)" for spec, weight in sorted(customer['specifications'].items(), key=lambda x: x[1], reverse=True)]
        customer['specifications'] = ', '.join(spec_strings)

    # Enhanced dashboard metrics (decision-support)
    try:
        from marania_invoice_app.analytics.services.dashboard_metrics import compute_enhanced
        enhanced = compute_enhanced(
            normalized_sales=normalized_sales,
            previous_normalized_sales=previous_normalized_sales,
            profit_map=_profit_map,
            prev_profit_map=prev_profit_map,
            filters=filters,
            monthly_trend=monthly_trend,
            top_customers=top_customers,
            product_trends=product_trends,
            product_spec_matrix=product_spec_matrix,
            start_date=start_date,
            end_date=end_date,
        )
    except Exception as _e:
        enhanced = {}

# Generate recommendations (without season comparison for now)
    recommendations = []
    executive_summary = ""
    
    if product_spec_matrix:
        # Calculate YoY growth and seasonality for each product-spec combination
        product_spec_trends = []
        
        for item in product_spec_matrix[:20]:  # Top 20 for recommendations
            # Get season data for this combination
            combination_sales = [
                s for s in normalized_sales
                if s.product_code == item['product'] and s.normalized_specification == item['specification']
            ]
            
            if not combination_sales:
                continue
            
            # Calculate YoY growth by year
            yoy_growth = None
            years_in_data = sorted(set(s.sales_entry_date.year for s in combination_sales))
            
            if len(years_in_data) >= 2:
                latest_year = years_in_data[-1]
                prev_year = years_in_data[-2]
                
                latest_sales = sum(
                    s.total_amount for s in combination_sales
                    if s.sales_entry_date.year == latest_year
                )
                prev_sales = sum(
                    s.total_amount for s in combination_sales
                    if s.sales_entry_date.year == prev_year
                )
                
                yoy_growth = season_analyzer.calculate_yoy_growth(latest_sales, prev_sales)
            
            # Calculate seasonality
            seasonality = None
            if combination_sales:
                total_sales = sum(s.total_amount for s in combination_sales)
                
                if len(years_in_data) == 1:
                    # Only one year of data
                    seasonality = 100.0
                else:
                    # Calculate seasonality across years
                    annual_sales = {}
                    for year in years_in_data:
                        annual_sales[year] = sum(
                            s.total_amount for s in combination_sales
                            if s.sales_entry_date.year == year
                        )
                    
                    total_annual = sum(annual_sales.values())
                    if total_annual > 0:
                        seasonality = season_analyzer.calculate_seasonality_score(total_sales, total_annual)
            
            # Get peak month
            peak_month_data = season_analyzer.get_peak_month(combination_sales)
            peak_month = peak_month_data[0] if peak_month_data else None
            
            # Classify trend
            from marania_invoice_app.analytics.services.recommendation_engine import TrendClassification, TrendConfidence
            from marania_invoice_app.analytics.services.models import ProductSpecificationTrend
            trend_class = recommendation_engine.classify_trend(yoy_growth)
            confidence = recommendation_engine.calculate_confidence(len(years_in_data), item['orders'])
            
            product_spec_trends.append(ProductSpecificationTrend(
                product=item['product'],
                specification=item['specification'],
                mm=item['mm'],
                md=item['md'],
                total_sales=item['sales'],
                total_weight=item['weight'],
                total_pieces=item['pieces'],
                order_count=item['orders'],
                yoy_growth=yoy_growth,
                trend_classification=trend_class.value,
                trend_confidence=confidence.value,
                seasonality_score=seasonality,
                peak_month=peak_month
            ))
        
        # Generate recommendations
        if product_spec_trends:
            recommendations = recommendation_engine.rank_recommendations(product_spec_trends)
            executive_summary = recommendation_engine.generate_executive_summary(product_spec_trends)
    
    # Get available filter values
    all_sales = Sales.objects.all()
    all_products = sorted(set(
        product_parser.extract_product_code(s.twine)
        for s in all_sales
        if s.twine
    ))
    all_customers = sorted(set(s.customer for s in all_sales if s.customer))
    
    # Get unique MM and MD values
    all_mm = sorted(set(
        spec_parser.extract_mm(s.speification)
        for s in all_sales
        if spec_parser.extract_mm(s.speification) is not None
    ))
    all_md = sorted(set(
        spec_parser.extract_md(s.speification)
        for s in all_sales
        if spec_parser.extract_md(s.speification) is not None
    ))
    
    # Get date range
    date_range = all_sales.aggregate(
        min_date=models.Min('sales_entry_date'),
        max_date=models.Max('sales_entry_date')
    )
    
    # Pagination for detailed orders
    paginator = Paginator(normalized_sales, int(page_size))
    paginated_orders = paginator.get_page(page)
    
    # Export to CSV
    if export_format == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="trend_analytics.csv"'
        
        writer = csv.writer(response)
        writer.writerow([
            'Order No', 'Sales Date', 'Customer', 'Product', 'Raw Specification',
            'MM', 'MD', 'Normalized Specification', 'Colour', 'Weight', 'Pieces', 'Amount', 'Status'
        ])
        
        for sale in normalized_sales:
            writer.writerow([
                sale.order_no,
                sale.sales_entry_date,
                sale.customer,
                sale.product_code,
                sale.raw_specification,
                sale.mm,
                sale.md,
                sale.normalized_specification,
                sale.colour,
                sale.processed_weight,
                sale.piece_count,
                sale.total_amount,
                sale.status
            ])
        
        return response
    
    # Export to PDF
    if export_format == 'pdf':
        from django.template.loader import render_to_string
        from weasyprint import HTML
        
        html_string = render_to_string('marania_invoice_app/trend_analytics_pdf.html', {
            'summary': summary,
            'monthly_trend': monthly_trend,
            'product_trends': product_trends,
            'spec_trends': spec_trends,
            'product_spec_matrix': product_spec_matrix,
            'recommendations': recommendations,
            'executive_summary': executive_summary,
            'data_quality': data_quality,
            'top_customers': top_customers,
            'today': date.today(),
        })
        
        html = HTML(string=html_string)
        pdf_file = html.write_pdf()
        
        response = HttpResponse(pdf_file, content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="trend_analytics.pdf"'
        return response
    
    # Prepare chart data with top customer for each data point
    import json
    
    # Calculate top customer for each month
    monthly_chart_data = {
        'labels': [f"{m['year']}-{m['month']:02d}" for m in monthly_trend],
        'sales': [float(m['sales']) for m in monthly_trend],
        'weight': [float(m['weight']) for m in monthly_trend],
        'pieces': [m['pieces'] for m in monthly_trend],
        'orders': [m['orders'] for m in monthly_trend],
        'top_customers': []
    }
    
    for month_data in monthly_trend:
        month_sales = [
            s for s in normalized_sales
            if s.sales_entry_date.year == month_data['year'] and s.sales_entry_date.month == month_data['month']
        ]
        if month_sales:
            customer_totals = {}
            for sale in month_sales:
                if sale.customer:
                    customer_totals[sale.customer] = customer_totals.get(sale.customer, Decimal('0')) + sale.total_amount
            if customer_totals:
                top_customer = max(customer_totals.items(), key=lambda x: x[1])
                monthly_chart_data['top_customers'].append(top_customer[0])
            else:
                monthly_chart_data['top_customers'].append('')
        else:
            monthly_chart_data['top_customers'].append('')
    
    # Calculate top customer for each product
    product_chart_data = {
        'labels': [p['product'] for p in product_trends],
        'sales': [float(p['sales']) for p in product_trends],
        'weight': [float(p['weight']) for p in product_trends],
        'pieces': [p['pieces'] for p in product_trends],
        'orders': [p['orders'] for p in product_trends],
        'top_customers': []
    }
    
    for product_data in product_trends:
        product_sales = [
            s for s in normalized_sales
            if s.product_code == product_data['product']
        ]
        if product_sales:
            customer_totals = {}
            for sale in product_sales:
                if sale.customer:
                    customer_totals[sale.customer] = customer_totals.get(sale.customer, Decimal('0')) + sale.total_amount
            if customer_totals:
                top_customer = max(customer_totals.items(), key=lambda x: x[1])
                product_chart_data['top_customers'].append(top_customer[0])
            else:
                product_chart_data['top_customers'].append('')
        else:
            product_chart_data['top_customers'].append('')
    
    # Reorder product_spec_matrix by Product, orders, specification
    product_spec_matrix_sorted = sorted(product_spec_matrix, key=lambda x: (-x['orders'], x['product'], x['specification']))
    
    # Product Trends (Top 10) enhancement
    _rank_by = request.GET.get('rank_by', 'quantity')
    if _rank_by not in ('quantity', 'revenue', 'profit', 'margin', 'growth'):
        _rank_by = 'quantity'
    _graph_metric = request.GET.get('graph_metric', 'quantity')
    if _graph_metric not in ('quantity', 'revenue', 'profit', 'margin', 'growth'):
        _graph_metric = 'quantity'

    # Previous period for growth
    _prev_prod_sales = {}
    for _s in (previous_normalized_sales or []):
        _p = _s.product_code or 'Unknown'
        _w = _s.processed_weight if _s.processed_weight and _s.processed_weight > 0 else _s.initial_weight or Decimal('0')
        _prev_prod_sales[_p] = _prev_prod_sales.get(_p, Decimal('0')) + _w
    _prev_prod_rev = {}
    _prev_prod_profit = {}
    for _s in (previous_normalized_sales or []):
        _p = _s.product_code or 'Unknown'
        _prev_prod_rev[_p] = _prev_prod_rev.get(_p, Decimal('0')) + (_s.total_amount or Decimal('0'))
        _prev_prod_profit[_p] = _prev_prod_profit.get(_p, Decimal('0')) + (prev_profit_map.get(_s.sales_key, Decimal('0')) or Decimal('0'))

    # Aggregate current period by product
    _prod_agg = {}
    for _s in normalized_sales:
        _p = _s.product_code or 'Unknown'
        _w = _s.processed_weight if _s.processed_weight and _s.processed_weight > 0 else _s.initial_weight or Decimal('0')
        if _p not in _prod_agg:
            _prod_agg[_p] = {'product': _p, 'quantity': Decimal('0'), 'revenue': Decimal('0'), 'profit': Decimal('0'), 'orders': 0}
        _prod_agg[_p]['quantity'] += _w
        _prod_agg[_p]['revenue'] += _s.total_amount or Decimal('0')
        _prod_agg[_p]['profit'] += (_profit_map.get(_s.sales_key, Decimal('0')) or Decimal('0'))
        _prod_agg[_p]['orders'] += 1

    # Compute margin and growth
    _prod_list = []
    for _p, _d in _prod_agg.items():
        _rev = _d['revenue']
        _profit = _d['profit']
        _margin = (_profit / _rev * 100) if _rev else None
        _prev_q = _prev_prod_sales.get(_p, Decimal('0'))
        _growth = None
        if _prev_q and _prev_q > 0:
            _growth = (_d['quantity'] - _prev_q) / _prev_q * 100
        elif _d['quantity'] > 0:
            _growth = None  # New Demand
        # trend
        if _prev_q == 0 and _d['quantity'] > 0:
            _trend = 'New Demand'
        elif _growth is None:
            _trend = 'Stable'
        elif _growth > 5:
            _trend = 'Rising'
        elif _growth < -5:
            _trend = 'Declining'
        else:
            _trend = 'Stable'
        _new_demand = (_prev_q == 0 and _d['quantity'] > 0)
        _prod_list.append({
            'product': _p,
            'quantity': _d['quantity'],
            'revenue': _rev,
            'profit': _profit,
            'margin': _margin,
            'growth': _growth,
            'new_demand': _new_demand,
            'trend': _trend,
            'orders': _d['orders'],
        })

    # Ranking
    def _rank_key(x):
        if _rank_by == 'quantity':
            return x['quantity']
        if _rank_by == 'revenue':
            return x['revenue']
        if _rank_by == 'profit':
            return x['profit']
        if _rank_by == 'margin':
            return x['margin'] if x['margin'] is not None else Decimal('-999999')
        if _rank_by == 'growth':
            return x['growth'] if x['growth'] is not None else Decimal('-999999')
        return x['quantity']
    _prod_list_sorted = sorted(_prod_list, key=_rank_key, reverse=True)
    # minimum eligibility for margin/growth: exclude zero revenue
    if _rank_by in ('margin', 'growth'):
        _prod_list_sorted = [x for x in _prod_list_sorted if x['revenue'] and x['revenue'] > 0]
    _top10 = _prod_list_sorted

    # Summary cards (from top 10)
    _tot_q = sum((x['quantity'] for x in _top10), Decimal('0'))
    _tot_r = sum((x['revenue'] for x in _top10), Decimal('0'))
    _tot_p = sum((x['profit'] for x in _top10), Decimal('0'))
    _avg_margin = (_tot_p / _tot_r * 100) if _tot_r else None
    _growing = sum(1 for x in _top10 if x['trend'] == 'Rising' or x['new_demand'])
    _declining = sum(1 for x in _top10 if x['trend'] == 'Declining')

    # Selected product for monthly trend (default rank 1)
    _selected_prod = request.GET.get('selected_product', '')
    if not _selected_prod:
        _selected_prod = 'ALL' 

    # Monthly trend for selected product (ALL = aggregate across all products)
    _prod_monthly = {}
    for _s in normalized_sales:
        if _selected_prod != 'ALL' and (_s.product_code or 'Unknown') != _selected_prod:
            continue
        _key = (_s.sales_entry_date.year, _s.sales_entry_date.month)
        if _key not in _prod_monthly:
            _prod_monthly[_key] = {'year': _key[0], 'month': _key[1], 'quantity': Decimal('0'), 'revenue': Decimal('0'), 'profit': Decimal('0')}
        _w = _s.processed_weight if _s.processed_weight and _s.processed_weight > 0 else _s.initial_weight or Decimal('0')
        _prod_monthly[_key]['quantity'] += _w
        _prod_monthly[_key]['revenue'] += _s.total_amount or Decimal('0')
        _prod_monthly[_key]['profit'] += (_profit_map.get(_s.sales_key, Decimal('0')) or Decimal('0'))
    _prod_monthly_list = sorted(_prod_monthly.values(), key=lambda x: (x['year'], x['month']))

    # Business insights
    _insights = []
    for _x in _top10:
        if _x['quantity'] and _x['quantity'] > 0 and _x['profit'] and _x['profit'] > 0 and _x['margin'] and _x['margin'] >= 20:
            _insights.append(f"High Sales + High Profit: {_x['product']} - potential production priority.")
        if _x['quantity'] and _x['quantity'] > 0 and _x['margin'] is not None and _x['margin'] < 10:
            _insights.append(f"High Sales + Low Profit: {_x['product']} - review selling price, material cost, and production efficiency.")
        if _x['quantity'] and _x['quantity'] <= (_tot_q / 10 if _tot_q else Decimal('0')) and _x['margin'] and _x['margin'] >= 20:
            _insights.append(f"Low Sales + High Profit Margin: {_x['product']} - potential niche product.")
        if _x['new_demand']:
            _insights.append(f"New Demand: {_x['product']} - monitor whether demand is sustained.")
        if _x['trend'] == 'Declining':
            _insights.append(f"Declining Demand: {_x['product']} - review demand and avoid overproduction.")
        if _x['trend'] == 'Rising':
            _insights.append(f"Increasing Demand: {_x['product']} - monitor stock and production planning.")
    # Profit decline (sales stable/up but profit down) - approximate via previous profit
    _prev_prod_profit_map = _prev_prod_profit
    for _x in _top10:
        _pp = _prev_prod_profit_map.get(_x['product'], Decimal('0'))
        if _pp and _pp > 0 and _x['profit'] < _pp and (_x['trend'] in ('Rising', 'Stable')):
            _insights.append(f"Profit Decline: {_x['product']} - investigate material costs, selling prices, or margins.")

    # Graph data for horizontal bar chart
    _graph_labels = [x['product'] for x in _top10]
    def _graph_val(x):
        if _graph_metric == 'quantity':
            return float(x['quantity'])
        if _graph_metric == 'revenue':
            return float(x['revenue'])
        if _graph_metric == 'profit':
            return float(x['profit'])
        if _graph_metric == 'margin':
            return float(x['margin']) if x['margin'] is not None else 0.0
        if _graph_metric == 'growth':
            return float(x['growth']) if x['growth'] is not None else 0.0
        return float(x['quantity'])
    _graph_values = [_graph_val(x) for x in _top10]

    # Monthly trend chart data for selected product
    _monthly_trend_labels = [f"{d['year']}-{d['month']:02d}" for d in _prod_monthly_list]
    def _monthly_val(d):
        if _graph_metric == 'quantity':
            return float(d['quantity'])
        if _graph_metric == 'revenue':
            return float(d['revenue'])
        if _graph_metric == 'profit':
            return float(d['profit'])
        if _graph_metric == 'margin':
            return float(d['profit'] / d['revenue'] * 100) if d['revenue'] else 0.0
        return float(d['quantity'])
    _monthly_trend_values = [_monthly_val(d) for d in _prod_monthly_list]

    # Render HTML page
    return render(request, 'marania_invoice_app/trend_analytics.html', {
        'summary': summary,
        'monthly_trend': monthly_trend,
        'product_trends': product_trends,
        'spec_trends': spec_trends,
        'product_spec_matrix': product_spec_matrix_sorted,
        'recommendations': recommendations,
        'executive_summary': executive_summary,
        'data_quality': data_quality,
        'top_customers': top_customers,
        'monthly_best_products': monthly_best_products,
        'projected_best_products': projected_best_products,
        'best_mode': _best_mode,
        'available_display_periods': available_display_periods,
        'selected_display_periods': selected_display_periods,
        'best_start_year': _best_start_year,
        'best_end_year': _best_end_year,
        'available_years': _all_years,
        'all_products': all_products,
        'all_customers': all_customers,
        'all_mm': all_mm,
        'all_md': all_md,
        'date_range': date_range,
        'paginated_orders': paginated_orders,
        'filters': filters,
        'today': date.today(),
        'filters_applied': bool(request.GET),
        'prev_start': prev_start,
        'prev_end': prev_end,
        'proj_months': _proj_months,
        'product_rank_by': _rank_by,
        'product_graph_metric': _graph_metric,
        'product_top10': _top10,
        'product_summary_cards': {
            'total_quantity': _tot_q,
            'total_revenue': _tot_r,
            'total_profit': _tot_p,
            'avg_margin': _avg_margin,
            'growing': _growing,
            'declining': _declining,
        },
        'product_selected': _selected_prod,
        'product_monthly_trend_labels': _monthly_trend_labels,
        'product_monthly_trend_values': _monthly_trend_values,
        'product_insights': _insights,
        'product_graph_labels': _graph_labels,
        'product_graph_values': _graph_values,
        'monthly_chart_data_json': json.dumps(monthly_chart_data),
        'product_chart_data_json': json.dumps(product_chart_data),
        'enhanced': enhanced,
    })


def season_trends(request):
    from .models import Sales
    from datetime import date, datetime
    from decimal import Decimal
    import csv
    from django.http import HttpResponse
    from django.db.models import Sum, Count
    import re

    # Get filter parameters
    group_by = request.GET.get('group_by', 'product')  # product, specification, none
    product_filter = request.GET.get('product', '')
    mm_filter = request.GET.get('mm', '')
    md_filter = request.GET.get('md', '')
    selvage_filter = request.GET.get('selvage', '')
    export_format = request.GET.get('export', None)  # csv, pdf, or None
    year_filter = request.GET.get('year', '')

    # Parse specification to extract MM, MD, Selvage
    def parse_specification(spec):
        if not spec:
            return {'mm': '', 'md': '', 'selvage': ''}
        
        mm = ''
        md = ''
        selvage = ''
        
        # Extract MM (Mesh Size) - typically like "MM-50", "50MM", etc.
        mm_match = re.search(r'MM[-\s]*(\d+)', spec, re.IGNORECASE)
        if mm_match:
            mm = mm_match.group(1)
        
        # Extract MD (Mesh Depth) - typically like "MD-15", "15MD", etc.
        md_match = re.search(r'MD[-\s]*(\d+)', spec, re.IGNORECASE)
        if md_match:
            md = md_match.group(1)
        
        # Extract Selvage - typically like "SEL-2", "2SEL", "Selvage-2", etc.
        selvage_match = re.search(r'(SEL|SELVAGE)[-]*(\d+)', spec, re.IGNORECASE)
        if selvage_match:
            selvage = selvage_match.group(2)
        
        return {'mm': mm, 'md': md, 'selvage': selvage}

    # Fetch sales data
    sales = Sales.objects.all()

    # Apply filters
    if year_filter:
        sales = sales.filter(sales_entry_date__year=int(year_filter))
    
    if product_filter:
        sales = sales.filter(twine__icontains=product_filter)

    # Process sales data with parsed specifications
    trends_data = []
    for sale in sales:
        spec_data = parse_specification(sale.speification)
        
        # Apply specification filters
        if mm_filter and spec_data['mm'] != mm_filter:
            continue
        if md_filter and spec_data['md'] != md_filter:
            continue
        if selvage_filter and spec_data['selvage'] != selvage_filter:
            continue
        
        trends_data.append({
            'sales_key': sale.sales_key,
            'sales_entry_date': sale.sales_entry_date,
            'year': sale.sales_entry_date.year if sale.sales_entry_date else None,
            'month': sale.sales_entry_date.month if sale.sales_entry_date else None,
            'product_code': sale.twine or '',
            'specification': sale.speification or '',
            'mm': spec_data['mm'],
            'md': spec_data['md'],
            'selvage': spec_data['selvage'],
            'colour': sale.colour or '',
            'processed_weight': sale.processed_weight or Decimal('0'),
            'total_amount': sale.total_amount or Decimal('0'),
            'customer': sale.customer or '',
        })

    # Group data based on selection
    if group_by == 'product':
        grouped_data = {}
        for item in trends_data:
            product_key = item['product_code'] or 'Unknown'
            if product_key not in grouped_data:
                grouped_data[product_key] = []
            grouped_data[product_key].append(item)
    elif group_by == 'specification':
        grouped_data = {}
        for item in trends_data:
            spec_key = f"MM:{item['mm']}-MD:{item['md']}-SEL:{item['selvage']}"
            if spec_key not in grouped_data:
                grouped_data[spec_key] = []
            grouped_data[spec_key].append(item)
    else:
        grouped_data = None  # No grouping

    # Calculate summary statistics
    total_sales = sum(item['total_amount'] for item in trends_data)
    total_weight = sum(item['processed_weight'] for item in trends_data)
    total_records = len(trends_data)

    # Get available years for filter
    available_years = sorted(set(item['year'] for item in trends_data if item['year']))

    # Get unique MM, MD, Selvage values for filters
    unique_mm = sorted(set(item['mm'] for item in trends_data if item['mm']))
    unique_md = sorted(set(item['md'] for item in trends_data if item['md']))
    unique_selvage = sorted(set(item['selvage'] for item in trends_data if item['selvage']))

    # Export to CSV
    if export_format == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="season_trends.csv"'

        writer = csv.writer(response)
        writer.writerow([
            'Sales Date', 'Year', 'Month', 'Product Code', 'Specification',
            'MM', 'MD', 'Selvage', 'Colour', 'Processed Weight', 'Total Amount', 'Customer'
        ])

        for item in trends_data:
            writer.writerow([
                item['sales_entry_date'],
                item['year'],
                item['month'],
                item['product_code'],
                item['specification'],
                item['mm'],
                item['md'],
                item['selvage'],
                item['colour'],
                item['processed_weight'],
                item['total_amount'],
                item['customer'],
            ])

        return response

    # Export to PDF
    if export_format == 'pdf':
        from django.template.loader import render_to_string
        from weasyprint import HTML

        html_string = render_to_string('marania_invoice_app/season_trends_pdf.html', {
            'trends_data': trends_data,
            'grouped_data': grouped_data,
            'group_by': group_by,
            'today': date.today(),
            'total_sales': total_sales,
            'total_weight': total_weight,
            'total_records': total_records,
        })

        html = HTML(string=html_string)
        pdf_file = html.write_pdf()

        response = HttpResponse(pdf_file, content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="season_trends.pdf"'
        return response

    # Prepare chart data
    chart_data = {}
    if group_by == 'product':
        for product, items in grouped_data.items():
            # Group by month
            monthly_data = {}
            for item in items:
                month_key = f"{item['year']}-{item['month']:02d}"
                if month_key not in monthly_data:
                    monthly_data[month_key] = {'weight': 0, 'amount': 0}
                monthly_data[month_key]['weight'] += float(item['processed_weight'])
                monthly_data[month_key]['amount'] += float(item['total_amount'])
            chart_data[product] = monthly_data
    elif group_by == 'specification':
        for spec, items in grouped_data.items():
            monthly_data = {}
            for item in items:
                month_key = f"{item['year']}-{item['month']:02d}"
                if month_key not in monthly_data:
                    monthly_data[month_key] = {'weight': 0, 'amount': 0}
                monthly_data[month_key]['weight'] += float(item['processed_weight'])
                monthly_data[month_key]['amount'] += float(item['total_amount'])
            chart_data[spec] = monthly_data

    # Render HTML page
    import json
    return render(request, 'marania_invoice_app/season_trends.html', {
        'trends_data': trends_data,
        'grouped_data': grouped_data,
        'group_by': group_by,
        'today': date.today(),
        'total_sales': total_sales,
        'total_weight': total_weight,
        'total_records': total_records,
        'available_years': available_years,
        'unique_mm': unique_mm,
        'unique_md': unique_md,
        'unique_selvage': unique_selvage,
        'chart_data': json.dumps(chart_data),
        'product_filter': product_filter,
        'mm_filter': mm_filter,
        'md_filter': md_filter,
        'selvage_filter': selvage_filter,
        'year_filter': year_filter,
    })


# =======================
# Configuration Views
# =======================

@login_required
def material_conversion_ratio_view(request):
    # JSON API for fetching conversion factor by code
    if request.GET.get("code"):
        from django.http import JsonResponse
        code = request.GET.get("code")
        try:
            ratio = MaterialConversionRatio.objects.get(material_code=code)
            return JsonResponse({
                "conversion_ratio": str(ratio.conversion_ratio),
                "base_conversion_ratio": str(ratio.base_conversion_ratio),
                "multiplier": str(ratio.multiplier),
            })
        except MaterialConversionRatio.DoesNotExist:
            return JsonResponse({"conversion_ratio": None, "base_conversion_ratio": None, "multiplier": None})

    if request.method == 'POST':
        action = request.POST.get("action")
        
        # SAVE / UPDATE
        if action == "save":
            rows = zip(
                request.POST.getlist("material_code"),
                request.POST.getlist("base_conversion_ratio"),
                request.POST.getlist("multiplier"),
            )
            
            for material_code, base_conversion_ratio, multiplier in rows:
                if not material_code:
                    continue
                base_val = Decimal(base_conversion_ratio) if base_conversion_ratio else Decimal(0)
                mult_val = Decimal(multiplier) if multiplier else Decimal(1)
                conversion_ratio = base_val * mult_val
                MaterialConversionRatio.objects.update_or_create(
                    material_code=material_code,
                    defaults={
                        "base_conversion_ratio": base_val,
                        "multiplier": mult_val,
                        "conversion_ratio": conversion_ratio,
                    }
                )
            messages.success(request, "Material Conversion Ratio saved successfully.")
        
        # DELETE
        elif action == "delete":
            codes = request.POST.getlist("material_code")
            for code in codes:
                if code:
                    MaterialConversionRatio.objects.filter(material_code=code).delete()
            messages.success(request, "Material Conversion Ratio deleted successfully.")
    
    context = {
        "ratios": MaterialConversionRatio.objects.all(),
        "materials": Materials.objects.all(),
    }
    return render(request, "marania_invoice_app/material_conversion_ratio.html", context)


@login_required
def processing_cost_view(request):
    if request.method == 'POST':
        action = request.POST.get("action")
        
        # SAVE / UPDATE
        if action == "save":
            rows = zip(
                request.POST.getlist("material_code"),
                request.POST.getlist("processing_cost_per_kg"),
                request.POST.getlist("color_cost_per_kg"),
                request.POST.getlist("small_depth_size_cost_per_kg"),
                request.POST.getlist("small_depth_starting_depth"),
            )
            
            for material_code, processing_cost, color_cost, small_size_cost, small_mesh_depth in rows:
                if not material_code:
                    continue
                ProcessingCost.objects.update_or_create(
                    material_code=material_code,
                    defaults={
                        "processing_cost_per_kg": processing_cost or 0,
                        "color_cost_per_kg": color_cost or 0,
                        "small_depth_size_cost_per_kg": small_size_cost or 0,
                        "small_depth_starting_depth": small_mesh_depth or 0,
                    }
                )
            messages.success(request, "Processing Cost saved successfully.")
        
        # DELETE
        elif action == "delete":
            codes = request.POST.getlist("material_code")
            for code in codes:
                if code:
                    ProcessingCost.objects.filter(material_code=code).delete()
            messages.success(request, "Processing Cost deleted successfully.")
    
    context = {
        "costs": ProcessingCost.objects.all(),
        "materials": Materials.objects.all(),
    }
    return render(request, "marania_invoice_app/processing_cost.html", context)


@login_required
def machine_operational_cost_view(request):
    if request.method == 'POST':
        action = request.POST.get("action")
        
        # SAVE / UPDATE
        if action == "save":
            rows = zip(
                request.POST.getlist("machine_number"),
                request.POST.getlist("number_of_shuttles"),
                request.POST.getlist("running_product_code"),
                request.POST.getlist("operator_cost_per_day"),
                request.POST.getlist("bobbin_winder_cost_per_day"),
                request.POST.getlist("mending_cost_per_day"),
                request.POST.getlist("mechanic_cost_per_day"),
                request.POST.getlist("electricity_cost_per_day"),
                request.POST.getlist("maintenance_cost_per_day"),
                request.POST.getlist("miscellaneous_cost_per_day"),
                request.POST.getlist("knots_capacity_per_day"),
            )

            for (machine_number, num_shuttles, product_code,
                 operator_cost, bobbin_cost, mending_cost, mechanic_cost,
                 electricity_cost, maintenance_cost, misc_cost, knots_cap) in rows:
                if not machine_number:
                    continue
                MachineOperationalCost.objects.update_or_create(
                    machine_number=machine_number,
                    defaults={
                        "number_of_shuttles": num_shuttles or 0,
                        "running_product_code": product_code or None,
                        "operator_cost_per_day": operator_cost or 0,
                        "bobbin_winder_cost_per_day": bobbin_cost or 0,
                        "mending_cost_per_day": mending_cost or 0,
                        "mechanic_cost_per_day": mechanic_cost or 0,
                        "electricity_cost_per_day": electricity_cost or 0,
                        "maintenance_cost_per_day": maintenance_cost or 0,
                        "miscellaneous_cost_per_day": misc_cost or 0,
                        "knots_capacity_per_day": knots_cap or 0,
                    }
                )
            messages.success(request, "Machine Operational Cost saved successfully.")
        
        # DELETE
        elif action == "delete":
            numbers = request.POST.getlist("machine_number")
            for number in numbers:
                if number:
                    MachineOperationalCost.objects.filter(machine_number=number).delete()
            messages.success(request, "Machine Operational Cost deleted successfully.")
    
    context = {
        "costs": MachineOperationalCost.objects.all(),
        "product_codes": Product.objects.values_list("code", flat=True).order_by("code"),
    }
    return render(request, "marania_invoice_app/machine_operational_cost.html", context)


@login_required
def additional_cost_view(request):
    if request.method == 'POST':
        action = request.POST.get("action")
        
        # SAVE / UPDATE
        if action == "save":
            # Additional Cost is a single record model
            transportation_cost = request.POST.get("transportation_cost_per_kg", 0)
            packing_cost = request.POST.get("packing_cost_per_kg", 0)
            waste_percentage = request.POST.get("waste_percentage", 2)
            
            # Get or create the single record (id=1)
            obj, created = AdditionalCost.objects.get_or_create(
                id=1,
                defaults={
                    "transportation_cost_per_kg": transportation_cost,
                    "packing_cost_per_kg": packing_cost,
                    "waste_percentage": waste_percentage,
                }
            )
            
            if not created:
                obj.transportation_cost_per_kg = transportation_cost
                obj.packing_cost_per_kg = packing_cost
                obj.waste_percentage = waste_percentage
                obj.save()
            
            messages.success(request, "Additional Cost saved successfully.")
    
    # Get the single record or create default
    cost_obj, _ = AdditionalCost.objects.get_or_create(
        id=1,
        defaults={
            "transportation_cost_per_kg": 0,
            "packing_cost_per_kg": 0,
            "waste_percentage": 2,
        }
    )
    
    context = {
        "cost": cost_obj,
    }
    return render(request, "marania_invoice_app/additional_cost.html", context)


@login_required
def extra_mesh_config_view(request):
    if request.method == 'POST':
        action = request.POST.get("action")

        if action == "save":
            mm_max_list = request.POST.getlist("mm_max")
            extra_mesh_list = request.POST.getlist("extra_mesh")

            for mm_max_val, extra_mesh_val in zip(mm_max_list, extra_mesh_list):
                if not mm_max_val:
                    continue
                ExtraMeshConfig.objects.update_or_create(
                    mm_max=mm_max_val,
                    defaults={"extra_mesh": extra_mesh_val or 0}
                )
            messages.success(request, "Extra Mesh Configuration saved successfully.")

        elif action == "delete":
            mm_max_list = request.POST.getlist("mm_max")
            for mm_max_val in mm_max_list:
                if mm_max_val:
                    ExtraMeshConfig.objects.filter(mm_max=mm_max_val).delete()
            messages.success(request, "Extra Mesh Configuration deleted successfully.")

    context = {
        "configs": ExtraMeshConfig.objects.all(),
    }
    return render(request, "marania_invoice_app/extra_mesh_config.html", context)


@login_required
def get_extra_mesh(request):
    from django.http import JsonResponse
    mm_value = request.GET.get("mm")
    if not mm_value:
        return JsonResponse({"extra_mesh": ""})
    try:
        mm = float(mm_value)
    except (TypeError, ValueError):
        return JsonResponse({"extra_mesh": ""})

    config = ExtraMeshConfig.objects.filter(mm_max__gte=mm).order_by("mm_max").first()
    if config:
        return JsonResponse({"extra_mesh": str(config.extra_mesh)})
    return JsonResponse({"extra_mesh": ""})


@login_required
def price_list_colour_config_view(request):
    if request.method == 'POST':
        action = request.POST.get("action")

        if action == "save":
            product_codes = request.POST.getlist("product_code")
            base_colours = request.POST.getlist("base_colour")

            for product_code, base_colour in zip(product_codes, base_colours):
                if not product_code or not base_colour:
                    continue
                product_obj = Product.objects.filter(code=product_code).first()
                if not product_obj:
                    continue
                PriceListColourConfiguration.objects.update_or_create(
                    product=product_obj,
                    defaults={"base_colour": base_colour.strip()}
                )
            messages.success(request, "Price List Colour Configuration saved successfully.")

        elif action == "delete":
            product_codes = request.POST.getlist("product_code")
            for product_code in product_codes:
                if product_code:
                    PriceListColourConfiguration.objects.filter(
                        product__code=product_code
                    ).delete()
            messages.success(request, "Price List Colour Configuration deleted successfully.")

        elif action == "save_adhoc":
            base_colours = request.POST.getlist("adhoc_base_colour")
            labels = request.POST.getlist("adhoc_label")
            for base_colour, label in zip(base_colours, labels):
                if not base_colour:
                    continue
                AdHocColourConfiguration.objects.create(
                    base_colour=base_colour.strip(),
                    label=label.strip(),
                )
            messages.success(request, "Ad-hoc Colour Configuration saved successfully.")

        elif action == "delete_adhoc":
            keys = request.POST.getlist("adhoc_key")
            for k in keys:
                if k:
                    try:
                        AdHocColourConfiguration.objects.filter(adhoc_key=int(k)).delete()
                    except (ValueError, TypeError):
                        pass
            messages.success(request, "Ad-hoc Colour Configuration deleted successfully.")

        elif action == "update_adhoc":
            key = request.POST.get("adhoc_key")
            base_colour = request.POST.get("adhoc_base_colour")
            label = request.POST.get("adhoc_label")
            if key and base_colour:
                try:
                    obj = AdHocColourConfiguration.objects.get(adhoc_key=int(key))
                    obj.base_colour = base_colour.strip()
                    obj.label = (label or '').strip()
                    obj.save(update_fields=['base_colour', 'label', 'updated_at'])
                    messages.success(request, "Ad-hoc Colour Configuration updated successfully.")
                except (AdHocColourConfiguration.DoesNotExist, ValueError, TypeError):
                    messages.error(request, "Ad-hoc Colour Configuration not found.")

    context = {
        "configs": PriceListColourConfiguration.objects.select_related("product").all(),
        "adhoc_configs": AdHocColourConfiguration.objects.all(),
        "products": Product.objects.all().order_by("code"),
        "base_colours": [
            "Red", "Crimson", "Maroon", "Orange Red", "Orange", "Amber", "Yellow",
            "Lime", "Green", "Emerald", "Teal", "Cyan", "Sky Blue", "Blue",
            "Indigo", "Purple", "Deep Purple", "Pink", "Rose", "Brown",
            "Slate Grey", "Black",
        ],
    }
    return render(request, "marania_invoice_app/price_list_colour_config.html", context)


@login_required
def get_product_colour(request):
    product_code = request.GET.get("product_code", "").strip()
    if not product_code:
        return JsonResponse({"base_colour": ""})
    try:
        plc = PriceListColourConfiguration.objects.get(product__code=product_code)
        return JsonResponse({"base_colour": plc.base_colour})
    except PriceListColourConfiguration.DoesNotExist:
        return JsonResponse({"base_colour": ""})


@login_required
def target_profit_config_view(request):
    if request.method == 'POST':
        action = request.POST.get("action")

        if action == "save":
            # Existing row being edited (product + old label identify the record)
            edit_codes = request.POST.getlist("edit_product_code")
            edit_labels = request.POST.getlist("edit_profit_mapping_label")
            product_codes = request.POST.getlist("product_code")
            labels = request.POST.getlist("profit_mapping_label")
            profits = request.POST.getlist("profit_per_day")

            for idx, (product_code, label, profit_per_day) in enumerate(zip(product_codes, labels, profits)):
                product_code = (product_code or "").strip()
                label = (label or "").strip()
                if not product_code or not label:
                    continue
                product_obj = Product.objects.filter(code=product_code).first()
                if not product_obj:
                    continue

                # If this row was loaded for editing, drop the previous record so a
                # label change updates in place instead of creating a second entry.
                old_code = (edit_codes[idx] if idx < len(edit_codes) else "").strip()
                old_label = (edit_labels[idx] if idx < len(edit_labels) else "").strip()
                if old_code and old_label and (old_code != product_code or old_label != label):
                    TargetProfitConfiguration.objects.filter(
                        product__code=old_code, profit_mapping_label=old_label
                    ).delete()

                TargetProfitConfiguration.objects.update_or_create(
                    product=product_obj,
                    profit_mapping_label=label,
                    defaults={"profit_per_day": profit_per_day or 0}
                )
            messages.success(request, "Target Profit Configuration saved successfully.")

        elif action == "delete":
            product_codes = request.POST.getlist("product_code")
            labels = request.POST.getlist("profit_mapping_label")
            for product_code, label in zip(product_codes, labels):
                product_code = (product_code or "").strip()
                label = (label or "").strip()
                if product_code and label:
                    TargetProfitConfiguration.objects.filter(
                        product__code=product_code, profit_mapping_label=label
                    ).delete()
            messages.success(request, "Target Profit Configuration deleted successfully.")

        # POST/Redirect/GET so refreshing the list does not repeat the last action.
        return redirect("target_profit_config")

    context = {
        "configs": TargetProfitConfiguration.objects.select_related("product").all(),
        "products": Product.objects.all().order_by("code"),
        "profit_labels": TargetProfitConfiguration.objects.order_by("profit_mapping_label")
                            .values_list("profit_mapping_label", flat=True).distinct(),
    }
    return render(request, "marania_invoice_app/target_profit_config.html", context)


@login_required
@login_required
def production_tracker_entry(request):
    from .models import ProductionTracker, Product, MachineOperationalCost, MaterialConversionRatio
    import json
    from datetime import date as _date

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "save":
            entries_raw = request.POST.get("entries_data")
            if entries_raw:
                entries = json.loads(entries_raw) if isinstance(entries_raw, str) else entries_raw
                if any(not str(e.get("user_spec") or "").strip() for e in entries):
                    messages.error(request, "User Spec is required and cannot be empty.")
                    return redirect("production_tracker")
                saved = 0
                for e in entries:
                    ProductionTracker.objects.create(
                        entry_date=_date.today(),
                        product=e.get("product") or None,
                        system_spec=e.get("system_spec") or None,
                        mm=e.get("mm") or None,
                        machine=e.get("machine") or None,
                        knots_capacity_per_day=e.get("knots_capacity_per_day") or None,
                        total_meshes=int(e["total_meshes"]) if str(e.get("total_meshes") or "").strip() else None,
                        addl_net_twine=e.get("addl_net_twine") or None,
                        total_twine=e.get("total_twine") or None,
                        weight=e.get("weight") or None,
                        quantity_unit=e.get("quantity_unit") or "KG",
                        daily_output=e.get("daily_output") or None,
                        required_days=e.get("required_days") or None,
                        twine_detail=e.get("twine_detail") or None,
                        twine_weight=e.get("twine_weight") or None,
                        twine_rows=e.get("twine_rows") or None,
                        start_size=e.get("start_size") or None,
                        increment_by=e.get("increment_by") or None,
                        size_count=e.get("size_count") or None,
                        user_spec=e.get("user_spec") or None,
                        extra_mesh=e.get("extra_mesh") or None,
                    )
                    saved += 1
                messages.success(request, f"{saved} production tracker rows saved.")

        elif action == "delete":
            pk = request.POST.get("pt_key")
            if pk:
                ProductionTracker.objects.filter(pk=pk).delete()
                messages.success(request, "Production Tracker entry deleted.")

        elif action == "delete_bulk":
            keys_raw = request.POST.get("pt_keys")
            if keys_raw:
                keys = json.loads(keys_raw)
                ProductionTracker.objects.filter(pt_key__in=keys).delete()
                messages.success(request, "Selected entries deleted.")

        return redirect("production_tracker")

    products = Product.objects.all().order_by("code")
    machines = MachineOperationalCost.objects.all().order_by("machine_number")
    machines_json = [{"machine_number": m.machine_number, "number_of_shuttles": m.number_of_shuttles or 0, "knots_capacity_per_day": str(m.knots_capacity_per_day) if m.knots_capacity_per_day else "", "running_product_code": m.running_product_code or ""} for m in machines]
    conversion_ratios = MaterialConversionRatio.objects.all().order_by("material_code")
    twine_options = [{"code": r.material_code, "ratio": str(r.conversion_ratio), "label": f"{r.material_code}-{r.conversion_ratio}"} for r in conversion_ratios]

    trackers = ProductionTracker.objects.all().order_by("-entry_date", "-pt_key")
    trackers_data = []
    for t in trackers:
        def _jload(val):
            try:
                return json.loads(val) if val else {}
            except Exception:
                return {}
        trackers_data.append({
            "pt_key": t.pt_key,
            "entry_date": t.entry_date.strftime("%Y-%m-%d") if t.entry_date else "",
            "product": t.product or "",
            "system_spec": t.system_spec or "",
            "mm": t.mm or "",
            "machine": t.machine or "",
            "knots_capacity_per_day": str(t.knots_capacity_per_day) if t.knots_capacity_per_day else "",
            "total_meshes": t.total_meshes if t.total_meshes else "",
            "addl_net_twine": str(t.addl_net_twine) if t.addl_net_twine else "",
            "total_twine": str(t.total_twine) if t.total_twine else "",
            "weight": str(t.weight) if t.weight else "",
            "quantity_unit": t.quantity_unit or "KG",
            "daily_output": str(t.daily_output) if t.daily_output else "",
            "required_days": str(t.required_days) if t.required_days else "",
            "twine_detail": _jload(t.twine_detail),
            "twine_weight": _jload(t.twine_weight),
            "twine_rows": t.twine_rows or "[]",
            "start_size": str(t.start_size) if t.start_size else "",
            "increment_by": str(t.increment_by) if t.increment_by else "",
            "size_count": t.size_count if t.size_count else "",
            "user_spec": t.user_spec or "",
            "extra_mesh": str(t.extra_mesh) if t.extra_mesh else "",
        })

    context = {
        "products": products,
        "machines": machines,
        "machines_json": machines_json,
        "twine_options_json": twine_options,
        "trackers": trackers_data,
        "user_spec_options": sorted({t["user_spec"] for t in trackers_data if t["user_spec"]}),
        "mm_options": sorted({t["mm"] for t in trackers_data if t["mm"]}, key=lambda v: float(v) if str(v).replace(".", "", 1).isdigit() else str(v)),
    }
    return render(request, "marania_invoice_app/production_tracker_entry.html", context)


@login_required
def profit_analysis_view(request):
    """Profit Analysis - enhanced Profit Analytics.

    Section 1: twine material code + its latest (editable) price.
    Section 2: product tracker selection by product code / MM / user spec.
    Section 3: raw material (twine) details of the selected tracker entry.
    Then the Cost & Revenue Inputs / Revenue & Profit / Calculation Breakdown
    blocks and a saved-results table.
    """
    from .models import (
        ProfitAnalysis, ProductionTracker, MachineOperationalCost, ProcessingCost,
        AdditionalCost, Product, Materials, MaterialConversionRatio, Purchase,
        TargetProfitConfiguration,
    )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "save":
            entries_raw = request.POST.get("entries_data")
            if entries_raw:
                entries = json.loads(entries_raw) if isinstance(entries_raw, str) else entries_raw
                saved = 0
                for entry in entries:
                    tracker_key = entry.get("tracker_key") or None
                    tracker_obj = None
                    if tracker_key:
                        try:
                            tracker_obj = ProductionTracker.objects.get(pk=tracker_key)
                        except ProductionTracker.DoesNotExist:
                            tracker_obj = None
                    analysis_key = entry.get("analysis_key") or None
                    defaults = {
                        "tracker": tracker_obj,
                        "twine_prices": entry.get("twine_prices", "") or "",
                        "user_spec": (entry.get("user_spec") or "").strip(),
                        "product": (entry.get("product") or "").strip(),
                        "mm": (entry.get("mm") or "").strip(),
                        "system_spec": (entry.get("system_spec") or "").strip(),
                        "machine": (entry.get("machine") or "").strip(),
                        "est_weight": float(entry.get("est_weight") or 0) or None,
                        "total_daily_output": float(entry.get("total_daily_output") or 0) or None,
                        "required_days": float(entry.get("required_days") or 0) or None,
                        "raw_material_cost": float(entry.get("raw_material_cost") or 0) or None,
                        "raw_twine_data": entry.get("raw_twine_data", ""),
                        "target_profit_data": entry.get("target_profit_data", "") or "",
                        "machine_operational_cost_per_day": float(entry.get("machine_operational_cost_per_day") or 0) or None,
                        "machine_operational_total": float(entry.get("machine_operational_total") or 0) or None,
                        "processing_cost_per_kg": float(entry.get("processing_cost_per_kg") or 0) or None,
                        "processing_total": float(entry.get("processing_total") or 0) or None,
                        "color_cost_per_kg": float(entry.get("color_cost_per_kg") or 0) or None,
                        "color_total": float(entry.get("color_total") or 0) or None,
                        "small_depth_size_cost_per_kg": float(entry.get("small_size_cost_per_kg") or 0) or None,
                        "small_size_total": float(entry.get("small_size_total") or 0) or None,
                        "additional_cost_per_kg": float(entry.get("additional_cost_per_kg") or 0) or None,
                        "additional_total": float(entry.get("additional_total") or 0) or None,
                        "total_cost": float(entry.get("total_cost") or 0) or None,
                        "sale_price_per_kg": float(entry.get("sale_price_per_kg") or 0) or None,
                        "total_revenue": float(entry.get("total_revenue") or 0) or None,
                        "total_profit": float(entry.get("total_profit") or 0) or None,
                        "profit_per_kg": float(entry.get("profit_per_kg") or 0) or None,
                        "profit_per_day": float(entry.get("profit_per_day") or 0) or None,
                        "profit_margin_pct": float(entry.get("profit_margin_pct") or 0) or None,
                        "remarks": (entry.get("remarks") or "").strip(),
                    }
                    if analysis_key:
                        ProfitAnalysis.objects.filter(pk=analysis_key).update(**defaults)
                    else:
                        # Analysis date is no longer user supplied - stamp it on creation
                        defaults["analysis_date"] = datetime.now().date()
                        ProfitAnalysis.objects.create(**defaults)
                    saved += 1
                # Remember the amended twine prices for the next entries
                for entry in entries:
                    prices_raw = entry.get("twine_prices")
                    if not prices_raw:
                        continue
                    try:
                        prices = json.loads(prices_raw)
                        if isinstance(prices, dict):
                            request.session["profit_analysis_twine_prices"] = prices
                    except (json.JSONDecodeError, TypeError):
                        pass
                messages.success(request, f"{saved} profit analysis saved.")

        elif action == "delete":
            pk = request.POST.get("analysis_key")
            if pk:
                ProfitAnalysis.objects.filter(pk=pk).delete()
                messages.success(request, "Profit analysis deleted.")

        elif action == "delete_bulk":
            keys_raw = request.POST.get("analysis_keys")
            if keys_raw:
                keys = json.loads(keys_raw)
                ProfitAnalysis.objects.filter(analysis_key__in=keys).delete()
                messages.success(request, "Selected entries deleted.")

        elif action == "update_saved_twine_prices":
            price_map_raw = request.POST.get("twine_price_map")
            price_map = {}
            if price_map_raw:
                try:
                    price_map = json.loads(price_map_raw) if isinstance(price_map_raw, str) else price_map_raw
                except (json.JSONDecodeError, TypeError):
                    price_map = {}
            updated = 0
            for analysis in ProfitAnalysis.objects.all():
                changed = False
                twine_prices_raw = analysis.twine_prices or ""
                twine_prices = {}
                try:
                    twine_prices = json.loads(twine_prices_raw) if twine_prices_raw else {}
                except (json.JSONDecodeError, TypeError):
                    twine_prices = {}
                if not isinstance(twine_prices, dict):
                    twine_prices = {}
                # Merge current "Price to Use/KG" into the stored twine_prices map
                for code, price in price_map.items():
                    if price is None or str(price).strip() == "":
                        continue
                    twine_prices[str(code)] = str(price).strip()
                    changed = True
                if changed:
                    analysis.twine_prices = json.dumps(twine_prices)

                # Rebuild raw_twine_data with updated costKg/total
                raw_twine_raw = analysis.raw_twine_data or ""
                raw_twine = []
                try:
                    raw_twine = json.loads(raw_twine_raw) if raw_twine_raw else []
                except (json.JSONDecodeError, TypeError):
                    raw_twine = []
                if isinstance(raw_twine, list) and raw_twine:
                    new_raw = []
                    raw_cost_sum = Decimal("0")
                    for tw in raw_twine:
                        if not isinstance(tw, dict):
                            new_raw.append(tw)
                            continue
                        code = tw.get("code") or ""
                        cost_kg_str = twine_prices.get(code) or price_map.get(code) or tw.get("costKg") or "0"
                        try:
                            cost_kg = Decimal(str(cost_kg_str).strip() or "0")
                        except Exception:
                            cost_kg = Decimal("0")
                        try:
                            weight = Decimal(str(tw.get("weight") or "0").strip() or "0")
                        except Exception:
                            weight = Decimal("0")
                        try:
                            waste = Decimal(str(tw.get("waste") or "0").strip() or "0")
                        except Exception:
                            waste = Decimal("0")
                        total = (weight + waste) * cost_kg
                        tw2 = dict(tw)
                        tw2["costKg"] = str(cost_kg.quantize(Decimal("0.01")))
                        tw2["total"] = str(total.quantize(Decimal("0.01")))
                        new_raw.append(tw2)
                        raw_cost_sum += total
                    analysis.raw_twine_data = json.dumps(new_raw)
                    analysis.raw_material_cost = raw_cost_sum.quantize(Decimal("0.01")) if raw_cost_sum else None

                # Recalculate all dependent fields
                est_wt = analysis.est_weight or Decimal("0")
                req_days = analysis.required_days or Decimal("0")
                machine_cost_day = analysis.machine_operational_cost_per_day or Decimal("0")
                proc_cost = analysis.processing_cost_per_kg or Decimal("0")
                color_cost = analysis.color_cost_per_kg or Decimal("0")
                small_cost = analysis.small_depth_size_cost_per_kg or Decimal("0")
                addl_cost = analysis.additional_cost_per_kg or Decimal("0")
                sale_price = analysis.sale_price_per_kg or Decimal("0")
                raw_cost = analysis.raw_material_cost or Decimal("0")

                machine_total = machine_cost_day * req_days
                proc_total = proc_cost * est_wt
                color_total = color_cost * est_wt
                small_total = small_cost * est_wt
                addl_total = addl_cost * est_wt
                total_cost = machine_total + proc_total + color_total + small_total + addl_total + raw_cost
                revenue = sale_price * est_wt
                profit = revenue - total_cost
                profit_kg = (profit / est_wt) if est_wt > 0 else None
                profit_day = (profit / req_days) if req_days > 0 else None
                margin = ((profit / revenue) * Decimal("100")) if revenue > 0 else None

                analysis.machine_operational_total = machine_total.quantize(Decimal("0.01")) if machine_total else None
                analysis.processing_total = proc_total.quantize(Decimal("0.01")) if proc_total else None
                analysis.color_total = color_total.quantize(Decimal("0.01")) if color_total else None
                analysis.small_size_total = small_total.quantize(Decimal("0.01")) if small_total else None
                analysis.additional_total = addl_total.quantize(Decimal("0.01")) if addl_total else None
                analysis.total_cost = total_cost.quantize(Decimal("0.01")) if total_cost else None
                analysis.total_revenue = revenue.quantize(Decimal("0.01")) if revenue else None
                analysis.total_profit = profit.quantize(Decimal("0.01")) if profit else None
                analysis.profit_per_kg = profit_kg.quantize(Decimal("0.01")) if profit_kg is not None else None
                analysis.profit_per_day = profit_day.quantize(Decimal("0.01")) if profit_day is not None else None
                analysis.profit_margin_pct = margin.quantize(Decimal("0.01")) if margin is not None else None

                analysis.save()
                updated += 1

            messages.success(request, f"Updated twine prices and recalculated {updated} saved analysis record(s).")

        return redirect("profit_analysis")

    # ---- Section 1: twine material codes with their latest price ----
    def _latest_twine_price(code):
        latest = Purchase.objects.filter(
            material_code=code, is_twine=True
        ).order_by("-delivery_date", "-purchase_key").first()
        if latest and latest.unit_price is not None:
            gst_percent = latest.gst_percent or 0
            return (latest.unit_price * (Decimal("1") + gst_percent / Decimal("100"))).quantize(Decimal("0.01"))
        material = Materials.objects.filter(code=code).first()
        if material:
            price = material.price or Decimal("0")
            gst_percent = material.gst or 0
            return (price * (Decimal("1") + gst_percent / Decimal("100"))).quantize(Decimal("0.01"))
        return None

    twine_codes = set()
    for ratio_code in MaterialConversionRatio.objects.values_list("material_code", flat=True):
        if ratio_code:
            twine_codes.add(ratio_code)
    for purchase_code in Purchase.objects.filter(is_twine=True).exclude(material_code="").exclude(material_code=None).values_list("material_code", flat=True):
        twine_codes.add(purchase_code)
    material_names = {m.code: (m.name or "") for m in Materials.objects.all()}
    # Previously amended prices (kept in the session) win over the configured latest price
    amended_prices = request.session.get("profit_analysis_twine_prices") or {}
    for code in amended_prices:
        if code:
            twine_codes.add(code)
    twine_materials = []
    for code in sorted(twine_codes):
        latest = _latest_twine_price(code)
        latest_str = str(latest) if latest is not None else ""
        amended = str(amended_prices.get(code) or "").strip()
        twine_materials.append({
            "code": code,
            "name": material_names.get(code, ""),
            "latest_price": latest_str,
            "price": amended or latest_str,
            "amended": bool(amended),
        })

    # ---- Section 2: product tracker entries ----
    trackers = ProductionTracker.objects.all().order_by("-entry_date", "-pt_key")
    trackers_data = []
    for t in trackers:
        try:
            twine_rows = json.loads(t.twine_rows) if t.twine_rows else []
        except (json.JSONDecodeError, TypeError):
            twine_rows = []
        trackers_data.append({
            "pt_key": t.pt_key,
            "entry_date": t.entry_date.strftime("%Y-%m-%d") if t.entry_date else "",
            "product": t.product or "",
            "system_spec": t.system_spec or "",
            "mm": t.mm or "",
            "machine": t.machine or "",
            "knots_capacity_per_day": str(t.knots_capacity_per_day) if t.knots_capacity_per_day else "",
            "addl_net_twine": str(t.addl_net_twine) if t.addl_net_twine else "",
            "total_twine": str(t.total_twine) if t.total_twine else "",
            "weight": str(t.weight) if t.weight else "",
            "quantity_unit": t.quantity_unit or "KG",
            "daily_output": str(t.daily_output) if t.daily_output else "",
            "required_days": str(t.required_days) if t.required_days else "",
            "twine_rows": twine_rows,
            "user_spec": t.user_spec or "",
            "extra_mesh": str(t.extra_mesh) if t.extra_mesh else "",
        })

    # ---- Machine operational costs ----
    machines = MachineOperationalCost.objects.all().order_by("machine_number")
    machines_data = []
    for m in machines:
        total_cost_per_day = sum(filter(None, [
            m.operator_cost_per_day or 0,
            m.bobbin_winder_cost_per_day or 0,
            m.mending_cost_per_day or 0,
            m.mechanic_cost_per_day or 0,
            m.electricity_cost_per_day or 0,
            m.maintenance_cost_per_day or 0,
            m.miscellaneous_cost_per_day or 0,
        ]))
        machines_data.append({
            "machine_number": m.machine_number,
            "total_cost_per_day": str(total_cost_per_day),
        })

    # ---- Processing costs ----
    processing_costs = ProcessingCost.objects.all().order_by("material_code")
    processing_data = [{"code": pc.material_code, "cost_per_kg": str(pc.processing_cost_per_kg), "color_cost": str(pc.color_cost_per_kg), "small_size_cost": str(pc.small_depth_size_cost_per_kg), "small_depth_starting_depth": str(pc.small_depth_starting_depth)} for pc in processing_costs]

    # ---- Materials for twine name lookup ----
    materials_data = [{"code": m.code, "name": m.name or ""} for m in Materials.objects.all()]

    # ---- Additional costs ----
    additional = AdditionalCost.objects.first()
    additional_data = {
        "transportation": str(additional.transportation_cost_per_kg) if additional else "",
        "packing": str(additional.packing_cost_per_kg) if additional else "",
        "waste": str(additional.waste_percentage) if additional else "",
    }

    # ---- Company settings GST ----
    company_settings = CompanySettings.objects.first()
    gst_data = {
        "igst": str(company_settings.igst) if company_settings else "0",
        "cgst": str(company_settings.cgst) if company_settings else "0",
        "sgst": str(company_settings.sgst) if company_settings else "0",
    }

    # ---- Saved analyses ----
    def _applied_tier_label(tiers_raw, sale_price):
        """Which configured tier (if any) produced the saved sale price."""
        if not tiers_raw:
            return ""
        try:
            tiers = json.loads(tiers_raw)
        except (json.JSONDecodeError, TypeError):
            return ""
        if not isinstance(tiers, list):
            return ""
        try:
            price = float(sale_price) if sale_price is not None else None
        except (TypeError, ValueError):
            price = None
        if price is None:
            return ""
        for tier in tiers:
            try:
                if abs(float(tier.get("selling_price") or 0) - price) < 0.01:
                    return tier.get("label") or ""
            except (TypeError, ValueError):
                continue
        return ""

    analyses = ProfitAnalysis.objects.all()
    analyses_data = []
    for a in analyses:
        analyses_data.append({
            "analysis_key": a.analysis_key,
            "twine_prices": a.twine_prices or "",
            "tracker_key": a.tracker_id or "",
            "user_spec": a.user_spec or "",
            "product": a.product or "",
            "mm": a.mm or "",
            "system_spec": a.system_spec or "",
            "machine": a.machine or "",
            "est_weight": str(a.est_weight) if a.est_weight else "",
            "total_daily_output": str(a.total_daily_output) if a.total_daily_output else "",
            "required_days": str(a.required_days) if a.required_days else "",
            "machine_operational_cost_per_day": str(a.machine_operational_cost_per_day) if a.machine_operational_cost_per_day else "",
            "machine_operational_total": str(a.machine_operational_total) if a.machine_operational_total else "",
            "processing_cost_per_kg": str(a.processing_cost_per_kg) if a.processing_cost_per_kg else "",
            "processing_total": str(a.processing_total) if a.processing_total else "",
            "color_cost_per_kg": str(a.color_cost_per_kg) if a.color_cost_per_kg else "",
            "color_total": str(a.color_total) if a.color_total else "",
            "small_size_cost_per_kg": str(a.small_depth_size_cost_per_kg) if a.small_depth_size_cost_per_kg else "",
            "small_size_total": str(a.small_size_total) if a.small_size_total else "",
            "additional_cost_per_kg": str(a.additional_cost_per_kg) if a.additional_cost_per_kg else "",
            "additional_total": str(a.additional_total) if a.additional_total else "",
            "raw_material_cost": str(a.raw_material_cost) if a.raw_material_cost else "",
            "raw_twine_data": a.raw_twine_data or "",
            "target_profit_data": a.target_profit_data or "",
            "applied_tier": _applied_tier_label(a.target_profit_data, a.sale_price_per_kg),
            "total_cost": str(a.total_cost) if a.total_cost else "",
            "sale_price_per_kg": str(a.sale_price_per_kg) if a.sale_price_per_kg else "",
            "total_revenue": str(a.total_revenue) if a.total_revenue else "",
            "total_profit": str(a.total_profit) if a.total_profit else "",
            "profit_per_kg": str(a.profit_per_kg) if a.profit_per_kg else "",
            "profit_per_day": str(a.profit_per_day) if a.profit_per_day else "",
            "profit_margin_pct": str(a.profit_margin_pct) if a.profit_margin_pct else "",
            "remarks": a.remarks or "",
        })

    # ---- Target profit configurations per product ----
    target_profit_data = {}
    for cfg in TargetProfitConfiguration.objects.select_related("product").all():
        code = cfg.product.code if cfg.product else ""
        if not code:
            continue
        target_profit_data.setdefault(code, []).append({
            "label": cfg.profit_mapping_label or "",
            "profit_per_day": str(cfg.profit_per_day) if cfg.profit_per_day is not None else "",
        })
    for code in target_profit_data:
        target_profit_data[code].sort(key=lambda x: (str(x["profit_per_day"]), x["label"]))

    # Map product name -> code so the template can resolve a tracker that stores a name
    product_name_to_code = {
        (p.name or "").strip().lower(): p.code
        for p in Product.objects.all()
        if p.name and p.code
    }

    context = {
        "twine_materials_json": twine_materials,
        "trackers_json": trackers_data,
        "target_profit_json": target_profit_data,
        "product_name_to_code_json": product_name_to_code,
        "product_options": sorted({t["product"] for t in trackers_data if t["product"]}),
        "mm_options": sorted({t["mm"] for t in trackers_data if t["mm"]}, key=lambda v: float(v) if str(v).replace(".", "", 1).isdigit() else str(v)),
        "user_spec_options": sorted({t["user_spec"] for t in trackers_data if t["user_spec"]}),
        "machines_json": machines_data,
        "processing_json": processing_data,
        "additional_json": additional_data,
        "gst_json": gst_data,
        "materials_json": materials_data,
        "analyses": analyses_data,
        "products": Product.objects.all().order_by("code"),
        "machines": machines,
    }
    return render(request, "marania_invoice_app/profit_analysis.html", context)


@login_required
def piece_weight_analyser_view(request):
    from .models import Order, OrderSpecification, Product, MaterialConversionRatio, PieceWeightAnalyser
    import json

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "save":
            data_raw = request.POST.get("save_data")
            if data_raw:
                data = json.loads(data_raw) if isinstance(data_raw, str) else data_raw
                PieceWeightAnalyser.objects.create(
                    product=data.get("product", ""),
                    customer=data.get("customer", ""),
                    specification=data.get("specification", ""),
                    mm=data.get("mm", ""),
                    md=data.get("md", ""),
                    sel=data.get("sel", ""),
                    pw=data.get("pw", ""),
                    quantity=data.get("quantity", ""),
                    unit=data.get("unit", "KG"),
                    addl_mesh_size=float(data.get("addl_mesh_size") or 0) or None,
                    groups_data=json.dumps(data.get("groups", [])),
                    exp_piece_weight=float(data.get("exp_piece_weight") or 0) or None,
                    multiplier=float(data.get("multiplier") or 1),
                    knot_count=float(data.get("knot_count") or 0) or None,
                    total_pcs=int(data.get("total_pcs") or 0) or None,
                    all_pcs_weight=float(data.get("all_pcs_weight") or 0) or None,
                    all_specs=data.get("all_specs"),
                    order_date=data.get("order_date", ""),
                    order_number=data.get("order_number", ""),
                    order_key=int(data.get("order_key") or 0) or None,
                )
                messages.success(request, "Piece Weight Analyser entry saved.")

        elif action == "delete":
            pk = request.POST.get("pwa_key")
            if pk:
                PieceWeightAnalyser.objects.filter(pk=pk).delete()
                messages.success(request, "Piece Weight Analyser entry deleted.")

        return redirect("piece_weight_analyser")

    orders = Order.objects.exclude(status__in=["Completed", "Cancelled", "Rejected"]).select_related().prefetch_related("specifications")
    orders_data = []
    for o in orders:
        specs = o.specifications.all()
        specs_list = []
        for sp in specs:
            specs_list.append({
                "mesh_size": str(sp.mesh_size) if sp.mesh_size else "",
                "mesh_depth": sp.mesh_depth or "",
                "salvage": sp.salvage or "",
                "piece_weight": sp.piece_weight or "",
                "no_of_pcs": sp.no_of_pcs or "",
                "colour": sp.colour or "",
            })
        first_spec = specs.first()
        orders_data.append({
            "order_key": o.order_key,
            "order_number": o.order_number,
            "customer": o.customer,
            "twine": o.twine,
            "quantity": str(o.quantity),
            "quantity_unit": o.quantity_unit or "KG",
            "order_date": o.order_date.strftime("%Y-%m-%d") if o.order_date else "",
            "specification": f"{first_spec.mesh_size or ''}MM-{first_spec.mesh_depth or ''}MD-{first_spec.salvage or ''}SEL" if first_spec else "",
            "mm": str(first_spec.mesh_size) if first_spec and first_spec.mesh_size else "",
            "md": first_spec.mesh_depth if first_spec else "",
            "sel": first_spec.salvage if first_spec else "",
            "pw": first_spec.piece_weight if first_spec else "",
            "product_code": o.twine or "",
            "all_specs": specs_list,
        })

    products = Product.objects.all().order_by("code")

    conversion_ratios = MaterialConversionRatio.objects.all().order_by("material_code")
    twine_options = [{"code": r.material_code, "ratio": str(r.conversion_ratio), "base_ratio": str(r.base_conversion_ratio), "multiplier": str(r.multiplier), "label": f"{r.material_code}-{r.conversion_ratio}"} for r in conversion_ratios]

    saved_entries = PieceWeightAnalyser.objects.all()
    saved_data = []
    for s in saved_entries:
        saved_data.append({
            "pwa_key": s.pwa_key,
            "product": s.product or "",
            "customer": s.customer or "",
            "specification": s.specification or "",
            "mm": s.mm or "",
            "md": s.md or "",
            "sel": s.sel or "",
            "pw": s.pw or "",
            "quantity": s.quantity or "",
            "unit": s.unit or "KG",
            "addl_mesh_size": str(s.addl_mesh_size) if s.addl_mesh_size else "",
            "groups_data": s.groups_data or "[]",
            "exp_piece_weight": str(s.exp_piece_weight) if s.exp_piece_weight else "",
            "multiplier": str(s.multiplier) if s.multiplier else "1",
            "knot_count": str(s.knot_count) if s.knot_count else "",
            "total_pcs": s.total_pcs or 0,
            "all_pcs_weight": str(s.all_pcs_weight) if s.all_pcs_weight else "",
            "all_specs": s.all_specs or [],
            "order_date": s.order_date or "",
            "order_number": s.order_number or "",
            "order_key": s.order_key or "",
            "created_at": s.created_at.strftime("%Y-%m-%d %H:%M") if s.created_at else "",
        })

    context = {
        "orders_json": orders_data,
        "products": products,
        "twine_options_json": twine_options,
        "saved_entries": saved_data,
    }
    return render(request, "marania_invoice_app/piece_weight_analyser.html", context)


@login_required
def load_pwa_view(request, pk):
    from .models import PieceWeightAnalyser, Order, OrderSpecification
    import json

    try:
        entry = PieceWeightAnalyser.objects.get(pk=pk)
        groups = []
        if entry.groups_data:
            try:
                groups = json.loads(entry.groups_data)
            except:
                pass

        all_specs = entry.all_specs or []
        order_date = entry.order_date or ""
        order_number = entry.order_number or ""

        if not all_specs and entry.order_key:
            try:
                order = Order.objects.get(pk=entry.order_key)
                order_date = order.order_date.strftime("%Y-%m-%d") if order.order_date else ""
                order_number = order.order_number or ""
                for sp in order.specifications.all():
                    all_specs.append({
                        "mesh_size": str(sp.mesh_size) if sp.mesh_size else "",
                        "mesh_depth": sp.mesh_depth or "",
                        "salvage": sp.salvage or "",
                        "piece_weight": sp.piece_weight or "",
                        "no_of_pcs": sp.no_of_pcs or "",
                        "colour": sp.colour or "",
                    })
            except Order.DoesNotExist:
                pass

        data = {
            "pwa_key": entry.pwa_key,
            "product": entry.product or "",
            "customer": entry.customer or "",
            "specification": entry.specification or "",
            "mm": entry.mm or "",
            "md": entry.md or "",
            "sel": entry.sel or "",
            "pw": entry.pw or "",
            "quantity": entry.quantity or "",
            "unit": entry.unit or "KG",
            "addl_mesh_size": str(entry.addl_mesh_size) if entry.addl_mesh_size else "",
            "groups": groups,
            "exp_piece_weight": str(entry.exp_piece_weight) if entry.exp_piece_weight else "",
            "multiplier": str(entry.multiplier) if entry.multiplier else "1",
            "knot_count": str(entry.knot_count) if entry.knot_count else "",
            "total_pcs": entry.total_pcs or 0,
            "all_pcs_weight": str(entry.all_pcs_weight) if entry.all_pcs_weight else "",
            "all_specs": all_specs,
            "order_date": order_date,
            "order_number": order_number,
            "order_key": entry.order_key or "",
        }
        return JsonResponse(data)
    except PieceWeightAnalyser.DoesNotExist:
        return JsonResponse({"error": "Entry not found"}, status=404)


@login_required
def outstanding_payment_list_view(request):
    from .models import Parties, Invoice, PaymentReceipt, PaymentAllocation, OpeningBalance, Expense, SettlementInvoice
    from django.db.models import Sum
    from django.http import HttpResponse
    import csv
    import json

    parties = Parties.objects.all().order_by('name')
    from datetime import date
    today = date.today()
    today_str = today.strftime("%d %b %Y")
    export_format = request.GET.get('export', None)

    # Customer filter (applied after building summaries so the dropdown can show only customers with outstanding)
    customer_filter = request.GET.get('customer', '')

    customer_summaries = []

    for party in parties:
        code = party.code
        entries = []

        # Opening balances with outstanding balance > 0
        for ob in OpeningBalance.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                opening_balance=ob
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(ob.amount) - float(alloc_total)
            if balance > 0:
                dr_cr = 'Dr' if ob.balance_type == 'Debit' else 'Cr'
                ref_no = ob.ob_number or f'OBAL-{ob.opening_balance_id}'
                comment = ob.display_comment or ''
                desc = 'Opening Balance'
                if comment:
                    desc += f' ({comment})'
                entries.append({
                    'entry_date': str(ob.opening_date),
                    'ref_number': ref_no,
                    'description': desc,
                    'type': dr_cr,
                    'amount': round(balance, 2),
                })

        # Unpaid invoices (balance > 0)
        for inv in Invoice.objects.filter(customer_code=code):
            alloc_total = PaymentAllocation.objects.filter(
                invoice=inv
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(inv.gross_total) - float(alloc_total)
            if balance > 0:
                entries.append({
                    'entry_date': str(inv.invoice_date) if inv.invoice_date else '',
                    'ref_number': inv.invoice_number,
                    'description': 'Invoice issued',
                    'type': 'Dr',
                    'amount': round(balance, 2),
                })

        # Customer expenses with outstanding balance > 0
        for exp in Expense.objects.filter(bill_to='Customer'):
            vendor = exp.vendor or ''
            if vendor and vendor != 'Not Applicable':
                exp_code = vendor.split('-')[0].strip()
                if exp_code == code:
                    alloc_total = PaymentAllocation.objects.filter(
                        expense=exp
                    ).aggregate(total=Sum('allocated_amount'))['total'] or 0
                    balance = float(exp.expense_amount) - float(alloc_total)
                    if balance > 0:
                        comment = exp.display_comment or ''
                        desc = exp.expense_category or 'Expense'
                        if comment:
                            desc += f' ({comment})'
                        entries.append({
                            'entry_date': str(exp.expense_date) if exp.expense_date else '',
                            'ref_number': f'EXP-{exp.expense_id}',
                            'description': desc,
                            'type': 'Dr',
                            'amount': round(balance, 2),
                        })

        # Settlement invoices with outstanding balance > 0
        for si in SettlementInvoice.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                settlement_invoice=si
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            balance = float(si.amount) - float(alloc_total)
            if balance > 0:
                comment = si.display_comment or ''
                desc = 'Settlement Invoice Issued'
                if comment:
                    desc += f' ({comment})'
                entries.append({
                    'entry_date': str(si.settlement_date) if si.settlement_date else '',
                    'ref_number': si.settlement_invoice_number,
                    'description': desc,
                    'type': 'Dr',
                    'amount': round(balance, 2),
                })

        # Unallocated payment receipts (available balance > 0)
        for receipt in PaymentReceipt.objects.filter(customer__code=code):
            alloc_total = PaymentAllocation.objects.filter(
                payment=receipt
            ).aggregate(total=Sum('allocated_amount'))['total'] or 0
            available = float(receipt.total_received) - float(alloc_total)
            if available > 0 and receipt.allocation_status != 'Fully Allocated':
                ttype = receipt.transaction_type or 'Payment'
                comment = receipt.display_comment or ''
                if ttype == 'Payment':
                    desc = 'Payment Received'
                    entry_type = 'Cr'
                elif ttype == 'Adjustment(Cr)':
                    desc = 'Payment Adjustment(Cr)'
                    entry_type = 'Cr'
                elif ttype == 'Adjustment(Dr)':
                    desc = 'Payment Adjustment(Dr)'
                    entry_type = 'Dr'
                else:
                    desc = 'Received Payment'
                    entry_type = 'Cr'
                if comment:
                    desc += f' ({comment})'
                entries.append({
                    'entry_date': str(receipt.payment_date) if receipt.payment_date else '',
                    'ref_number': receipt.receipt_no,
                    'description': desc,
                    'type': entry_type,
                    'amount': round(available, 2),
                })

        if not entries:
            continue

        # Sort by date
        entries.sort(key=lambda e: e['entry_date'])

        # Compute running balance
        running = 0.0
        for e in entries:
            if e['type'] == 'Dr':
                running += e['amount']
            else:
                running -= e['amount']
            e['running_balance'] = round(running, 2)

        outstanding_balance = running

        customer_summaries.append({
            'customer_code': party.code,
            'customer_name': party.name,
            'entries': entries,
            'outstanding_balance': outstanding_balance,
        })

    # Dropdown should list only customers who have outstanding/credit entries
    outstanding_parties = [{'code': c['customer_code'], 'name': c['customer_name']} for c in customer_summaries]
    outstanding_parties.sort(key=lambda p: (p['name'] or '').lower())

    # Apply customer filter for display/export
    if customer_filter:
        customer_summaries = [c for c in customer_summaries if c['customer_code'] == customer_filter]

    # Sort: positive outstanding descending, then credit (negative) at bottom
    sort_order = request.GET.get('sort', 'desc')
    if sort_order == 'desc':
        # Descending: positive outstanding first (highest first), then credit (negative) at bottom
        customer_summaries.sort(key=lambda c: (0 if c['outstanding_balance'] > 0 else 1, -abs(c['outstanding_balance'])))
    else:
        # Ascending: credit (negative) first (most negative first), then positive outstanding
        customer_summaries.sort(key=lambda c: (1 if c['outstanding_balance'] > 0 else 0, abs(c['outstanding_balance'])))

    total_outstanding = sum(c['outstanding_balance'] for c in customer_summaries if c['outstanding_balance'] > 0)
    total_credit = sum(c['outstanding_balance'] for c in customer_summaries if c['outstanding_balance'] < 0)

    # Export to CSV
    if export_format == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="outstanding_payment_list.csv"'

        writer = csv.writer(response)
        writer.writerow(['Customer Name', 'Date', 'Invoice/Ref #', 'Description', 'Type', 'Amount', 'Running Balance', 'Outstanding Balance'])

        for cs in customer_summaries:
            for entry in cs['entries']:
                writer.writerow([
                    cs['customer_name'],
                    entry['entry_date'],
                    entry['ref_number'],
                    entry['description'],
                    entry['type'],
                    entry['amount'],
                    entry.get('running_balance', ''),
                    '',
                ])
            writer.writerow(['', '', '', '', '', '', 'Outstanding Balance:', cs['outstanding_balance']])
            writer.writerow([])

        writer.writerow([])
        writer.writerow(['', '', '', '', '', '', 'Total Outstanding:', total_outstanding])
        writer.writerow(['', '', '', '', '', '', 'Total Credit:', total_credit])

        return response

    # Export to PDF
    if export_format == 'pdf':
        from django.template.loader import render_to_string
        from weasyprint import HTML

        html_string = render_to_string('marania_invoice_app/outstanding_payment_list_pdf.html', {
            'customer_summaries': customer_summaries,
            'today': today,
            'total_outstanding': total_outstanding,
            'total_credit': total_credit,
        })

        html = HTML(string=html_string)
        pdf_file = html.write_pdf()

        response = HttpResponse(pdf_file, content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="outstanding_payment_list.pdf"'
        return response

    return render(request, 'marania_invoice_app/outstanding_payment_list.html', {
        'customer_summaries': customer_summaries,
        'all_parties': outstanding_parties,
        'selected_customer': customer_filter,
        'today': today_str,
        'sort_order': sort_order,
        'total_outstanding': total_outstanding,
        'total_credit': total_credit,
    })


# =======================
# Price List Generator
# =======================

@login_required
def price_list_generator(request):
    products = Product.objects.all().order_by("code")
    configs = PriceListConfiguration.objects.all().order_by("-created_at")
    machines = MachineOperationalCost.objects.all().order_by("machine_number")

    default_additional_cost = Decimal("0")
    addl = AdditionalCost.objects.first()
    if addl:
        default_additional_cost = addl.transportation_cost_per_kg + addl.packing_cost_per_kg

    configs_json = []
    for c in configs:
        configs_json.append({
            "price_list_key": c.price_list_key,
            "product_code": c.product_code or "",
            "twine_price": float(c.twine_price),
            "gst_included": c.gst_included,
            "colour_price_per_kg": float(c.colour_price_per_kg),
            "additional_cost_starting_depth_md": c.additional_cost_starting_depth_md,
            "small_mesh_depth_price_per_kg": float(c.small_mesh_depth_price_per_kg),
            "processing_cost_per_kg": float(c.processing_cost_per_kg),
            "additional_cost_per_kg": float(c.additional_cost_per_kg),
            "machine_number": c.machine_number or "",
            "mesh_depth": float(c.mesh_depth),
            "daily_profit_values": json.loads(c.daily_profit_values) if c.daily_profit_values else [],
            "mesh_size_ranges": json.loads(c.mesh_size_ranges) if c.mesh_size_ranges else [],
            "created_at": c.created_at.strftime("%d-%b-%Y %H:%M") if c.created_at else "",
        })

    # ---- Section 1: twine materials with latest price (same as Profit Analysis) ----
    def _plg_latest_twine_price(code):
        latest = Purchase.objects.filter(
            material_code=code, is_twine=True
        ).order_by("-delivery_date", "-purchase_key").first()
        if latest and latest.unit_price is not None:
            gst_percent = latest.gst_percent or Decimal("0")
            return (latest.unit_price * (Decimal("1") + gst_percent / Decimal("100"))).quantize(Decimal("0.01"))
        mat = Materials.objects.filter(code=code).first()
        if mat and mat.price:
            gst_percent = mat.gst or Decimal("0")
            return (mat.price * (Decimal("1") + gst_percent / Decimal("100"))).quantize(Decimal("0.01"))
        return None

    twine_codes = set()
    for ratio_code in MaterialConversionRatio.objects.values_list("material_code", flat=True):
        if ratio_code:
            twine_codes.add(ratio_code)
    for purchase_code in Purchase.objects.filter(is_twine=True).exclude(material_code="").exclude(material_code=None).values_list("material_code", flat=True):
        twine_codes.add(purchase_code)
    amended_prices = request.session.get("price_list_twine_prices") or {}
    for code in amended_prices:
        if code:
            twine_codes.add(code)
    material_names = {m.code: (m.name or "") for m in Materials.objects.all()}
    twine_materials = []
    for code in sorted(twine_codes):
        latest = _plg_latest_twine_price(code)
        latest_str = str(latest) if latest is not None else ""
        amended = str(amended_prices.get(code) or "").strip()
        twine_materials.append({
            "code": code,
            "name": material_names.get(code, ""),
            "latest_price": latest_str,
            "price": amended or latest_str,
            "amended": bool(amended),
        })
    product_materials = {}
    for p in products:
        if getattr(p, "material_id", None):
            product_materials[p.code] = p.material_id

    if request.method == "POST":
        action = request.POST.get("action", "save")

        if action == "delete":
            pk = request.POST.get("edit_price_list_key")
            if pk:
                PriceListConfiguration.objects.filter(price_list_key=pk).delete()
                messages.success(request, "Configuration deleted successfully.")
            return redirect("price_list_generator")

        if action == "update_twine_prices":
            raw_map = request.POST.get("twine_price_map") or ""
            price_map = {}
            if raw_map:
                try:
                    price_map = json.loads(raw_map) if isinstance(raw_map, str) else raw_map
                except (json.JSONDecodeError, TypeError):
                    price_map = {}
            if not isinstance(price_map, dict):
                price_map = {}
            clean_map = {str(k).strip(): str(v).strip() for k, v in price_map.items() if str(v).strip() != ""}
            request.session["price_list_twine_prices"] = clean_map
            updated = 0
            for cfg in PriceListConfiguration.objects.all():
                mat_code = getattr(cfg.product, "material_id", None) if getattr(cfg, "product", None) else None
                if not mat_code and cfg.product_code:
                    try:
                        prod = Product.objects.filter(code=cfg.product_code).first()
                        mat_code = getattr(prod, "material_id", None) if prod else None
                    except Exception:
                        mat_code = None
                if mat_code and mat_code in clean_map:
                    try:
                        cfg.twine_price = Decimal(str(clean_map[mat_code]))
                        cfg.save(update_fields=["twine_price"])
                        updated += 1
                    except Exception:
                        pass
            messages.success(request, f"Updated twine prices on {updated} saved configuration(s).")
            return redirect("price_list_generator")

        # Remember amended Section 1 prices for next entries
        _tp_raw = request.POST.get("twine_prices") or ""
        if _tp_raw:
            try:
                _tp = json.loads(_tp_raw)
                if isinstance(_tp, dict):
                    request.session["price_list_twine_prices"] = {str(k): str(v) for k, v in _tp.items() if str(v).strip() != ""}
            except (json.JSONDecodeError, TypeError):
                pass

        product_code = request.POST.get("product_code", "").strip()
        twine_price = request.POST.get("twine_price", "0")
        gst_included = request.POST.get("gst_included") == "on"
        colour_price = request.POST.get("colour_price_per_kg", "10")
        small_mesh_size_val = request.POST.get("additional_cost_starting_depth_md", "50")
        small_mesh_price = request.POST.get("small_mesh_depth_price_per_kg", "10")
        processing_cost = request.POST.get("processing_cost_per_kg", "0")
        additional_cost = request.POST.get("additional_cost_per_kg", "0")
        machine_number = request.POST.get("machine_number", "").strip()
        mesh_depth_val = request.POST.get("mesh_depth", "0")
        daily_profit_raw = request.POST.get("daily_profit_values", "[]")
        mesh_ranges_raw = request.POST.get("mesh_size_ranges", "[]")

        try:
            twine_price_dec = Decimal(twine_price)
        except Exception:
            twine_price_dec = Decimal("0")
        try:
            colour_price_dec = Decimal(colour_price)
        except Exception:
            colour_price_dec = Decimal("10")
        try:
            small_mesh_size_int = int(small_mesh_size_val)
        except Exception:
            small_mesh_size_int = 50
        try:
            small_mesh_price_dec = Decimal(small_mesh_price)
        except Exception:
            small_mesh_price_dec = Decimal("10")
        try:
            processing_cost_dec = Decimal(processing_cost)
        except Exception:
            processing_cost_dec = Decimal("0")
        try:
            additional_cost_dec = Decimal(additional_cost)
        except Exception:
            additional_cost_dec = Decimal("0")
        try:
            mesh_depth_dec = Decimal(mesh_depth_val)
        except Exception:
            mesh_depth_dec = Decimal("0")

        if not product_code:
            messages.error(request, "Product is required.")
            return redirect("price_list_generator")

        try:
            daily_profits = json.loads(daily_profit_raw)
        except Exception:
            daily_profits = []
        try:
            mesh_ranges = json.loads(mesh_ranges_raw)
        except Exception:
            mesh_ranges = []

        if not daily_profits:
            messages.error(request, "At least one daily profit value is required.")
            return redirect("price_list_generator")
        if not mesh_ranges:
            messages.error(request, "At least one mesh size range is required.")
            return redirect("price_list_generator")

        product_obj = Product.objects.filter(code=product_code).first()

        pk_edit = request.POST.get("edit_price_list_key")
        if pk_edit:
            try:
                config = PriceListConfiguration.objects.get(price_list_key=pk_edit)
                config.product = product_obj
                config.product_code = product_code
                config.twine_price = twine_price_dec
                config.gst_included = gst_included
                config.colour_price_per_kg = colour_price_dec
                config.additional_cost_starting_depth_md = small_mesh_size_int
                config.small_mesh_depth_price_per_kg = small_mesh_price_dec
                config.processing_cost_per_kg = processing_cost_dec
                config.additional_cost_per_kg = additional_cost_dec
                config.machine_number = machine_number
                config.mesh_depth = mesh_depth_dec
                config.daily_profit_values = json.dumps(daily_profits)
                config.mesh_size_ranges = json.dumps(mesh_ranges)
                config.save()
                messages.success(request, "Configuration updated successfully.")
            except PriceListConfiguration.DoesNotExist:
                messages.error(request, "Configuration not found.")
        else:
            PriceListConfiguration.objects.create(
                product=product_obj,
                product_code=product_code,
                twine_price=twine_price_dec,
                gst_included=gst_included,
                colour_price_per_kg=colour_price_dec,
                additional_cost_starting_depth_md=small_mesh_size_int,
                small_mesh_depth_price_per_kg=small_mesh_price_dec,
                processing_cost_per_kg=processing_cost_dec,
                additional_cost_per_kg=additional_cost_dec,
                machine_number=machine_number,
                mesh_depth=mesh_depth_dec,
                daily_profit_values=json.dumps(daily_profits),
                mesh_size_ranges=json.dumps(mesh_ranges),
            )
            messages.success(request, "Configuration saved successfully.")

        return redirect("price_list_generator")

    return render(request, "marania_invoice_app/price_list_generator.html", {
        "products": products,
        "configs": configs,
        "configs_json": json.dumps(configs_json),
        "machines": machines,
        "default_additional_cost": float(default_additional_cost),
        "twine_materials_json": json.dumps(twine_materials, default=str),
        "product_materials_json": json.dumps(product_materials, default=str),
    })


@login_required
def load_price_list_config(request, pk):
    try:
        config = PriceListConfiguration.objects.get(price_list_key=pk)
        return JsonResponse({
            "price_list_key": config.price_list_key,
            "product_code": config.product_code or "",
            "twine_price": float(config.twine_price),
            "gst_included": config.gst_included,
            "colour_price_per_kg": float(config.colour_price_per_kg),
            "additional_cost_starting_depth_md": config.additional_cost_starting_depth_md,
            "small_mesh_depth_price_per_kg": float(config.small_mesh_depth_price_per_kg),
            "processing_cost_per_kg": float(config.processing_cost_per_kg),
            "additional_cost_per_kg": float(config.additional_cost_per_kg),
            "machine_number": config.machine_number or "",
            "mesh_depth": float(config.mesh_depth),
            "daily_profit_values": json.loads(config.daily_profit_values) if config.daily_profit_values else [],
            "mesh_size_ranges": json.loads(config.mesh_size_ranges) if config.mesh_size_ranges else [],
        })
    except PriceListConfiguration.DoesNotExist:
        return JsonResponse({"error": "Not found"}, status=404)


@login_required
def view_price_list(request, pk):
    try:
        config = PriceListConfiguration.objects.get(price_list_key=pk)
    except PriceListConfiguration.DoesNotExist:
        messages.error(request, "Configuration not found.")
        return redirect("price_list_generator")

    daily_profits = json.loads(config.daily_profit_values) if config.daily_profit_values else []
    mesh_ranges = json.loads(config.mesh_size_ranges) if config.mesh_size_ranges else []

    machine_cost_per_day = Decimal("0")
    knot_capacity_per_day = Decimal("0")
    if config.machine_number:
        try:
            moc = MachineOperationalCost.objects.get(machine_number=config.machine_number)
            machine_cost_per_day = (moc.operator_cost_per_day + moc.bobbin_winder_cost_per_day +
                                    moc.mending_cost_per_day + moc.mechanic_cost_per_day +
                                    moc.electricity_cost_per_day + moc.maintenance_cost_per_day +
                                    moc.miscellaneous_cost_per_day)
            knot_capacity_per_day = moc.knots_capacity_per_day or Decimal("0")
        except MachineOperationalCost.DoesNotExist:
            pass

    processing_cost_per_kg = config.processing_cost_per_kg or Decimal("0")
    additional_cost_per_kg = config.additional_cost_per_kg or Decimal("0")

    waste_percentage = Decimal("0")
    addl = AdditionalCost.objects.first()
    if addl:
        waste_percentage = addl.waste_percentage or Decimal("0")

    twine_price_with_waste = config.twine_price * (Decimal("1") + waste_percentage / Decimal("100"))

    conversion_factor = Decimal("0")
    if config.product and config.product.material:
        try:
            mcr = MaterialConversionRatio.objects.get(material_code=config.product.material.code)
            conversion_factor = mcr.conversion_ratio
        except MaterialConversionRatio.DoesNotExist:
            pass

    price_list_rows = []
    for mesh_range in mesh_ranges:
        mesh_start = int(mesh_range.get("start", 0))
        mesh_end = int(mesh_range.get("end", 0))
        range_label = f"{mesh_start}\u2013{mesh_end}"
        mesh_size_mid = Decimal(str((mesh_start + mesh_end) / 2))

        daily_production = Decimal("0")
        if conversion_factor > 0 and mesh_size_mid > 0 and config.mesh_depth > 0 and knot_capacity_per_day > 0:
            daily_production = conversion_factor * mesh_size_mid * config.mesh_depth * knot_capacity_per_day / Decimal("1000")

        # Dynamic mode: range carries its own profit value
        if isinstance(mesh_range, dict) and mesh_range.get("profit_value") is not None:
            dp_list = [{"label": mesh_range.get("profit_label", ""), "value": mesh_range.get("profit_value", 0)}]
            # use smaller mesh size for calculation
            mesh_size_calc = Decimal(str(mesh_start))
        else:
            dp_list = daily_profits
            mesh_size_calc = mesh_size_mid

        # recompute daily_production with chosen mesh size
        daily_production = Decimal("0")
        if conversion_factor > 0 and mesh_size_calc > 0 and config.mesh_depth > 0 and knot_capacity_per_day > 0:
            daily_production = conversion_factor * mesh_size_calc * config.mesh_depth * knot_capacity_per_day / Decimal("1000")

        # Load mesh label overrides once
        try:
            _ml_overrides = json.loads(config.mesh_label_overrides) if getattr(config, 'mesh_label_overrides', None) else {}
        except Exception:
            _ml_overrides = {}
        if not isinstance(_ml_overrides, dict):
            _ml_overrides = {}

        for dp in dp_list:
            profit_label = dp.get("label", "")
            profit_value = Decimal(str(dp.get("value", 0)))

            _row_key = f"{mesh_start}\u2013{mesh_end}||{profit_label}"
            display_range = _ml_overrides.get(_row_key, range_label)

            if daily_production > 0:
                machine_cost_per_kg = machine_cost_per_day / daily_production
            else:
                machine_cost_per_kg = Decimal("0")

            per_kg_cost = (machine_cost_per_kg + processing_cost_per_kg +
                           additional_cost_per_kg + twine_price_with_waste)

            if daily_production > 0:
                profit_per_kg = profit_value / daily_production
            else:
                profit_per_kg = Decimal("0")

            calculated_price = per_kg_cost + profit_per_kg

            small_mesh_surcharge = Decimal("0")
            if config.additional_cost_starting_depth_md and mesh_end <= config.additional_cost_starting_depth_md:
                small_mesh_surcharge = config.small_mesh_depth_price_per_kg
                calculated_price += small_mesh_surcharge

            gst_rate = Decimal("0")
            gst_amount = Decimal("0")
            if config.gst_included:
                gst_rate = company_settings.igst if company_settings.igst else Decimal("0")
                if gst_rate == 0:
                    gst_rate = (company_settings.cgst or Decimal("0")) + (company_settings.sgst or Decimal("0"))
                if gst_rate > 0:
                    gst_amount = calculated_price * gst_rate / (Decimal("100") + gst_rate)
                    calculated_price = calculated_price / (Decimal("1") + gst_rate / Decimal("100"))

            # Apply saved price overrides (if any)
            try:
                _overrides = json.loads(config.price_overrides) if getattr(config, 'price_overrides', None) else {}
            except Exception:
                _overrides = {}
            if not isinstance(_overrides, dict):
                _overrides = {}
            _row_key = f"{mesh_start}\u2013{mesh_end}||{profit_label}"
            _daily_profit_out = profit_value
            if _row_key in _overrides:
                try:
                    _new_price = Decimal(str(_overrides[_row_key]))
                    if _new_price >= 0:
                        calculated_price = _new_price
                        profit_per_kg = calculated_price - (per_kg_cost + small_mesh_surcharge)
                        _daily_profit_out = profit_per_kg * daily_production
                except Exception:
                    pass

            price_list_rows.append({
                "mesh_range": display_range,
                "mesh_start": mesh_start,
                "mesh_end": mesh_end,
                "profit_label": profit_label,
                "profit_value": round(float(profit_per_kg), 2),
                "daily_profit": round(float(_daily_profit_out), 2),
                "calculated_price": round(float(calculated_price), 2),
                "daily_production": round(float(daily_production), 2),
                "twine_price_per_kg": round(float(twine_price_with_waste), 2),
                "machine_cost_per_kg": round(float(machine_cost_per_kg), 2),
                "processing_cost_per_kg": round(float(processing_cost_per_kg), 2),
                "colour_cost_per_kg": round(float(config.colour_price_per_kg or 0), 2),
                "additional_cost_per_kg": round(float(additional_cost_per_kg), 2),
                "small_mesh_surcharge": round(float(small_mesh_surcharge), 2),
                "total_expense": round(float(per_kg_cost + small_mesh_surcharge), 2),
                "waste_percentage": round(float(waste_percentage), 2),
            })

    price_list_rows.sort(key=lambda r: (r["mesh_start"], r["profit_value"]))

    base_colour = ""
    if config.product_code:
        try:
            plc = PriceListColourConfiguration.objects.get(product__code=config.product_code)
            base_colour = plc.base_colour
        except PriceListColourConfiguration.DoesNotExist:
            pass

    from .models import AdHocColourConfiguration
    adhoc_colours = AdHocColourConfiguration.objects.all()

    return render(request, "marania_invoice_app/price_list_view.html", {
        "config": config,
        "price_list_rows": price_list_rows,
        "base_colour": base_colour,
        "adhoc_colours": adhoc_colours,
    })


@login_required
def get_twine_price_for_product(request):
    product_code = request.GET.get("product_code", "").strip()
    if not product_code:
        return JsonResponse({"twine_price": ""})

    product = Product.objects.filter(code=product_code).first()
    if not product or not product.material:
        return JsonResponse({"twine_price": ""})

    material_code = product.material.code
    latest_purchase = Purchase.objects.filter(
        material_code=material_code,
        is_twine=True
    ).order_by("-delivery_date", "-purchase_key").first()

    if latest_purchase and latest_purchase.unit_price is not None:
        unit_price = latest_purchase.unit_price
        gst_percent = latest_purchase.gst_percent or 0
        twine_price_incl_gst = unit_price * (Decimal("1") + gst_percent / Decimal("100"))
        return JsonResponse({"twine_price": float(twine_price_incl_gst.quantize(Decimal("0.01")))})

    return JsonResponse({"twine_price": ""})


@login_required
def get_machine_for_product(request):
    product_code = request.GET.get("product_code", "").strip()
    if not product_code:
        return JsonResponse({"machine_number": "", "mesh_depth": ""})

    moc = MachineOperationalCost.objects.filter(running_product_code=product_code).first()
    if moc:
        return JsonResponse({
            "machine_number": moc.machine_number,
            "mesh_depth": moc.number_of_shuttles,
        })

    return JsonResponse({"machine_number": "", "mesh_depth": ""})


@login_required
def get_twine_cost_per_kg(request):
    material_code = request.GET.get("material_code", "").strip()
    if not material_code:
        return JsonResponse({"cost_per_kg": ""})

    latest_purchase = Purchase.objects.filter(
        material_code=material_code,
        is_twine=True
    ).order_by("-delivery_date", "-purchase_key").first()

    if latest_purchase and latest_purchase.unit_price is not None:
        unit_price = latest_purchase.unit_price
        gst_percent = latest_purchase.gst_percent or 0
        cost_incl_gst = unit_price * (Decimal("1") + gst_percent / Decimal("100"))
        return JsonResponse({"cost_per_kg": float(cost_incl_gst.quantize(Decimal("0.01")))})

    return JsonResponse({"cost_per_kg": ""})


@login_required
def get_processing_cost_for_product(request):
    product_code = request.GET.get("product_code", "").strip()
    if not product_code:
        return JsonResponse({"processing_cost_per_kg": ""})

    product = Product.objects.filter(code=product_code).first()
    if not product or not product.material:
        return JsonResponse({"processing_cost_per_kg": ""})

    try:
        pc = ProcessingCost.objects.get(material_code=product.material.code)
        return JsonResponse({
            "processing_cost_per_kg": float(pc.processing_cost_per_kg),
            "colour_price_per_kg": float(pc.color_cost_per_kg),
            "additional_cost_starting_depth_md": int(pc.small_depth_starting_depth),
            "small_mesh_depth_price_per_kg": float(pc.small_depth_size_cost_per_kg),
        })
    except ProcessingCost.DoesNotExist:
        return JsonResponse({"processing_cost_per_kg": ""})

    moc = MachineOperationalCost.objects.filter(running_product_code=product_code).first()
    if moc:
        return JsonResponse({
            "machine_number": moc.machine_number,
            "mesh_depth": moc.number_of_shuttles,
        })

    return JsonResponse({"machine_number": "", "mesh_depth": ""})

@login_required
def price_list_calculate_range(request):
    from decimal import Decimal
    import json as _json
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    try:
        data = _json.loads(request.body) if request.body else {}
    except Exception:
        data = request.POST

    def _g(key, default=''):
        if isinstance(data, dict):
            return data.get(key, default)
        return request.POST.get(key, default)

    product_code = _g('product_code', '')
    twine_price = _g('twine_price', '0')
    gst_included = _g('gst_included', False)
    if isinstance(gst_included, str):
        gst_included = gst_included.lower() in ('true', '1', 'on', 'yes')
    colour_price_per_kg = _g('colour_price_per_kg', '0')
    additional_cost_starting_depth_md = _g('additional_cost_starting_depth_md', '0')
    small_mesh_depth_price_per_kg = _g('small_mesh_depth_price_per_kg', '0')
    processing_cost_per_kg = _g('processing_cost_per_kg', '0')
    additional_cost_per_kg = _g('additional_cost_per_kg', '0')
    machine_number = _g('machine_number', '')
    mesh_depth = _g('mesh_depth', '0')

    try:
        mesh_start = int(_g('mesh_start', 0))
        mesh_end = int(_g('mesh_end', 0))
    except (ValueError, TypeError):
        return JsonResponse({'success': False, 'error': 'invalid range'}, status=400)

    try:
        daily_profits = _g('daily_profits', [])
        if isinstance(daily_profits, str):
            daily_profits = _json.loads(daily_profits)
        if not isinstance(daily_profits, list):
            daily_profits = []
    except Exception:
        daily_profits = []

    machine_cost_per_day = Decimal('0')
    knot_capacity_per_day = Decimal('0')
    if machine_number:
        try:
            moc = MachineOperationalCost.objects.get(machine_number=machine_number)
            machine_cost_per_day = (moc.operator_cost_per_day + moc.bobbin_winder_cost_per_day +
                                    moc.mending_cost_per_day + moc.mechanic_cost_per_day +
                                    moc.electricity_cost_per_day + moc.maintenance_cost_per_day +
                                    moc.miscellaneous_cost_per_day)
            knot_capacity_per_day = moc.knots_capacity_per_day or Decimal('0')
        except MachineOperationalCost.DoesNotExist:
            pass

    conversion_factor = Decimal('0')
    if product_code:
        try:
            prod = Product.objects.filter(code=product_code).first()
            if prod and prod.material:
                mcr = MaterialConversionRatio.objects.get(material_code=prod.material.code)
                conversion_factor = mcr.conversion_ratio
        except Exception:
            pass

    waste_percentage = Decimal('0')
    addl = AdditionalCost.objects.first()
    if addl:
        waste_percentage = addl.waste_percentage or Decimal('0')

    twine_price = Decimal(str(twine_price or 0))
    twine_price_with_waste = twine_price * (Decimal('1') + waste_percentage / Decimal('100'))
    colour_ppk = Decimal(str(colour_price_per_kg or 0))
    processing_ppk = Decimal(str(processing_cost_per_kg or 0))
    additional_ppk = Decimal(str(additional_cost_per_kg or 0))
    mesh_depth_d = Decimal(str(mesh_depth or 0))
    small_surcharge_ppk = Decimal(str(small_mesh_depth_price_per_kg or 0))
    starting_depth = int(additional_cost_starting_depth_md or 0)

    try:
        from .models import CompanySettings
        cs = CompanySettings.objects.first()
    except Exception:
        cs = None

    profit_mode = _g('profit_mode', 'static')
    if isinstance(profit_mode, str):
        profit_mode = profit_mode.strip().lower() or 'static'

    if profit_mode == 'dynamic':
        mesh_size_calc = Decimal(str(mesh_start))
    else:
        mesh_size_calc = Decimal(str((mesh_start + mesh_end) / 2))

    mesh_size_mid = mesh_size_calc
    daily_production = Decimal('0')
    if conversion_factor > 0 and mesh_size_calc > 0 and mesh_depth_d > 0 and knot_capacity_per_day > 0:
        daily_production = conversion_factor * mesh_size_calc * mesh_depth_d * knot_capacity_per_day / Decimal('1000')

    results = []
    for dp in (daily_profits or []):
        profit_label = dp.get('label', '') if isinstance(dp, dict) else ''
        profit_value = Decimal(str(dp.get('value', 0) if isinstance(dp, dict) else 0))

        if daily_production > 0:
            machine_cost_per_kg = machine_cost_per_day / daily_production
        else:
            machine_cost_per_kg = Decimal('0')

        per_kg_cost = (machine_cost_per_kg + processing_ppk + additional_ppk + twine_price_with_waste)

        if daily_production > 0:
            profit_per_kg = profit_value / daily_production
        else:
            profit_per_kg = Decimal('0')

        calculated_price = per_kg_cost + profit_per_kg

        small_mesh_surcharge = Decimal('0')
        if starting_depth and mesh_end <= starting_depth:
            small_mesh_surcharge = small_surcharge_ppk
            calculated_price += small_mesh_surcharge

        if gst_included:
            gst_rate = Decimal('0')
            if cs:
                gst_rate = cs.igst if cs.igst else Decimal('0')
                if gst_rate == 0:
                    gst_rate = (cs.cgst or Decimal('0')) + (cs.sgst or Decimal('0'))
            if gst_rate > 0:
                calculated_price = calculated_price / (Decimal('1') + gst_rate / Decimal('100'))

        results.append({
            'profit_label': profit_label,
            'profit_value': round(float(profit_value), 2),
            'calculated_price': round(float(calculated_price), 2),
        })

    return JsonResponse({'success': True, 'mesh_range': f'{mesh_start}\u2013{mesh_end}',
                        'results': results})
@login_required
def price_list_save_prices(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    try:
        data = json.loads(request.body) if request.body else {}
    except Exception:
        data = request.POST
    pk = data.get('price_list_key') if isinstance(data, dict) else request.POST.get('price_list_key')
    overrides = data.get('price_overrides') if isinstance(data, dict) else request.POST.get('price_overrides')
    label_overrides = data.get('mesh_label_overrides') if isinstance(data, dict) else request.POST.get('mesh_label_overrides')
    if isinstance(overrides, str):
        try:
            overrides = json.loads(overrides)
        except Exception:
            overrides = {}
    if not isinstance(overrides, dict):
        overrides = {}
    if isinstance(label_overrides, str):
        try:
            label_overrides = json.loads(label_overrides)
        except Exception:
            label_overrides = {}
    if not isinstance(label_overrides, dict):
        label_overrides = {}
    # normalize
    clean = {}
    for k, v in overrides.items():
        try:
            clean[str(k)] = str(Decimal(str(v)).quantize(Decimal('0.01')))
        except Exception:
            continue
    clean_labels = {}
    for k, v in label_overrides.items():
        if str(v).strip():
            clean_labels[str(k)] = str(v).strip()
    try:
        config = PriceListConfiguration.objects.get(price_list_key=pk)
    except (PriceListConfiguration.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'success': False, 'error': 'config not found'}, status=404)
    config.price_overrides = json.dumps(clean)
    config.mesh_label_overrides = json.dumps(clean_labels)
    config.save(update_fields=['price_overrides', 'mesh_label_overrides', 'updated_at'])
    return JsonResponse({'success': True, 'saved': len(clean), 'labels': len(clean_labels)})
@login_required
def price_list_update_config(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    try:
        data = json.loads(request.body) if request.body else {}
    except Exception:
        data = request.POST
    pk = data.get('price_list_key') if isinstance(data, dict) else request.POST.get('price_list_key')
    try:
        config = PriceListConfiguration.objects.get(price_list_key=pk)
    except (PriceListConfiguration.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'success': False, 'error': 'config not found'}, status=404)

    def _dec(key, default=None):
        v = data.get(key) if isinstance(data, dict) else request.POST.get(key)
        if v is None or v == '':
            return default
        try:
            return Decimal(str(v))
        except Exception:
            return default

    if 'twine_price' in data or 'twine_price' in request.POST:
        v = _dec('twine_price')
        if v is not None: config.twine_price = v
    if 'colour_price_per_kg' in data or 'colour_price_per_kg' in request.POST:
        v = _dec('colour_price_per_kg')
        if v is not None: config.colour_price_per_kg = v
    if 'additional_cost_starting_depth_md' in data or 'additional_cost_starting_depth_md' in request.POST:
        v = data.get('additional_cost_starting_depth_md') if isinstance(data, dict) else request.POST.get('additional_cost_starting_depth_md')
        if v not in (None, ''):
            try:
                config.additional_cost_starting_depth_md = int(v)
            except (ValueError, TypeError):
                pass
    if 'small_mesh_depth_price_per_kg' in data or 'small_mesh_depth_price_per_kg' in request.POST:
        v = _dec('small_mesh_depth_price_per_kg')
        if v is not None: config.small_mesh_depth_price_per_kg = v
    if 'processing_cost_per_kg' in data or 'processing_cost_per_kg' in request.POST:
        v = _dec('processing_cost_per_kg')
        if v is not None: config.processing_cost_per_kg = v
    if 'additional_cost_per_kg' in data or 'additional_cost_per_kg' in request.POST:
        v = _dec('additional_cost_per_kg')
        if v is not None: config.additional_cost_per_kg = v
    if 'mesh_depth' in data or 'mesh_depth' in request.POST:
        v = _dec('mesh_depth')
        if v is not None: config.mesh_depth = v
    if 'gst_included' in data or 'gst_included' in request.POST:
        v = data.get('gst_included') if isinstance(data, dict) else request.POST.get('gst_included')
        if isinstance(v, str):
            config.gst_included = v.lower() in ('true', '1', 'on', 'yes')
        elif v is not None:
            config.gst_included = bool(v)
    if 'machine_number' in data or 'machine_number' in request.POST:
        v = data.get('machine_number') if isinstance(data, dict) else request.POST.get('machine_number')
        if v is not None:
            config.machine_number = v
    config.save()
    return JsonResponse({'success': True})
def get_salary_expenses_breakdown(request):
    from .models import Expense
    from datetime import datetime
    from django.http import JsonResponse

    month_year = request.GET.get("month_year", "")
    try:
        parts = month_year.split("-")
        year = int(parts[0])
        month = int(parts[1])
    except (ValueError, IndexError, TypeError):
        return JsonResponse({"success": False, "error": "Invalid month format"})

    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1)
    else:
        end = datetime(year, month + 1, 1)

    salary_categories = ['Employee Salary', 'Mechanic Salary']
    expenses = Expense.objects.filter(
        expense_date__gte=start,
        expense_date__lt=end,
        expense_category__in=salary_categories,
        bill_to='Company',
    ).order_by('expense_category', 'expense_date')

    breakdown = []
    for exp in expenses:
        breakdown.append({
            "expense_id": exp.expense_id,
            "expense_date": exp.expense_date.strftime("%Y-%m-%d") if exp.expense_date else "",
            "expense_category": exp.expense_category or "",
            "expense_amount": str(exp.expense_amount or 0),
            "description": exp.description or "",
            "display_comment": exp.display_comment or "",
            "vendor": exp.vendor or "",
            "payment_method": exp.payment_method or "",
            "payment_status": exp.payment_status or "",
        })

    return JsonResponse({"success": True, "data": breakdown})



# ============================================================
# Independent Transportation Details Module (CRUD)
# ============================================================

def _transportation_details_context(request, form=None, edit_obj=None):
    qs = TransportationDetails.objects.all().order_by('transportation_type', 'transporter_name', 'id')
    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(
            Q(transporter_name__icontains=q) |
            Q(transporter_gst__icontains=q) |
            Q(delivery_place__icontains=q) |
            Q(vehicle_type__icontains=q) |
            Q(vehicle_number__icontains=q)
        )
    if form is None:
        form = forms.TransportationDetailsForm(instance=edit_obj)
    show_form = bool(edit_obj) or bool(form.errors) or (request.method == 'POST')
    return {
        'transportation_list': qs,
        'form': form,
        'edit_obj': edit_obj,
        'show_form': show_form,
        'q': q,
        'type_choices': TransportationDetails.TRANSPORTATION_TYPE_CHOICES,
    }


@login_required
def transportation_details_list(request):
    edit_id = request.GET.get('edit')
    edit_obj = TransportationDetails.objects.filter(pk=edit_id).first() if edit_id else None
    context = _transportation_details_context(request, edit_obj=edit_obj)
    return render(request, 'marania_invoice_app/transportation_details.html', context)


@login_required
def transportation_details_save(request):
    if request.method != 'POST':
        return redirect('transportation_details')

    action = request.POST.get('action') or 'save'
    pk = request.POST.get('id') or request.POST.get('transportation_id')

    if action == 'delete':
        obj = TransportationDetails.objects.filter(pk=pk).first()
        if obj:
            label = str(obj)
            obj.delete()
            messages.success(request, f"Transportation detail deleted: {label}")
        else:
            messages.warning(request, "Transportation detail not found.")
        return redirect('transportation_details')

    edit_obj = TransportationDetails.objects.filter(pk=pk).first() if pk else None
    form = forms.TransportationDetailsForm(request.POST, instance=edit_obj)
    if form.is_valid():
        obj = form.save()
        if edit_obj:
            messages.success(request, f"Transportation detail updated: {obj.transporter_name}")
        else:
            messages.success(request, f"Transportation detail added: {obj.transporter_name}")
        return redirect('transportation_details')

    # Invalid form: re-render list page with errors and open the form
    context = _transportation_details_context(request, form=form, edit_obj=edit_obj)
    return render(request, 'marania_invoice_app/transportation_details.html', context)


@login_required
def transportation_details_view(request, pk):
    obj = TransportationDetails.objects.filter(pk=pk).first()
    if not obj:
        messages.error(request, "Transportation detail not found.")
        return redirect('transportation_details')
    return render(request, 'marania_invoice_app/transportation_details_view.html', {
        'obj': obj,
        'type_choices': TransportationDetails.TRANSPORTATION_TYPE_CHOICES,
    })
