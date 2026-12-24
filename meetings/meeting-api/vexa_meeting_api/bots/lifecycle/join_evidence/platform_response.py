"""What the meeting platform answered a refused join, kept without any of its free text.

Stored: a call name, an HTTP status, known codes, known refusal sentences, and keyed digests
that group identical answers. Anything else the producer sent is dropped.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from typing import Any, Dict, Mapping, Optional

VEXA_EVIDENCE_DIGEST_KEY = "VEXA_EVIDENCE_DIGEST_KEY"

#: The most codes kept from one answer.
PLATFORM_CODES_MAX = 20
#: The only words kept from an answer: gRPC's status names and google.rpc's detail types. A pattern would let
#: names and tokens through as codes, so a new word is added here by hand, never learned from an answer.
KNOWN_PLATFORM_CODES = frozenset({
    "OK", "CANCELLED", "UNKNOWN", "INVALID_ARGUMENT", "DEADLINE_EXCEEDED", "NOT_FOUND", "ALREADY_EXISTS",
    "PERMISSION_DENIED", "RESOURCE_EXHAUSTED", "FAILED_PRECONDITION", "ABORTED", "OUT_OF_RANGE",
    "UNIMPLEMENTED", "INTERNAL", "UNAVAILABLE", "DATA_LOSS", "UNAUTHENTICATED",
    "ErrorInfo", "BadRequest", "PreconditionFailure", "QuotaFailure", "RetryInfo", "ResourceInfo",
    "DebugInfo", "Help", "LocalizedMessage", "RequestInfo",
})
#: Refusal sentences a platform shows, stored as they are when the page shows only these.
KNOWN_REFUSAL_TEXT = frozenset({
    "You can't join this video call",
    "You can\u2019t join this video call",
    "No one can join a meeting unless invited or admitted by the host",
    "Returning to home screen",
})

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
# An integer is kept only as the first element of the answer ([[7,… or [7,…) or under a known code key.
_JSPB_STATUS = re.compile(r"^\s*\[+\s*(\d{1,2})\s*,")
_KEYED_INT = re.compile(r"\"(?:code|errorCode|error_code|status|statusCode)\"\s*:\s*(\d{1,5})\b")


def clean_platform_response(raw: Any) -> Optional[Dict[str, Any]]:
    """The stored `platform_response`: `call`, `status`, `codes`, `body_digest`, and `page_text`
    (known refusal sentences only) or `page_text_digest`."""
    if not isinstance(raw, Mapping):
        return None
    out: Dict[str, Any] = {}
    call = raw.get("call")
    if isinstance(call, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,119}", call):
        out["call"] = call
    status = raw.get("status")
    if isinstance(status, int) and not isinstance(status, bool) and 100 <= status <= 599:
        out["status"] = status
    body = raw.get("body")
    if isinstance(body, str) and body.strip():
        codes = platform_codes(body)
        if codes:
            out["codes"] = codes
        d = _digest(body)
        if d:
            out["body_digest"] = d
    # Whether the refusal came before or after the join button, and which button it was.
    if raw.get("refused_at") in ("before_cta", "after_cta"):
        out["refused_at"] = raw["refused_at"]
    if raw.get("cta") in ("ask_to_join", "join_now", "switch_here", "other", "none"):
        out["cta"] = raw["cta"]
    page = raw.get("page_text")
    if isinstance(page, str) and page.strip():
        lines = _lines(page)
        if lines and all(ln in KNOWN_REFUSAL_TEXT for ln in lines):
            out["page_text"] = "\n".join(lines)
        else:
            d = _digest(page.strip())
            if d:
                out["page_text_digest"] = d
    return out or None


def platform_codes(text: Any) -> list:
    """The known codes in an answer, in order of first appearance, at most `PLATFORM_CODES_MAX`."""
    if not isinstance(text, str):
        return []
    found: list = []
    m = _JSPB_STATUS.match(text)
    if m:
        found.append(int(m.group(1)))
    for k in _KEYED_INT.finditer(text):
        if int(k.group(1)) not in found:
            found.append(int(k.group(1)))
    for w in _WORD.finditer(text):
        word = w.group(0)
        if word not in KNOWN_PLATFORM_CODES:
            tail = word.rsplit(".", 1)[-1]
            word = tail if tail in KNOWN_PLATFORM_CODES else None
        if word and word not in found:
            found.append(word)
        if len(found) >= PLATFORM_CODES_MAX:
            break
    return found[:PLATFORM_CODES_MAX]


def _lines(text: str) -> list:
    """The lines of a page that hold text."""
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _digest(text: str) -> Optional[str]:
    """HMAC-SHA256 under `VEXA_EVIDENCE_DIGEST_KEY`, 16 hex characters. No key, no digest:
    an unkeyed hash could be matched against a dictionary."""
    key = (os.getenv(VEXA_EVIDENCE_DIGEST_KEY) or "").encode()
    if not key:
        return None
    return hmac.new(key, text.encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:16]
