"""How a delivery proves who sent it: HMAC-SHA256 over `<timestamp>.<body>` (webhook.v1 SignatureHeaders)."""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Dict, Optional

SIGNATURE_HEADER = "X-Webhook-Signature"
TIMESTAMP_HEADER = "X-Webhook-Timestamp"


def sign_payload(payload_bytes: bytes, secret: str, timestamp: str) -> str:
    """`sha256=<hmac_sha256(secret, "<timestamp>." + payload_bytes)>` — the wire signature."""
    signed_content = f"{timestamp}.".encode() + payload_bytes
    sig = hmac.new(secret.encode(), signed_content, hashlib.sha256).hexdigest()
    return f"sha256={sig}"


def build_headers(
    webhook_secret: Optional[str] = None,
    payload_bytes: Optional[bytes] = None,
    timestamp: Optional[str] = None,
) -> Dict[str, str]:
    """Build the delivery headers (webhook.v1 SignatureHeaders when a secret is set).

    - `Content-Type: application/json` always.
    - With a secret + payload: `Authorization: Bearer <secret>` (for receivers that check no signature),
      `X-Webhook-Signature: sha256=<hmac(ts.payload)>`, `X-Webhook-Timestamp: <ts>`.
    """
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if webhook_secret and webhook_secret.strip():
        secret = webhook_secret.strip()
        headers["Authorization"] = f"Bearer {secret}"
        if payload_bytes is not None:
            ts = timestamp or str(int(time.time()))
            headers[SIGNATURE_HEADER] = sign_payload(payload_bytes, secret, ts)
            headers[TIMESTAMP_HEADER] = ts
    return headers


def verify_signature(payload_bytes: bytes, headers: Dict[str, str], secret: str) -> bool:
    """The symmetric verifier a receiver runs: recompute HMAC over `ts.payload`.

    Returns True iff `X-Webhook-Signature` matches `sha256=<hmac(ts.payload)>` for the
    delivered `X-Webhook-Timestamp` and the shared `secret`. Constant-time compare.
    """
    sig = headers.get(SIGNATURE_HEADER)
    ts = headers.get(TIMESTAMP_HEADER)
    if not sig or not ts:
        return False
    expected = sign_payload(payload_bytes, secret, ts)
    return hmac.compare_digest(sig, expected)
