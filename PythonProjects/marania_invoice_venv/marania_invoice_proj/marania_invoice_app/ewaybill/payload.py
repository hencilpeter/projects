"""Build NIC E-Way Bill payload from Marania Invoice data."""
import re
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP


def _dec(value):
    try:
        return Decimal(str(value or 0))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _float(value, places=2):
    return float(round(_dec(value), places))


def extract_pincode(address):
    if not address:
        return ""
    matches = re.findall(r"\b([1-9][0-9]{5})\b", str(address))
    return matches[-1] if matches else ""


def clean_gstin(value):
    return re.sub(r"[^0-9A-Za-z]", "", str(value or "")).upper()


def clean_vehicle_no(value):
    return re.sub(r"[^0-9A-Za-z]", "", str(value or "")).upper()


def _flatten_addr(address, limit=120):
    text = " ".join(str(address or "").replace("\r", " ").replace("\n", " ").split())
    return text[:limit]


def _state_from_gstin(gstin):
    g = clean_gstin(gstin)
    if len(g) >= 2 and g[:2].isdigit():
        return int(g[:2])
    return None


def invoice_pdf_summary(invoice, items, company, party):
    """Compute taxable lines, GST and totals exactly like the Invoice PDF
    (get_invoice_dictonaries): line amount = (qty * price) truncated to 2 decimals,
    CGST/SGST/IGST on subtotal truncated to 2 decimals, grand total half-up rounded."""
    item_amounts = []
    subtotal = Decimal("0.00")
    for item in items:
        try:
            qty = _dec(getattr(item, "item_quantity", 0))
            price = _dec(getattr(item, "item_price", 0))
            amt = (qty * price).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        except Exception:
            amt = Decimal("0.00")
        item_amounts.append(amt)
        subtotal += amt
    subtotal = subtotal.quantize(Decimal("0.01"), rounding=ROUND_DOWN)

    is_within_state = getattr(party, "is_within_state", None) if party else None
    if is_within_state is None:
        is_within_state = _dec(getattr(invoice, "igst_amount", 0)) <= 0

    if company is not None:
        cgst_rate = _dec(getattr(company, "cgst", 0))
        sgst_rate = _dec(getattr(company, "sgst", 0))
        igst_rate = _dec(getattr(company, "igst", 0))
    else:
        cgst_rate = sgst_rate = igst_rate = Decimal("0")

    cgst = sgst = igst = Decimal("0.00")
    if is_within_state:
        cgst = (subtotal * cgst_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        sgst = (subtotal * sgst_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    else:
        igst = (subtotal * igst_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_DOWN)

    total_gst = (cgst + sgst + igst).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    total = (subtotal + total_gst).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    rounded_total = total.quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))
    round_off = (rounded_total - total).quantize(Decimal("0.01"))
    return {
        "item_amounts": item_amounts,
        "subtotal": subtotal,
        "cgst": cgst,
        "sgst": sgst,
        "igst": igst,
        "total_gst": total_gst,
        "total": total,
        "rounded_total": rounded_total,
        "round_off": round_off,
    }


