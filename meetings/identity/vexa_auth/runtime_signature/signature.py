"""Is this event the Runtime's, sent now, to this address?

`X-Runtime-Signature: t=<unix seconds>,v2=<hex>` is an HMAC over the signing time, the address it is
delivered to and the event (runtime.v1 `CallbackSignature`). Its key is derived from
`RUNTIME_CALLBACK_SECRET`. Earlier releases derived it the same way from `RUNTIME_API_TOKEN`: with that
value here, their signatures and these are the same.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any, Mapping, Optional

HEADER = "X-Runtime-Signature"
#: The setting that holds the secret, on the Runtime and on every service that receives its events.
SECRET_ENV = "RUNTIME_CALLBACK_SECRET"
#: The purpose the key is derived for.
KEY_LABEL = b"vexa-runtime-callback.v2"
#: How far the signing time may be from the receiver's clock, either way (seconds).
SKEW_SEC = 300

#: Why an event is not accepted.
UNSIGNED = "unsigned"
STALE = "stale"

_FORM = re.compile(r"^t=([0-9]{1,12}),v2=([0-9a-f]{64})$")


def sign(secret: str, event: Mapping[str, Any], url: str, timestamp: int) -> str:
    """The header value for one event sent to one address at one time."""
    key = hmac.new(secret.encode("utf-8"), KEY_LABEL, hashlib.sha256).digest()
    digest = hmac.new(key, _message(timestamp, url, event), hashlib.sha256).hexdigest()
    return f"t={int(timestamp)},v2={digest}"


def check(secret: str, event: Any, signature: str, url: str, now: Optional[float] = None) -> Optional[str]:
    """None when the signature is valid for `url` and fresh; otherwise UNSIGNED or STALE. A replay is
    the receiver's to refuse."""
    if not secret or not signature or not isinstance(event, Mapping):
        return UNSIGNED
    form = _FORM.match(str(signature).strip())
    if form is None:
        return UNSIGNED
    timestamp = int(form.group(1))
    if not hmac.compare_digest(sign(secret, event, url, timestamp), form.group(0)):
        return UNSIGNED
    return STALE if abs((time.time() if now is None else now) - timestamp) > SKEW_SEC else None


def verify(secret: str, event: Any, signature: str, url: str, now: Optional[float] = None) -> bool:
    """True when `check` finds nothing wrong."""
    return check(secret, event, signature, url, now) is None


def _message(timestamp: int, url: str, event: Mapping[str, Any]) -> bytes:
    """The signed bytes: the time, the address, then the event as JSON with sorted keys and no spaces."""
    canonical = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"{int(timestamp)}\n{url}\n{canonical}".encode("utf-8")
