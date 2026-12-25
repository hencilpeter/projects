"""Views for the separate E-Way Bill module (gstinapi.in integration)."""
import base64
import json
import re
from datetime import datetime
from decimal import Decimal, ROUND_DOWN

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from ..models import (
    CompanySettings, EwayBill, EwayBillConfig, EwayBillLog,
    Invoice, InvoiceItem, Parties,
)
from ..modules import MODULE
from . import client
from .client import EwayBillError, redact
from .crypto import decrypt_secret, encrypt_secret
from .payload import build_eway_payload, default_form_values, clean_gstin, clean_vehicle_no, invoice_pdf_summary


def _get_config():
    config, _created = EwayBillConfig.objects.get_or_create(id=1)
    return config


def _eway_json_download_response(invoice, data, prefix="EWB_Payload"):
    """Return arbitrary JSON data as a downloadable file named with customer + timestamp."""
    customer_name = (invoice.customer_name or "").strip()
    if not customer_name:
        customer_name = getattr(invoice, "customer_code", "") or "Customer"
    safe_name = re.sub(r"[^A-Za-z0-9]+", "_", customer_name).strip("_") or "Customer"
    safe_name = safe_name[:60]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{prefix}_{safe_name}_{timestamp}.json"
    content = json.dumps(data, indent=4, ensure_ascii=False, default=str)
    response = HttpResponse(content, content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _eway_payload_json_response(invoice, payload):
    return _eway_json_download_response(invoice, payload, "EWB_Payload")


def _eway_post_request_json_response(invoice, config, payload):
    """Full POST request preview: URL, headers, and body (secrets masked)."""
    body = client.auth_body(config)
    body["payload"] = payload
    header_name = getattr(config, "api_key_header", None) or "x-api-key"
    preview = {
        "method": "POST",
        "url": client.endpoint_url(config, "endpoint_generate", "/v1/ewaybill"),
        "headers": {
            "Content-Type": "application/json",
            "Accept": "application/json",
            header_name: "***",
        },
        "body": redact(body),
    }
    return _eway_json_download_response(invoice, preview, "EWB_PostRequest")


def _user_name(request):
    user = getattr(request, "user", None)
    return getattr(user, "username", "") or ""


def _json_snippet(value, limit=40000):
    if value is None:
        return ""
    try:
        text = json.dumps(value, default=str)
    except Exception:
        text = str(value)
    return text[:limit]


def _write_log(action, request, success, invoice_number=None, ewaybill_no=None,
               status_code=None, error_code=None, message=None, credits=None,
               request_body=None, response_body=None):
    safe_req = redact(request_body) if request_body is not None else None
    safe_resp = redact(response_body) if response_body is not None else None
    try:
        EwayBillLog.objects.create(
            action=action,
            invoice_number=invoice_number or None,
            ewaybill_no=ewaybill_no or None,
            success=bool(success),
            status_code=status_code,
            error_code=(str(error_code) if error_code else "")[:100] or None,
            message=(str(message) if message else "")[:2000] or None,
            credits_remaining=credits if isinstance(credits, int) else None,
            request_json=_json_snippet(safe_req),
            response_json=_json_snippet(safe_resp),
            user=_user_name(request),
        )
    except Exception:
        pass


def _log_error(action, request, exc, invoice_number=None, ewaybill_no=None, request_body=None):
    _write_log(
        action, request, False, invoice_number=invoice_number, ewaybill_no=ewaybill_no,
        status_code=exc.status_code, error_code=exc.code, message=exc.message,
        credits=exc.credits, request_body=request_body, response_body=exc.response,
    )


def _extract_credits(data):
    try:
        return int(data.get("credits_remaining"))
    except (TypeError, ValueError, AttributeError):
        return None


def _mask(value, visible=2):
    if not value:
        return ""
    value = str(value)
    if len(value) <= visible:
        return "••••"
    return "•" * max(4, len(value) - visible) + value[-visible:]


# ---------------------------------------------------------------------------
# Settings / configuration
# ---------------------------------------------------------------------------

def ewaybill_settings(request):
    config = _get_config()

    if request.method == "POST":
        action = request.POST.get("action", "save")

        gstin = clean_gstin(request.POST.get("gstin") or "")
        config.gstin = gstin or None
        config.enabled = request.POST.get("enabled") == "1"
        config.test_mode = request.POST.get("test_mode") == "1"

        # Provider / API configuration
        config.provider = (request.POST.get("provider") or "gstinapi").strip() or "gstinapi"
        config.api_base_url = (request.POST.get("api_base_url") or "https://www.gstinapi.in").strip().rstrip("/") or "https://www.gstinapi.in"
        config.api_key_header = (request.POST.get("api_key_header") or "x-api-key").strip() or "x-api-key"
        endpoint_defaults = {
            "endpoint_credentials_test": "/v1/ewaybill/credentials/test",
            "endpoint_validate": "/v1/ewaybill/validate",
            "endpoint_generate": "/v1/ewaybill",
            "endpoint_lookup": "/v1/ewaybill/lookup",
            "endpoint_details": "/v1/ewaybill/details",
            "endpoint_pdf": "/v1/ewaybill/pdf",
            "endpoint_update_vehicle": "/v1/ewaybill/update-vehicle",
            "endpoint_cancel": "/v1/ewaybill/cancel",
            "endpoint_close": "/v1/ewaybill/close",
            "endpoint_extend_validity": "/v1/ewaybill/extend-validity",
        }
        for _attr, _default in endpoint_defaults.items():
            setattr(config, _attr, (request.POST.get(_attr) or _default).strip() or _default)

        # Payload / transport defaults
        config.supply_type = (request.POST.get("supply_type") or "O").strip().upper() or "O"
        try:
            config.sub_supply_type = int(request.POST.get("sub_supply_type") or 1)
        except (TypeError, ValueError):
            config.sub_supply_type = 1
        config.doc_type = (request.POST.get("doc_type") or "INV").strip().upper() or "INV"
        try:
            config.transaction_type = int(request.POST.get("transaction_type") or 1)
        except (TypeError, ValueError):
            config.transaction_type = 1
        config.default_item_name = (request.POST.get("default_item_name") or "Goods").strip() or "Goods"
        config.default_include_item_list = request.POST.get("default_include_item_list") == "1"
        config.default_from_place = (request.POST.get("default_from_place") or "").strip() or None
        config.default_to_place = (request.POST.get("default_to_place") or "").strip() or None
        try:
            config.default_distance_km = int(request.POST.get("default_distance_km") or 0)
        except (TypeError, ValueError):
            config.default_distance_km = 0
        config.default_vehicle_no = (request.POST.get("default_vehicle_no") or "").strip() or None
        config.default_transporter_id = (request.POST.get("default_transporter_id") or "").strip() or None
        config.default_transporter_name = (request.POST.get("default_transporter_name") or "").strip() or None
        config.default_transport_mode = request.POST.get("default_transport_mode") or "1"
        config.default_vehicle_type = request.POST.get("default_vehicle_type") or "R"
        config.default_qty_unit = (request.POST.get("default_qty_unit") or "KGS").strip().upper() or "KGS"
        config.default_pdf_print_type = "regular" if request.POST.get("default_pdf_print_type") == "regular" else "detailed"

        username = (request.POST.get("portal_username") or "").strip()
        password = request.POST.get("portal_password") or ""
        api_key = (request.POST.get("api_key") or "").strip()
        if username:
            config.portal_username_enc = encrypt_secret(username)
        if password:
            config.portal_password_enc = encrypt_secret(password)
        if api_key:
            config.api_key_enc = encrypt_secret(api_key)
        if request.POST.get("clear_portal_password") == "1":
            config.portal_password_enc = ""
        if request.POST.get("clear_api_key") == "1":
            config.api_key_enc = ""
        config.updated_by = _user_name(request)
        config.save()

        if action == "test_credentials":
            try:
                data, status = client.test_credentials(config)
                _write_log(
                    "credentials_test", request, True,
                    status_code=status, message=data.get("message", "Credentials valid"),
                    credits=_extract_credits(data),
                    request_body={"gstin": config.gstin, "gstin_username": "***", "password": "***"},
                    response_body=data,
                )
                messages.success(request, data.get("message") or "Portal credentials are valid.")
            except EwayBillError as exc:
                _log_error(
                    "credentials_test", request, exc,
                    request_body={"gstin": config.gstin, "gstin_username": "***", "password": "***"},
                )
                messages.error(request, f"Credential test failed: {exc.message}" + (f" (code {exc.code})" if exc.code else ""))
            return redirect("ewaybill_settings")

        messages.success(request, "E-Way Bill settings saved.")
        return redirect("ewaybill_settings")

    username = decrypt_secret(config.portal_username_enc)
    context = {
        "config": config,
        "has_portal_username": bool(config.portal_username_enc),
        "masked_portal_username": _mask(username, 2),
        "has_portal_password": bool(config.portal_password_enc),
        "has_api_key_saved": bool(config.api_key_enc),
        "env_api_key_present": bool((client.os.environ.get("EWAYBILL_API_KEY") or client.os.environ.get("GSTINAPI_API_KEY") or "").strip()),
        "env_encryption_key_present": bool((client.os.environ.get("EWAYBILL_ENCRYPTION_KEY") or "").strip()),
        "recent_logs": EwayBillLog.objects.filter(action="credentials_test")[:5],
    }
    return render(request, "marania_invoice_app/ewaybill_settings.html", context)


# ---------------------------------------------------------------------------
# List / Generate / Details
# ---------------------------------------------------------------------------

def ewaybill_list(request):
    qs = EwayBill.objects.all()
    status = request.GET.get("status") or ""
    q = (request.GET.get("q") or "").strip()
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(invoice_number__icontains=q)
    # Invoices available for generation (recent first)
    invoices = Invoice.objects.exclude(payment_status="Cancelled").order_by("-invoice_date", "-invoice_number")
    context = {
        "ewaybills": qs[:500],
        "status_filter": status,
        "q": q,
        "invoices": invoices[:300],
        "config": _get_config(),
    }
    return render(request, "marania_invoice_app/ewaybill_list.html", context)


def ewaybill_generate(request, invoice_number):
    invoice = Invoice.objects.filter(invoice_number=invoice_number).first()
    if not invoice:
        messages.error(request, f"Invoice {invoice_number} not found.")
        return redirect("ewaybill_list")

    config = _get_config()
    company = CompanySettings.objects.first()
    party = Parties.objects.filter(code=invoice.customer_code).first()
    items = list(InvoiceItem.objects.filter(invoice=invoice).order_by("id"))
    # Pre-compute taxable subtotal per item for the display table
    # Values synced with the Invoice PDF (get_invoice_dictonaries logic)
    pdf_summary = invoice_pdf_summary(invoice, items, company, party)
    for _idx, _item in enumerate(items):
        _item.taxable_amount = pdf_summary["item_amounts"][_idx] if _idx < len(pdf_summary["item_amounts"]) else Decimal("0.00")
        _item.line_gst_amount = Decimal("0.00")
        _item.total_incl_gst = _item.taxable_amount

    # Consolidated HSN-level summary for default display (individual items hidden)
    _groups = {}
    for _item in items:
        _hsn = str(_item.item_hsn_code or "").strip() or "—"
        _g = _groups.setdefault(_hsn, {
            "hsn": _hsn, "quantity": Decimal("0"), "taxable": Decimal("0"),
            "gst": Decimal("0"), "total": Decimal("0"),
        })
        try:
            _g["quantity"] += Decimal(str(_item.item_quantity or 0))
        except Exception:
            pass
        _g["taxable"] += Decimal(str(_item.taxable_amount or 0))
    consolidated_items = list(_groups.values())

    def _allocate_amount(total_amt, weights):
        total_amt = Decimal(str(total_amt or 0)).quantize(Decimal("0.01"))
        total_w = sum((Decimal(str(w or 0)) for w in weights), Decimal("0"))
        shares = []
        remaining = total_amt
        for _i, _w in enumerate(weights):
            if _i == len(weights) - 1:
                share = remaining
            else:
                share = ((total_amt * Decimal(str(_w or 0))) / total_w).quantize(Decimal("0.01"), rounding=ROUND_DOWN) if total_w > 0 else Decimal("0.00")
                remaining -= share
            shares.append(share)
        return shares

    _round_diff = (pdf_summary["rounded_total"] - (pdf_summary["subtotal"] + pdf_summary["total_gst"])).quantize(Decimal("0.01"))

    if consolidated_items:
        _gst_shares = _allocate_amount(pdf_summary["total_gst"], [g["taxable"] for g in consolidated_items])
        for _g, _gs in zip(consolidated_items, _gst_shares):
            _g["gst"] = _gs
            _g["total"] = (_g["taxable"] + _gs).quantize(Decimal("0.01"))

    if items:
        _line_gst_shares = _allocate_amount(pdf_summary["total_gst"], [it.taxable_amount for it in items])
        for _it, _lg in zip(items, _line_gst_shares):
            _it.line_gst_amount = _lg
            _it.total_incl_gst = (Decimal(str(_it.taxable_amount)) + _lg).quantize(Decimal("0.01"))

    existing = (
        EwayBill.objects.filter(invoice_number=invoice.invoice_number)
        .exclude(status="Failed").exclude(ewaybill_no__isnull=True).first()
    )
    defaults = default_form_values(invoice, company, party, config)
    values = dict(defaults)

    validation_result = None
    error_message = ""
    posted = False

    if request.method == "POST":
        posted = True
        for key in defaults.keys():
            if key in request.POST:
                values[key] = request.POST.get(key, "")
        values["include_item_list"] = request.POST.get("include_item_list") == "1"
        values["include_total_qty"] = request.POST.get("include_total_qty") == "1"
        values["include_transporter_name"] = request.POST.get("include_transporter_name") == "1"
        action = request.POST.get("action") or "generate"

        payload = None
        try:
            payload = build_eway_payload(invoice, items, company, party, values, config)
        except ValueError as exc:
            error_message = str(exc)

        if action == "download_payload":
            if payload is not None:
                return _eway_payload_json_response(invoice, payload)
        if action == "download_request":
            if payload is not None:
                return _eway_post_request_json_response(invoice, config, payload)
        if payload is not None and action not in ("download_payload", "download_request"):
            # Always validate first (free, catches common errors)
            try:
                validate_data, v_status = client.validate_payload(config, payload)
                validation_result = validate_data
                _write_log(
                    "validate", request, True, invoice_number=invoice.invoice_number,
                    status_code=v_status, message="Payload validated", credits=_extract_credits(validate_data),
                    request_body={"payload": payload}, response_body=validate_data,
                )
                if validate_data.get("valid") is False or validate_data.get("errors"):
                    errs = validate_data.get("errors") or []
                    if action == "validate":
                        error_message = "Validation found errors. Fix them before generating the E-Way Bill."
                    else:
                        error_message = "E-Way Bill payload has validation errors. Fix them before generating."
                    if errs:
                        first = errs[0]
                        error_message += f" ({first.get('field', '')}: {first.get('message', '')})"
            except EwayBillError as exc:
                _log_error(
                    "validate", request, exc, invoice_number=invoice.invoice_number,
                    request_body={"payload": payload},
                )
                error_message = f"Validation request failed: {exc.message}" + (f" (code {exc.code})" if exc.code else "")

            if action == "generate" and not error_message:
                if not config.enabled:
                    error_message = "E-Way Bill module is disabled. Enable it in E-Way Bill Settings."
                else:
                    gstin, username, password = client.portal_credentials(config)
                    if not (gstin and username and password):
                        error_message = "Portal GSTIN / username / password are not configured in E-Way Bill Settings."
                    else:
                        try:
                            data, g_status = client.generate_ewaybill(config, payload)
                            ewb_no = str(data.get("ewaybill_no") or "").strip()
                            if not ewb_no:
                                raise EwayBillError("API provider response did not include an e-way bill number.", "NO_EWB_NO", g_status, data)
                            ewb = EwayBill.objects.create(
                                invoice_number=invoice.invoice_number,
                                ewaybill_no=ewb_no,
                                ewaybill_date=str(data.get("ewaybill_date") or ""),
                                valid_upto=str(data.get("valid_upto") or ""),
                                status="Generated",
                                is_test_mode=bool(config.test_mode),
                                doc_type=str(payload.get("docType") or config.doc_type or "INV"),
                                doc_no=str(invoice.invoice_number),
                                doc_date=invoice.invoice_date.strftime("%d/%m/%Y") if invoice.invoice_date else "",
                                gstin=config.gstin,
                                from_pincode=str(values.get("from_pincode") or ""),
                                to_pincode=str(values.get("to_pincode") or ""),
                                distance_km=int(float(str(values.get("distance_km") or 0) or 0)),
                                trans_mode=str(values.get("trans_mode") or "1"),
                                vehicle_no=clean_vehicle_no(values.get("vehicle_no") or ""),
                                vehicle_type=str(values.get("vehicle_type") or "R"),
                                transporter_id=clean_gstin(values.get("transporter_id") or ""),
                                transporter_name=str(values.get("transporter_name") or ""),
                                qty_unit=str(values.get("qty_unit") or config.default_qty_unit or "KGS"),
                                include_item_list=str(values.get("include_item_list") or "").strip().lower() in ("1", "true", "on", "yes"),
                                payload_json=_json_snippet(payload),
                                response_json=_json_snippet(data),
                                created_by=_user_name(request),
                            )
                            _write_log(
                                "generate", request, True, invoice_number=invoice.invoice_number,
                                ewaybill_no=ewb_no, status_code=g_status, message="E-Way Bill generated",
                                credits=_extract_credits(data), request_body={"payload": payload, "gstin": config.gstin, "gstin_username": "***", "password": "***"},
                                response_body=data,
                            )
                            if data.get("already_existed"):
                                messages.info(request, f"E-Way Bill already existed for this invoice: {ewb_no}")
                            else:
                                messages.success(request, f"E-Way Bill generated successfully: {ewb_no}")
                            return redirect("ewaybill_detail", ewaybill_no=ewb.ewaybill_no)
                        except EwayBillError as exc:
                            # Attempt recovery via lookup when portal says already generated / duplicate
                            recovered = None
                            msg_lower = (exc.message or "").lower()
                            if "already" in msg_lower or "duplicate" in msg_lower or exc.code in ("604", "EWB_ALREADY_GENERATED"):
                                try:
                                    look_data, look_status = client.lookup_ewaybill(config, str(payload.get("docType") or config.doc_type or "INV"), str(invoice.invoice_number))
                                    _write_log(
                                        "lookup", request, True, invoice_number=invoice.invoice_number,
                                        status_code=look_status, message="Lookup after duplicate/already-generated response",
                                        credits=_extract_credits(look_data),
                                        request_body={"doc_type": str(payload.get("docType") or config.doc_type or "INV"), "doc_no": invoice.invoice_number},
                                        response_body=look_data,
                                    )
                                    recovered = look_data
                                except EwayBillError as look_exc:
                                    _log_error("lookup", request, look_exc, invoice_number=invoice.invoice_number)
                            if recovered and recovered.get("ewaybill_no"):
                                ewb_no = str(recovered.get("ewaybill_no"))
                                ewb = EwayBill.objects.create(
                                    invoice_number=invoice.invoice_number,
                                    ewaybill_no=ewb_no,
                                    ewaybill_date=str(recovered.get("ewaybill_date") or ""),
                                    valid_upto=str(recovered.get("valid_upto") or ""),
                                    status="Generated",
                                    is_test_mode=bool(config.test_mode),
                                    doc_type=str(payload.get("docType") or config.doc_type or "INV"), doc_no=str(invoice.invoice_number),
                                    doc_date=invoice.invoice_date.strftime("%d/%m/%Y") if invoice.invoice_date else "",
                                    gstin=config.gstin,
                                    from_pincode=str(values.get("from_pincode") or ""),
                                    to_pincode=str(values.get("to_pincode") or ""),
                                    distance_km=int(float(str(values.get("distance_km") or 0) or 0)),
                                    trans_mode=str(values.get("trans_mode") or "1"),
                                    vehicle_no=clean_vehicle_no(values.get("vehicle_no") or ""),
                                    vehicle_type=str(values.get("vehicle_type") or "R"),
                                    transporter_id=clean_gstin(values.get("transporter_id") or ""),
                                    transporter_name=str(values.get("transporter_name") or ""),
                                    qty_unit=str(values.get("qty_unit") or config.default_qty_unit or "KGS"),
                                    include_item_list=str(values.get("include_item_list") or "").strip().lower() in ("1", "true", "on", "yes"),
                                    payload_json=_json_snippet(payload),
                                    response_json=_json_snippet(recovered),
                                    created_by=_user_name(request),
                                )
                                messages.success(request, f"Existing E-Way Bill found and linked: {ewb_no}")
                                return redirect("ewaybill_detail", ewaybill_no=ewb_no)

                            _write_log(
                                "generate", request, False, invoice_number=invoice.invoice_number,
                                status_code=exc.status_code, error_code=exc.code, message=exc.message,
                                credits=exc.credits,
                                request_body={"payload": payload, "gstin": config.gstin, "gstin_username": "***", "password": "***"},
                                response_body=exc.response,
                            )
                            error_message = f"E-Way Bill generation failed: {exc.message}" + (
                                f" (error code {exc.code})" if exc.code else ""
                            )
                            if exc.credits is not None:
                                error_message += f" — credits remaining: {exc.credits}"

    context = {
        "invoice": invoice,
        "items": items,
        "consolidated_items": consolidated_items,
        "party": party,
        "company": company,
        "config": config,
        "existing": existing,
        "values": values,
        "validation_result": validation_result,
        "error_message": error_message,
        "posted": posted,
        "company_only_transport": bool(
            getattr(invoice, "company_transportation_id", None)
            and not getattr(invoice, "main_transportation_id", None)
            and not getattr(invoice, "local_transportation_id", None)
        ),
    }
    return render(request, "marania_invoice_app/ewaybill_generate.html", context)


def ewaybill_detail(request, ewaybill_no):
    ewb = EwayBill.objects.filter(ewaybill_no=ewaybill_no).first()
    if not ewb:
        messages.error(request, f"E-Way Bill {ewaybill_no} not found.")
        return redirect("ewaybill_list")
    payload_pretty = ""
    response_pretty = ""
    try:
        if ewb.payload_json:
            payload_pretty = json.dumps(json.loads(ewb.payload_json), indent=2)
    except Exception:
        payload_pretty = ewb.payload_json or ""
    try:
        if ewb.response_json:
            response_pretty = json.dumps(json.loads(ewb.response_json), indent=2)
    except Exception:
        response_pretty = ewb.response_json or ""
    payload_obj = {}
    try:
        if ewb.payload_json:
            payload_obj = json.loads(ewb.payload_json) or {}
    except Exception:
        payload_obj = {}

    # Defaults for the Update Vehicle / Part-B form
    partb = {
        "from_place": str(payload_obj.get("fromPlace") or "").strip(),
        "from_state": payload_obj.get("fromStateCode") or payload_obj.get("actFromStateCode") or "",
        "trans_mode": "1",
        "vehicle_no": ewb.vehicle_no or str(payload_obj.get("vehicleNo") or ""),
        "reason_code": "4" if not (ewb.vehicle_no or ewb.valid_upto) else "1",
    }
    _ewb_mode = str(ewb.trans_mode or payload_obj.get("transMode") or "1").strip()
    partb["trans_mode"] = _ewb_mode if _ewb_mode in ("1", "2", "3", "4") else "1"
    _config = _get_config()
    if not partb["from_place"]:
        _company = CompanySettings.objects.first()
        partb["from_place"] = (getattr(_company, "company_state", "") if _company else "") or getattr(_config, "default_from_place", "") or ""
    if not partb["from_state"]:
        _company = CompanySettings.objects.first()
        partb["from_state"] = (getattr(_company, "company_state_code", "") if _company else "") or ""

    context = {
        "ewb": ewb,
        "logs": EwayBillLog.objects.filter(ewaybill_no=ewaybill_no)[:50],
        "payload_pretty": payload_pretty,
        "response_pretty": response_pretty,
        "config": _config,
        "partb": partb,
    }
    return render(request, "marania_invoice_app/ewaybill_detail.html", context)


# ---------------------------------------------------------------------------
# PDF / actions
# ---------------------------------------------------------------------------

def ewaybill_pdf(request, ewaybill_no):
    ewb = EwayBill.objects.filter(ewaybill_no=ewaybill_no).first()
    if not ewb:
        messages.error(request, f"E-Way Bill {ewaybill_no} not found.")
        return redirect("ewaybill_list")
    config = _get_config()
    print_type = request.GET.get("print_type") or getattr(config, "default_pdf_print_type", "detailed") or "detailed"
    if print_type not in ("detailed", "regular"):
        print_type = "detailed"
    req_body = {"ewaybill_no": ewaybill_no, "print_type": print_type, "format": "base64"}
    try:
        data, status = client.ewaybill_pdf(config, ewaybill_no, print_type=print_type)
        b64 = data.get("pdf_base64") or ""
        if not b64:
            raise EwayBillError("API provider did not return PDF data.", "NO_PDF", status, data)
        pdf_bytes = base64.b64decode(b64)
        log_resp = dict(data)
        log_resp.pop("pdf_base64", None)
        log_resp["pdf_base64_length"] = len(b64)
        _write_log(
            "pdf", request, True, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            status_code=status, message="E-Way Bill PDF downloaded", credits=_extract_credits(data),
            request_body=req_body, response_body=log_resp,
        )
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        # Default filename: eWayBill_<customer>_<currenttimestamp>.pdf
        customer_name = ""
        inv = Invoice.objects.filter(invoice_number=ewb.invoice_number).only('customer_name').first()
        if inv and inv.customer_name:
            customer_name = inv.customer_name
        if not customer_name and ewb.payload_json:
            try:
                _pl = json.loads(ewb.payload_json)
                customer_name = _pl.get('toTrdName') or ''
            except Exception:
                customer_name = ''
        if not customer_name:
            customer_name = ewb.invoice_number or 'Customer'
        safe_customer = re.sub(r"[^A-Za-z0-9]+", "_", str(customer_name)).strip("_")[:60] or "Customer"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"eWayBill_{safe_customer}_{timestamp}.pdf"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
    except EwayBillError as exc:
        _log_error("pdf", request, exc, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no, request_body=req_body)
        messages.error(request, f"PDF download failed: {exc.message}" + (f" (code {exc.code})" if exc.code else ""))
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)
    except Exception as exc:
        messages.error(request, f"PDF download failed: {exc}")
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)


