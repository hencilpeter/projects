"""Encryption helpers for storing E-Way Bill portal credentials.

Use the ``EWAYBILL_ENCRYPTION_KEY`` environment variable (a urlsafe base64
Fernet key) in production. When it is not set, a key is derived from Django's
SECRET_KEY so development still works, but rotating/setting an explicit env
key is strongly recommended.
"""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _get_key():
    raw = os.environ.get("EWAYBILL_ENCRYPTION_KEY") or getattr(settings, "EWAYBILL_ENCRYPTION_KEY", "")
    if raw:
        raw_bytes = raw.encode() if isinstance(raw, str) else raw
        try:
            Fernet(raw_bytes)
            return raw_bytes
        except Exception:
            return base64.urlsafe_b64encode(hashlib.sha256(raw_bytes).digest())
    seed = f"{getattr(settings, 'SECRET_KEY', 'marania')}|ewaybill".encode()
    return base64.urlsafe_b64encode(hashlib.sha256(seed).digest())


def encrypt_secret(value):
    if not value:
        return ""
    try:
        return Fernet(_get_key()).encrypt(str(value).encode()).decode()
    except Exception:
        return ""


def decrypt_secret(value):
    if not value:
        return ""
    try:
        return Fernet(_get_key()).decrypt(str(value).encode()).decode()
    except (InvalidToken, Exception):
        return ""