def build_eway_payload(invoice, items, company, party, data, config=None):
    """Return a NIC-style e-way bill payload dict.

    ``data`` contains editable transport inputs from the Generate form.
    Raises ValueError with a user-friendly message if mandatory data is missing.
    """
    errors = []

    from_gstin = clean_gstin(data.get("from_gstin") or getattr(company, "company_gst", "") or "")
    if len(from_gstin) != 15:
        errors.append("Company GSTIN is missing/invalid (configure it in Company Settings).")

    to_gstin_raw = clean_gstin(invoice.customer_gst or (party.gst if party else "") or "")
    to_gstin = to_gstin_raw if to_gstin_raw else "URP"
    if to_gstin != "URP" and len(to_gstin) != 15:
        errors.append("Customer GSTIN format is invalid (15 characters expected, or leave blank for URP).")

    from_pincode = re.sub(r"\D", "", str(data.get("from_pincode") or ""))
    to_pincode = re.sub(r"\D", "", str(data.get("to_pincode") or ""))
    if len(from_pincode) != 6:
        errors.append("From PIN code must be 6 digits.")
    if len(to_pincode) != 6:
        errors.append("To PIN code must be 6 digits.")

    try:
        from_state = int(str(data.get("from_state_code") or "").strip())
    except (TypeError, ValueError):
        from_state = _state_from_gstin(from_gstin)
    try:
        to_state = int(str(data.get("to_state_code") or "").strip())
    except (TypeError, ValueError):
        to_state = _state_from_gstin(to_gstin) if to_gstin != "URP" else from_state
    if not from_state:
        errors.append("From State Code is required (numeric GST state code).")
    if not to_state:
        errors.append("To State Code is required (numeric GST state code).")

    try:
        distance = int(float(str(data.get("distance_km") or "0").strip()))
    except (TypeError, ValueError):
        distance = 0
    if distance <= 0 or distance > 4000:
        errors.append("Transport distance must be between 1 and 4000 km.")

    if not invoice.invoice_date:
        errors.append("Invoice date is missing.")

    if not items:
        errors.append("Invoice has no items to include in the E-Way Bill.")

    if errors:
        raise ValueError(" ".join(errors))

    trans_mode = str(data.get("trans_mode") or "1")
    vehicle_no = clean_vehicle_no(data.get("vehicle_no") or "")
    vehicle_type = str(data.get("vehicle_type") or "R")
    transporter_id = clean_gstin(data.get("transporter_id") or "")
    transporter_name = (data.get("transporter_name") or "").strip()
    qty_unit = (data.get("qty_unit") or getattr(config, "default_qty_unit", None) or "KGS").strip().upper() or "KGS"
    include_items = str(data.get("include_item_list") or "").strip().lower() in ("1", "true", "on", "yes")
    include_qty = str(data.get("include_total_qty") or "").strip().lower() in ("1", "true", "on", "yes")
    include_transporter_name = str(data.get("include_transporter_name") or "").strip().lower() in ("1", "true", "on", "yes")

    pdf_totals = invoice_pdf_summary(invoice, items, company, party)
    intra_state = (from_state == to_state) or (_dec(invoice.igst_amount) <= 0 and (_dec(invoice.cgst_amount) > 0 or _dec(invoice.sgst_amount) > 0))

    item_list = []
    if include_items:
        item_no = 1
        for _idx, item in enumerate(items):
            qty = _float(item.item_quantity, 2)
            taxable_dec = pdf_totals["item_amounts"][_idx] if _idx < len(pdf_totals["item_amounts"]) else Decimal("0.00")
            taxable = float(taxable_dec)
            gst_amt = _float(getattr(item, "item_gst_amount", 0), 2)
            if pdf_totals["subtotal"] > 0 and pdf_totals["total_gst"] > 0 and gst_amt == 0:
                rate = round(float(pdf_totals["total_gst"] / pdf_totals["subtotal"] * Decimal("100")), 2)
            else:
                rate = round((gst_amt / taxable) * 100, 2) if taxable > 0 else 0.0
            hsn_raw = re.sub(r"\D", "", str(item.item_hsn_code or ""))
            hsn_value = int(hsn_raw) if hsn_raw else ""
            description = item.item_description or item.item_spec or getattr(config, "default_item_name", None) or "Goods"
            detail = " ".join(x for x in [item.item_spec, item.item_colour, item.item_mesh_size, item.item_mesh_depth] if x)
            _row = {
                "itemNo": item_no,
                "productName": str(description)[:100],
                "productDesc": str(detail)[:300] if detail else str(description)[:300],
                "hsnCode": hsn_value,
                "taxableAmount": taxable,
                "cgstRate": round(rate / 2, 2) if intra_state else 0,
                "sgstRate": round(rate / 2, 2) if intra_state else 0,
                "igstRate": 0 if intra_state else rate,
                "cessRate": 0,
            }
            if include_qty:
                _row["quantity"] = qty
                _row["qtyUnit"] = qty_unit
            item_list.append(_row)
            item_no += 1
    else:
        # Consolidated view (default): keep item descriptions out; group by HSN code.
        grouped = {}
        for _idx, item in enumerate(items):
            hsn_raw = re.sub(r"\D", "", str(item.item_hsn_code or ""))
            key = hsn_raw
            qty = _float(item.item_quantity, 2)
            taxable_dec = pdf_totals["item_amounts"][_idx] if _idx < len(pdf_totals["item_amounts"]) else Decimal("0.00")
            gst_amt = _float(getattr(item, "item_gst_amount", 0), 2)
            if key not in grouped:
                grouped[key] = {"qty": 0.0, "taxable": Decimal("0.00"), "gst": 0.0}
            grouped[key]["qty"] += qty
            grouped[key]["taxable"] += taxable_dec
            grouped[key]["gst"] += gst_amt
        _total_rate = 0.0
        if pdf_totals["subtotal"] > 0 and pdf_totals["total_gst"] > 0:
            _total_rate = round(float(pdf_totals["total_gst"] / pdf_totals["subtotal"] * Decimal("100")), 2)
        item_no = 1
        for key, g in grouped.items():
            taxable = float(g["taxable"])
            if len(grouped) == 1:
                gst_total = float(pdf_totals["total_gst"])
                rate = _total_rate
            else:
                gst_total = round(g["gst"], 2)
                rate = round((gst_total / taxable) * 100, 2) if taxable > 0 else 0.0
            hsn_value = int(key) if key else ""
            _row = {
                "itemNo": item_no,
                "productName": (getattr(config, "default_item_name", None) or "Goods"),
                "productDesc": "",
                "hsnCode": hsn_value,
                "taxableAmount": taxable,
                "cgstRate": round(rate / 2, 2) if intra_state else 0,
                "sgstRate": round(rate / 2, 2) if intra_state else 0,
                "igstRate": 0 if intra_state else rate,
                "cessRate": 0,
            }
            if include_qty:
                _row["quantity"] = round(g["qty"], 2)
                _row["qtyUnit"] = qty_unit
            item_list.append(_row)
            item_no += 1

    from_addr = _flatten_addr(getattr(company, "company_address", ""))
    to_addr = _flatten_addr(invoice.customer_address or (party.address_bill_to if party else "") or "")
    from_place = (data.get("from_place") or getattr(config, "default_from_place", "") or getattr(company, "company_state", "") or "").strip()
    to_place = (data.get("to_place") or invoice.destination or invoice.ship_to_customer_name or (party.name if party else "") or getattr(config, "default_to_place", "") or "").strip()

    subtotal = float(pdf_totals["subtotal"])
    cgst = float(pdf_totals["cgst"])
    sgst = float(pdf_totals["sgst"])
    igst = float(pdf_totals["igst"])
    gross = float(pdf_totals["rounded_total"])

    # NIC requires both Bill-To/Ship-To state codes:
    # actFromStateCode = Bill From (supplier GSTIN state), fromStateCode = Dispatch From
    # actToStateCode   = Bill To   (recipient GSTIN state), toStateCode = Ship To
    act_from_state = _state_from_gstin(from_gstin) or from_state
    act_to_state = (_state_from_gstin(to_gstin) if to_gstin != "URP" else None) or to_state

    supply_type = str(getattr(config, "supply_type", "O") or "O").strip() or "O"
    try:
        sub_supply_type = int(getattr(config, "sub_supply_type", 1) or 1)
    except (TypeError, ValueError):
        sub_supply_type = 1
    doc_type = str(getattr(config, "doc_type", "INV") or "INV").strip() or "INV"
    try:
        transaction_type = int(getattr(config, "transaction_type", 1) or 1)
    except (TypeError, ValueError):
        transaction_type = 1

    payload = {
        "supplyType": supply_type,
        "subSupplyType": sub_supply_type,
        "docType": doc_type,
        "docNo": str(invoice.invoice_number),
        "docDate": invoice.invoice_date.strftime("%d/%m/%Y"),
        "fromGstin": from_gstin,
        "fromTrdName": (getattr(company, "company_title", "") or "")[:100],
        "fromAddr1": from_addr,
        "fromAddr2": "",
        "fromPlace": from_place[:50],
        "fromPincode": int(from_pincode),
        "fromStateCode": from_state,
        "actFromStateCode": act_from_state,
        "toGstin": to_gstin,
        "toTrdName": (invoice.customer_name or (party.name if party else "") or "")[:100],
        "toAddr1": to_addr,
        "toAddr2": "",
        "toPlace": to_place[:50],
        "toPincode": int(to_pincode),
        "toStateCode": to_state,
        "actToStateCode": act_to_state,
        "transactionType": transaction_type,
        "transMode": trans_mode,
        "transDistance": distance,
        "vehicleNo": vehicle_no,
        "vehicleType": vehicle_type,
        "transporterId": transporter_id,
        "transporterName": transporter_name[:100],
        "totalValue": subtotal,
        "cgstValue": cgst,
        "sgstValue": sgst,
        "igstValue": igst,
        "cessValue": 0,
        "totInvValue": gross,
        "itemList": item_list,
    }
    if not include_transporter_name:
        payload.pop("transporterName", None)
    # NIC expects vehicleNo/transporter fields only when relevant; blank strings are acceptable for validate
    return payload