@require_POST
def ewaybill_update_vehicle(request, ewaybill_no):
    ewb = EwayBill.objects.filter(ewaybill_no=ewaybill_no).first()
    if not ewb:
        messages.error(request, f"E-Way Bill {ewaybill_no} not found.")
        return redirect("ewaybill_list")
    if ewb.status != "Generated":
        messages.error(request, f"Vehicle/Part-B can be updated only for an active (Generated) E-Way Bill. Current status: {ewb.status}.")
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)
    config = _get_config()

    # Collect and validate the Update Vehicle / Part-B inputs against the
    # gstinapi.in / NIC Update Part-B requirements before calling the API.
    from_place = (request.POST.get("from_place") or "").strip()
    from_state_raw = (request.POST.get("from_state") or "").strip()
    reason_code = (request.POST.get("reason_code") or "4").strip()
    reason_remark = (request.POST.get("reason_remark") or "").strip()
    trans_mode = (request.POST.get("trans_mode") or ewb.trans_mode or "1").strip()
    if trans_mode not in ("1", "2", "3", "4"):
        trans_mode = "1"
    vehicle_no = clean_vehicle_no(request.POST.get("vehicle_no") or "")
    trans_doc_no = (request.POST.get("trans_doc_no") or "").strip()
    trans_doc_date_raw = (request.POST.get("trans_doc_date") or "").strip()

    errors = []
    if not from_place:
        errors.append("From Place is required.")
    elif len(from_place) > 50:
        errors.append("From Place must be 50 characters or fewer.")

    from_state = None
    if not from_state_raw:
        errors.append("From State Code is required.")
    else:
        try:
            from_state = int(from_state_raw)
            if not (1 <= from_state <= 99):
                errors.append("From State Code must be a valid NIC state code (1-99).")
        except (TypeError, ValueError):
            errors.append("From State Code must be a numeric NIC state code.")

    if reason_code not in ("1", "2", "3", "4"):
        errors.append("Reason Code must be 1, 2, 3 or 4.")
    if len(reason_remark) > 50:
        errors.append("Remark must be 50 characters or fewer.")
    if reason_code == "3" and not reason_remark:
        errors.append("Remark is required when Reason Code is 3 (Others).")

    if trans_mode == "1":
        if not vehicle_no:
            errors.append("Vehicle No is required for Road transport.")
        elif not (7 <= len(vehicle_no) <= 15):
            errors.append("Vehicle No must be 7 to 15 alphanumeric characters.")
    else:
        if not trans_doc_no:
            errors.append("Transport Doc No is required for Rail/Air/Ship transport.")
        elif len(trans_doc_no) > 15:
            errors.append("Transport Doc No must be 15 characters or fewer.")
        if not trans_doc_date_raw:
            errors.append("Transport Doc Date is required for Rail/Air/Ship transport.")

    trans_doc_date = ""
    if trans_doc_date_raw:
        # Accept yyyy-mm-dd from the HTML date input and normalise to dd/mm/yyyy
        _date_text = trans_doc_date_raw
        if "-" in _date_text:
            _parts = _date_text.split("-")
            if len(_parts) == 3 and len(_parts[0]) == 4:
                _date_text = f"{_parts[2]}/{_parts[1]}/{_parts[0]}"
        try:
            trans_doc_date = datetime.strptime(_date_text, "%d/%m/%Y").strftime("%d/%m/%Y")
        except ValueError:
            errors.append("Transport Doc Date must be a valid date in dd/mm/yyyy format.")

    if errors:
        error_message = " ".join(errors)
        ewb.last_error_code = "PARTB_VALIDATION_ERROR"
        ewb.last_error_message = error_message
        ewb.save()
        _write_log(
            "update_vehicle", request, False,
            invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            error_code="PARTB_VALIDATION_ERROR", message=error_message,
            request_body={
                "ewaybill_no": ewaybill_no,
                "from_place": from_place,
                "from_state": from_state_raw,
                "reason_code": reason_code,
                "reason_remark": reason_remark,
                "trans_mode": trans_mode,
                "vehicle_no": vehicle_no,
                "trans_doc_no": trans_doc_no,
                "trans_doc_date": trans_doc_date_raw,
            },
        )
        messages.error(request, f"Update vehicle failed: {error_message}")
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)

    data = {
        "from_place": from_place,
        "from_state": from_state,
        "reason_code": reason_code,
        "trans_mode": trans_mode,
    }
    if reason_remark:
        data["reason_remark"] = reason_remark
    if trans_mode == "1":
        # vehicle_no is required for road and not sent for rail/air/ship
        data["vehicle_no"] = vehicle_no
    if trans_doc_no:
        data["trans_doc_no"] = trans_doc_no
    if trans_doc_date:
        data["trans_doc_date"] = trans_doc_date
    req_body = dict(data, ewaybill_no=ewaybill_no)
    try:
        resp, status = client.update_vehicle(config, ewaybill_no, data)
        ewb.vehicle_no = data.get("vehicle_no") or ""
        ewb.trans_mode = trans_mode
        _valid_upto = resp.get("valid_upto") or resp.get("validUpto")
        if _valid_upto:
            ewb.valid_upto = str(_valid_upto)
        ewb.response_json = _json_snippet(resp)
        ewb.last_error_code = None
        ewb.last_error_message = None
        ewb.save()
        _write_log(
            "update_vehicle", request, True, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            status_code=status, message="Vehicle/Part-B updated", credits=_extract_credits(resp),
            request_body=req_body, response_body=resp,
        )
        messages.success(request, f"Vehicle updated for E-Way Bill {ewaybill_no}.")
    except EwayBillError as exc:
        ewb.last_error_code = (str(exc.code) if exc.code else "")[:100] or None
        ewb.last_error_message = exc.message
        ewb.save()
        _log_error("update_vehicle", request, exc, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no, request_body=req_body)
        messages.error(request, f"Update vehicle failed: {exc.message}" + (f" (code {exc.code})" if exc.code else ""))
    return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)


