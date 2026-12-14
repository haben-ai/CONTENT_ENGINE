"""Encryption of stored platform tokens and signing of OAuth state values."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _fernet() -> Fernet:
    key = hashlib.sha256(get_settings().secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:  # secret_key changed since the token was stored
        raise ValueError("Stored token cannot be decrypted; reconnect the account.") from exc


def sign_state(ttl_seconds: int = 900) -> str:
    """Create a self-verifying OAuth state value (nonce.expiry.signature)."""
    nonce = secrets.token_urlsafe(16)
    expiry = str(int(time.time()) + ttl_seconds)
    sig = _sig(f"{nonce}.{expiry}")
    return f"{nonce}.{expiry}.{sig}"


def verify_state(state: str) -> bool:
    try:
        nonce, expiry, sig = state.split(".")
    except ValueError:
        return False
    if not hmac.compare_digest(sig, _sig(f"{nonce}.{expiry}")):
        return False
    return int(expiry) >= int(time.time())


def _sig(msg: str) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()[:32]