def default_form_values(invoice, company, party, config):
    """Compute sensible defaults for the Generate E-Way Bill form."""
    from_pin = ""
    if invoice and getattr(invoice, "from_pincode", ""):
        from_pin = invoice.from_pincode
    if not from_pin and company:
        from_pin = getattr(company, "company_pincode", "") or extract_pincode(getattr(company, "company_address", ""))
    to_pin = ""
    if invoice and getattr(invoice, "to_pincode", ""):
        to_pin = invoice.to_pincode
    if not to_pin and party:
        to_pin = getattr(party, "pincode", "") or extract_pincode(getattr(party, "address_bill_to", ""))
    if not to_pin and invoice:
        to_pin = extract_pincode(invoice.customer_address)

    from_state = ""
    if company:
        from_state = getattr(company, "company_state_code", "") or ""
    if not from_state and company:
        sc = _state_from_gstin(getattr(company, "company_gst", ""))
        from_state = sc or ""
    to_state = _state_from_gstin(invoice.customer_gst if invoice else "") or from_state

    return {
        "from_gstin": getattr(company, "company_gst", "") or "",
        "from_pincode": from_pin or "",
        "from_state_code": from_state or "",
        "from_place": getattr(config, "default_from_place", "") or getattr(company, "company_state", "") or "",
        "to_pincode": to_pin or "",
        "to_state_code": to_state or "",
        "to_place": ((invoice.destination if invoice else "")
                     or (invoice.ship_to_customer_name if invoice else "")
                     or getattr(config, "default_to_place", "") or ""),
        "distance_km": (getattr(invoice, "transport_distance_km", 0)
                        or getattr(party, "distance_km", 0)
                        or getattr(config, "default_distance_km", 0) or 0),
        "trans_mode": getattr(invoice, "transport_mode", "") or getattr(config, "default_transport_mode", "1") or "1",
        "vehicle_no": getattr(invoice, "vehicle_name_number", "") or getattr(config, "default_vehicle_no", "") or "",
        "vehicle_type": getattr(invoice, "vehicle_type", "") or getattr(config, "default_vehicle_type", "R") or "R",
        "transporter_id": getattr(invoice, "transporter_gst", "") or getattr(config, "default_transporter_id", "") or "",
        "transporter_name": getattr(invoice, "dispatched_through", "") or getattr(config, "default_transporter_name", "") or "",
        "qty_unit": getattr(config, "default_qty_unit", "KGS") or "KGS",
        "include_item_list": bool(getattr(config, "default_include_item_list", False)),
        "include_total_qty": False,
        "include_transporter_name": not (
            bool(getattr(invoice, "company_transportation_id", None))
            and not getattr(invoice, "main_transportation_id", None)
            and not getattr(invoice, "local_transportation_id", None)
        ),
    }