@require_POST
def ewaybill_cancel(request, ewaybill_no):
    ewb = EwayBill.objects.filter(ewaybill_no=ewaybill_no).first()
    if not ewb:
        messages.error(request, f"E-Way Bill {ewaybill_no} not found.")
        return redirect("ewaybill_list")
    if ewb.status != "Generated":
        messages.error(request, f"Only an active (Generated) E-Way Bill can be cancelled. Current status: {ewb.status}.")
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)
    config = _get_config()
    cancel_reason_code = (request.POST.get("cancel_reason_code") or "").strip()
    cancel_remark = (request.POST.get("cancel_remark") or "").strip()

    errors = []
    if cancel_reason_code and cancel_reason_code not in ("1", "2", "3", "4"):
        errors.append("Cancel Reason Code must be 1 (Duplicate), 2 (Order Cancelled), 3 (Data Entry Mistake) or 4 (Others).")
    if len(cancel_remark) > 100:
        errors.append("Cancel Remark must be 100 characters or fewer.")

    data = {}
    if cancel_reason_code:
        data["cancel_reason_code"] = cancel_reason_code
    if cancel_remark:
        data["cancel_remark"] = cancel_remark
    req_body = dict(data, ewaybill_no=ewaybill_no)

    if errors:
        error_message = " ".join(errors)
        ewb.last_error_code = "CANCEL_VALIDATION_ERROR"
        ewb.last_error_message = error_message
        ewb.save()
        _write_log(
            "cancel", request, False,
            invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            error_code="CANCEL_VALIDATION_ERROR", message=error_message,
            request_body=req_body,
        )
        messages.error(request, f"Cancel failed: {error_message}")
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)

    try:
        resp, status = client.cancel_ewaybill(config, ewaybill_no, data)
        ewb.status = "Cancelled"
        ewb.response_json = _json_snippet(resp)
        ewb.last_error_code = None
        ewb.last_error_message = None
        ewb.save()
        _write_log(
            "cancel", request, True, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            status_code=status, message="E-Way Bill cancelled", credits=_extract_credits(resp),
            request_body=req_body, response_body=resp,
        )
        messages.success(request, f"E-Way Bill {ewaybill_no} cancelled.")
    except EwayBillError as exc:
        ewb.last_error_code = (str(exc.code) if exc.code else "")[:100] or None
        ewb.last_error_message = exc.message
        ewb.save()
        _log_error("cancel", request, exc, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no, request_body=req_body)
        messages.error(request, f"Cancel failed: {exc.message}" + (f" (code {exc.code})" if exc.code else ""))
    return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)


