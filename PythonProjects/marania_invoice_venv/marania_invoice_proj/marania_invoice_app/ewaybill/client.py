"""Thin server-side client for gstinapi.in E-Way Bill APIs."""
import json
import os
import time
import urllib.error
import urllib.request

from .crypto import decrypt_secret

BASE_URL = os.environ.get("GSTINAPI_BASE_URL", "https://www.gstinapi.in").rstrip("/")

SENSITIVE_KEYS = {
    "password", "gstin_username", "api_key", "api-key", "x-api-key",
    "portal_password", "portal_username",
}


class EwayBillError(Exception):
    def __init__(self, message, code="", status_code=None, response=None, credits=None):
        super().__init__(message)
        self.message = str(message or "E-Way Bill request failed")
        self.code = str(code or "")
        self.status_code = status_code
        self.response = response
        self.credits = credits


def redact(data):
    """Return a copy with credentials removed for logs/audit records."""
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            if str(k).lower() in SENSITIVE_KEYS:
                out[k] = "***"
            else:
                out[k] = redact(v)
        return out
    if isinstance(data, list):
        return [redact(x) for x in data]
    return data


def get_api_key(config):
    env_key = (os.environ.get("EWAYBILL_API_KEY") or os.environ.get("GSTINAPI_API_KEY") or "").strip()
    if env_key:
        return env_key
    if config and config.api_key_enc:
        return decrypt_secret(config.api_key_enc).strip()
    return ""


def portal_credentials(config):
    gstin = (config.gstin or "").strip().upper() if config else ""
    username = decrypt_secret(config.portal_username_enc) if config else ""
    password = decrypt_secret(config.portal_password_enc) if config else ""
    return gstin, username, password


def auth_body(config):
    gstin, username, password = portal_credentials(config)
    return {
        "gstin": gstin,
        "gstin_username": username,
        "password": password,
        "test_mode": bool(config.test_mode) if config else True,
    }


def _endpoint(config, attr, default):
    value = getattr(config, attr, None) or default
    return str(value).strip()


def endpoint_url(config, attr, default):
    base = (getattr(config, "api_base_url", "") or os.environ.get("EWAYBILL_BASE_URL") or os.environ.get("GSTINAPI_BASE_URL") or BASE_URL).rstrip("/")
    path = _endpoint(config, attr, default)
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return base + "/" + path.lstrip("/")


def _parse_json(raw):
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        try:
            return {"raw": raw[:1000].decode("utf-8", errors="replace")}
        except Exception:
            return {"raw": str(raw[:200])}


def post_json(config, path, body, timeout=45):
    """POST JSON to gstinapi.in. Returns (data_dict, http_status).

    Raises EwayBillError for network/HTTP/provider errors (``success: false``).
    Retries only on network issues / HTTP 429/502/503.
    """
    api_key = get_api_key(config)
    if not api_key:
        raise EwayBillError(
            "API key is not configured. Add it in E-Way Bill Settings "
            "or set the API key environment variable.",
            "NO_API_KEY",
        )

    base = (getattr(config, "api_base_url", "") or os.environ.get("EWAYBILL_BASE_URL") or os.environ.get("GSTINAPI_BASE_URL") or BASE_URL).rstrip("/")
    if str(path).startswith("http://") or str(path).startswith("https://"):
        url = str(path)
    else:
        path = "/" + str(path).lstrip("/")
        url = base + path
    payload = json.dumps(body).encode("utf-8")
    header_name = getattr(config, "api_key_header", None) or "x-api-key"
    headers = {
        header_name: api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    status = None
    data = {}
    last_network_error = None

    for attempt in range(3):
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                raw = resp.read()
                data = _parse_json(raw)
                break
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read() if hasattr(exc, "read") else b""
            data = _parse_json(raw)
            if status in (429, 502, 503) and attempt < 2:
                time.sleep(1 + attempt)
                continue
            break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_network_error = exc
            if attempt < 2:
                time.sleep(1 + attempt)
                continue
            raise EwayBillError(f"Network error contacting API provider: {exc}", "NETWORK_ERROR")

    if not isinstance(data, dict):
        data = {"raw": data}

    if data.get("success") is False:
        code = data.get("error_code") or data.get("code") or f"HTTP_{status}"
        msg = data.get("error") or data.get("message") or "API provider rejected the request"
        raise EwayBillError(msg, code, status, data, data.get("credits_remaining"))

    if status is not None and status >= 400:
        msg = data.get("error") or data.get("message") or f"API provider returned HTTP {status}"
        raise EwayBillError(msg, data.get("error_code") or f"HTTP_{status}", status, data, data.get("credits_remaining"))

    if last_network_error and not data:
        raise EwayBillError(f"Network error contacting API provider: {last_network_error}", "NETWORK_ERROR")

    return data, status


# ---------- Endpoint helpers ----------

def test_credentials(config):
    gstin, username, password = portal_credentials(config)
    return post_json(config, _endpoint(config, "endpoint_credentials_test", "/v1/ewaybill/credentials/test"), {
        "gstin": gstin, "gstin_username": username, "password": password,
    })


def validate_payload(config, payload):
    return post_json(config, _endpoint(config, "endpoint_validate", "/v1/ewaybill/validate"), {"payload": payload})


def generate_ewaybill(config, payload):
    body = auth_body(config)
    body["payload"] = payload
    return post_json(config, _endpoint(config, "endpoint_generate", "/v1/ewaybill"), body)


def lookup_ewaybill(config, doc_type, doc_no):
    body = auth_body(config)
    body.update({"doc_type": doc_type, "doc_no": doc_no})
    return post_json(config, _endpoint(config, "endpoint_lookup", "/v1/ewaybill/lookup"), body)


def ewaybill_details(config, ewaybill_no):
    body = auth_body(config)
    body["ewaybill_no"] = ewaybill_no
    return post_json(config, _endpoint(config, "endpoint_details", "/v1/ewaybill/details"), body)


def ewaybill_pdf(config, ewaybill_no, print_type="detailed"):
    body = auth_body(config)
    body.update({
        "ewaybill_no": ewaybill_no,
        "print_type": print_type if print_type in ("detailed", "regular") else "detailed",
        "format": "base64",
    })
    return post_json(config, _endpoint(config, "endpoint_pdf", "/v1/ewaybill/pdf"), body)


def update_vehicle(config, ewaybill_no, data):
    body = auth_body(config)
    body["ewaybill_no"] = ewaybill_no
    body.update(data)
    return post_json(config, _endpoint(config, "endpoint_update_vehicle", "/v1/ewaybill/update-vehicle"), body)


def cancel_ewaybill(config, ewaybill_no, data):
    body = auth_body(config)
    body["ewaybill_no"] = ewaybill_no
    body.update(data)
    return post_json(config, _endpoint(config, "endpoint_cancel", "/v1/ewaybill/cancel"), body)


def close_ewaybill(config, ewaybill_no, data):
    body = auth_body(config)
    body["ewaybill_no"] = ewaybill_no
    body.update(data)
    return post_json(config, _endpoint(config, "endpoint_close", "/v1/ewaybill/close"), body)


def extend_validity(config, ewaybill_no, data):
    body = auth_body(config)
    body["ewaybill_no"] = ewaybill_no
    body.update(data)
    return post_json(config, _endpoint(config, "endpoint_extend_validity", "/v1/ewaybill/extend-validity"), body)
