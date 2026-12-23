"""The signed-hot.v1 envelope: ``{"payload": <JSON text>, "key_id", "signature"}``. The Ed25519
signature is over ``<schema>\\n<payload>``, so a file signed as one schema is never accepted as another."""
from __future__ import annotations

import base64
import hashlib
import json

from vexa_meeting_api.bots.hot.signed import errors
from vexa_meeting_api.bots.hot.signed.errors import Refused

MAX_BYTES = 2_000_000
MAX_REV = 2**53 - 1             # what a JavaScript reader holds exactly


def open_signed(raw: bytes, keys: dict, schema: str) -> dict:
    """The payload of an envelope whose signature one of ``keys`` made for ``schema``. Raises otherwise."""
    return opened(raw, keys, schema)[1]


def opened(raw: bytes, keys: dict, schema: str) -> tuple[str, dict]:
    """(SHA-256 of the signed bytes, the payload). The payload is parsed only after the signature holds;
    it must carry that same ``schema`` and a whole-number ``rev`` from 0 to MAX_REV."""
    if len(raw) > MAX_BYTES:
        raise Refused(errors.TOO_LARGE, f"{len(raw)} bytes")
    envelope = _json(raw.decode("utf-8"))       # bytes would also be read as UTF-16, or with a BOM
    key = keys.get(envelope["key_id"])
    if key is None:
        raise Refused(errors.NOT_A_TRUSTED_KEY, repr(envelope["key_id"]))
    payload = envelope["payload"]
    signed = f"{schema}\n{payload}".encode()
    key.verify(base64.b64decode(envelope["signature"], validate=True), signed)
    doc = _json(payload)
    if not isinstance(doc, dict) or doc.get("schema") != schema:
        raise Refused(errors.ANOTHER_SCHEMA, f"not a {schema} document")
    if not isinstance(doc.get("rev"), int) or isinstance(doc["rev"], bool) or not 0 <= doc["rev"] <= MAX_REV:
        raise Refused(errors.NOT_A_REVISION, repr(doc.get("rev")))
    return hashlib.sha256(signed).hexdigest(), doc


def _json(text: str):
    """RFC 8259 JSON: NaN and the infinities, which Python would take, are refused."""
    def no_number(name: str):
        raise Refused(errors.NOT_JSON, name)

    return json.loads(text, parse_constant=no_number)