@require_POST
def ewaybill_close(request, ewaybill_no):
    ewb = EwayBill.objects.filter(ewaybill_no=ewaybill_no).first()
    if not ewb:
        messages.error(request, f"E-Way Bill {ewaybill_no} not found.")
        return redirect("ewaybill_list")
    if ewb.status != "Generated":
        messages.error(request, f"Only an active (Generated) E-Way Bill can be closed. Current status: {ewb.status}.")
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)
    config = _get_config()
    closure_date_raw = (request.POST.get("closure_date") or "").strip()
    remarks = (request.POST.get("remarks") or "").strip()

    errors = []
    closure_date = ""
    if not closure_date_raw:
        errors.append("Closure Date is required.")
    else:
        # Accept yyyy-mm-dd from the HTML date input and normalise to dd/MM/yyyy
        _date_text = closure_date_raw
        if "-" in _date_text:
            _parts = _date_text.split("-")
            if len(_parts) == 3 and len(_parts[0]) == 4:
                _date_text = f"{_parts[2]}/{_parts[1]}/{_parts[0]}"
        try:
            closure_date = datetime.strptime(_date_text, "%d/%m/%Y").strftime("%d/%m/%Y")
        except ValueError:
            errors.append("Closure Date must be a valid date in dd/mm/yyyy format.")

    if not remarks:
        errors.append("Remarks is required when closing an E-Way Bill.")
    elif len(remarks) > 100:
        errors.append("Remarks must be 100 characters or fewer.")

    data = {}
    if closure_date:
        data["closure_date"] = closure_date
    if remarks:
        data["remarks"] = remarks
    req_body = dict(data, ewaybill_no=ewaybill_no)

    if errors:
        error_message = " ".join(errors)
        ewb.last_error_code = "CLOSE_VALIDATION_ERROR"
        ewb.last_error_message = error_message
        ewb.save()
        _write_log(
            "close", request, False,
            invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            error_code="CLOSE_VALIDATION_ERROR", message=error_message,
            request_body={
                "ewaybill_no": ewaybill_no,
                "closure_date": closure_date_raw,
                "remarks": remarks,
            },
        )
        messages.error(request, f"Close failed: {error_message}")
        return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)

    try:
        resp, status = client.close_ewaybill(config, ewaybill_no, data)
        ewb.status = "Closed"
        ewb.response_json = _json_snippet(resp)
        ewb.last_error_code = None
        ewb.last_error_message = None
        ewb.save()
        _write_log(
            "close", request, True, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            status_code=status, message="E-Way Bill closed", credits=_extract_credits(resp),
            request_body=req_body, response_body=resp,
        )
        messages.success(request, f"E-Way Bill {ewaybill_no} closed.")
    except EwayBillError as exc:
        ewb.last_error_code = (str(exc.code) if exc.code else "")[:100] or None
        ewb.last_error_message = exc.message
        ewb.save()
        _log_error("close", request, exc, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no, request_body=req_body)
        messages.error(request, f"Close failed: {exc.message}" + (f" (code {exc.code})" if exc.code else ""))
    return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)


