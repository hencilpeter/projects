# E-Way Bill Module (gstinapi.in)

Separate module for generating and managing E-Way Bills (and downloading the
gstinapi.in E-Way Bill PDF) from Marania invoices.

## URLs (mounted under `/invoice/`)

| URL | Purpose |
|---|---|
| `/invoice/eway-bills/` | List generated E-Way Bills, open generation for an invoice |
| `/invoice/eway-bills/settings/` | API key, portal API credentials, test/live mode, defaults |
| `/invoice/eway-bills/generate/<invoice_number>/` | Prepare/validate/generate E-Way Bill |
| `/invoice/eway-bills/<ewaybill_no>/` | Details, logs, payload/response, actions |
| `/invoice/eway-bills/<ewaybill_no>/pdf/` | Download PDF (`detailed` / `regular`) |
| `/invoice/eway-bills/<ewaybill_no>/update-vehicle/` | Update vehicle / Part-B |
| `/invoice/eway-bills/<ewaybill_no>/cancel/` | Cancel E-Way Bill |
| `/invoice/eway-bills/<ewaybill_no>/close/` | Close E-Way Bill |
| `/invoice/eway-bills/<ewaybill_no>/refresh/` | Refresh details from portal |

## Credentials & configuration

Configure in **E-Way Bills → E-Way Bill Settings**:

- **Filing GSTIN** — company GSTIN with E-Way Bill portal API access.
- **Portal API username/password** — created on ewaybillgst.gov.in under
  *Registration → For GSP*. Not the normal portal login.
- **gstinapi.in API key** — sent as `x-api-key`.

Secrets are encrypted (`cryptography.Fernet`) before storage. Recommended
environment variables:

```bash
EWAYBILL_ENCRYPTION_KEY=<urlsafe-base64-32-byte-fernet-key>
GSTINAPI_API_KEY=gak_...            # optional; overrides saved API key
GSTINAPI_BASE_URL=https://www.gstinapi.in  # optional
```

If `EWAYBILL_ENCRYPTION_KEY` is not set, a key is derived from Django's
`SECRET_KEY` (development fallback — set an explicit key in production).

## Workflow

1. Save settings, keep **Test mode** ON, click **Save & Test Portal Credentials**.
2. Open an invoice → **Generate E-Way Bill** page → **Validate Payload** (free).
3. **Generate E-Way Bill** (costs 3 credits on success in live mode).
4. Download PDF (`detailed` or `regular`) from the details page.
5. Add/update vehicle (Part-B), extend/refresh, close after movement, or cancel.

Every API call is recorded in `EwayBillLog` with credentials redacted.