@require_POST
def ewaybill_refresh(request, ewaybill_no):
    ewb = EwayBill.objects.filter(ewaybill_no=ewaybill_no).first()
    if not ewb:
        messages.error(request, f"E-Way Bill {ewaybill_no} not found.")
        return redirect("ewaybill_list")
    config = _get_config()
    req_body = {"ewaybill_no": ewaybill_no}
    try:
        resp, status = client.ewaybill_details(config, ewaybill_no)
        details = resp.get("details") or {}
        nic_status = str(details.get("status") or "").upper()
        status_map = {"ACT": "Generated", "CNL": "Cancelled", "CLS": "Closed", "EXP": "Expired"}
        if nic_status in status_map:
            ewb.status = status_map[nic_status]
        if details.get("validUpto"):
            ewb.valid_upto = str(details.get("validUpto"))
        if details.get("vehicleNo"):
            ewb.vehicle_no = clean_vehicle_no(str(details.get("vehicleNo")))
        if details.get("vehicleType"):
            ewb.vehicle_type = str(details.get("vehicleType"))
        if details.get("transMode"):
            ewb.trans_mode = str(details.get("transMode"))
        ewb.response_json = _json_snippet(resp)
        ewb.save()
        _write_log(
            "refresh", request, True, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no,
            status_code=status, message="E-Way Bill details refreshed", credits=_extract_credits(resp),
            request_body=req_body, response_body=resp,
        )
        messages.success(request, f"E-Way Bill details refreshed from {config.provider or 'API provider'}.")
    except EwayBillError as exc:
        _log_error("refresh", request, exc, invoice_number=ewb.invoice_number, ewaybill_no=ewaybill_no, request_body=req_body)
        messages.error(request, f"Refresh failed: {exc.message}" + (f" (code {exc.code})" if exc.code else ""))
    return redirect("ewaybill_detail", ewaybill_no=ewaybill_no)
