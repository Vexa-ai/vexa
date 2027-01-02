"""hook_specs.py · the two generic hook schemes' specs, checked (credential-broker.v1 `HookCreateRequest`; a Connection's `hook` block).

A hook's scheme is a mechanism, and its header and field names are data on the hook (its `spec`), never code:

* `hmac`: the sender signs the body with the hook's secret. spec {format, signature_header, timestamp_header?, id_field}.
  format `t-v1`: the signature header is `t=<unix>,v1=<hex>[,v1=<hex>...]`, each v1 = HMAC-SHA256(secret, "<t>." + body).
  format `sha256-ts`: the signature header is `sha256=<hex>` = HMAC-SHA256(secret, "<timestamp header>." + body); the timestamp header is required.
  Either way the timestamp is within 300 s of the broker's clock. The event id is the body's `id_field` (a dotted path to a string).
* `token`: a sender that pings with no body echoes the hook's own token in `token_header`. spec {token_header, id_headers, keep_headers}.

Hooks stored before this with the words `stripe` and `vexa` keep their row as it is and read as `hmac` plus the spec their word meant
(LEGACY, read_as): nothing is rewritten, so the broker before this one still reads every such row after a rollback."""
from __future__ import annotations

import re

_HEADER = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FIELD = re.compile(r"^[A-Za-z0-9_]{1,64}(\.[A-Za-z0-9_]{1,64}){0,7}$")
TOKEN_SPEC_MAX_HEADERS = 8              # headers kept of an event, beside those that make its id
FORMATS = ("t-v1", "sha256-ts")
SCHEMES = ("hmac", "token")

def token_spec(spec) -> dict:
    """The `token` scheme's spec, checked: `token_header` (one header), `id_headers` (1-4 headers whose values, joined by ':', are the
    event id: the redelivery key) and `keep_headers` (0-8 headers kept as the event). Lower-case header names only; anything else
    refuses the hook at creation."""
    if not isinstance(spec, dict) or set(spec) != {"token_header", "id_headers", "keep_headers"}:
        raise ValueError("spec needs exactly token_header, id_headers and keep_headers")
    token, ids, keep = spec["token_header"], spec["id_headers"], spec["keep_headers"]
    if not isinstance(token, str) or not _HEADER.fullmatch(token):
        raise ValueError("token_header is one lower-case header name")
    for name, names, lo, hi in (("id_headers", ids, 1, 4), ("keep_headers", keep, 0, TOKEN_SPEC_MAX_HEADERS)):
        if (not isinstance(names, list) or not lo <= len(names) <= hi or len(set(names)) != len(names)
                or not all(isinstance(h, str) and _HEADER.fullmatch(h) for h in names)):
            raise ValueError(f"{name} is {lo}-{hi} distinct lower-case header names")
    if token in ids or token in keep:
        raise ValueError("the token header is never kept or part of the id")
    return {"token_header": token, "id_headers": list(ids), "keep_headers": list(keep)}


def hmac_spec(spec) -> dict:
    """The `hmac` scheme's spec, checked: {format, signature_header, timestamp_header?, id_field}."""
    if (not isinstance(spec, dict) or not {"format", "signature_header", "id_field"} <= set(spec)
            or not set(spec) <= {"format", "signature_header", "timestamp_header", "id_field"}):
        raise ValueError("spec needs format, signature_header and id_field (and timestamp_header for sha256-ts)")
    fmt, sig, ts, idf = spec["format"], spec["signature_header"], spec.get("timestamp_header"), spec["id_field"]
    if fmt not in FORMATS:
        raise ValueError("format is " + " or ".join(FORMATS))
    if not isinstance(sig, str) or not _HEADER.fullmatch(sig):
        raise ValueError("signature_header is one lower-case header name")
    if (fmt == "sha256-ts") != (ts is not None):
        raise ValueError("timestamp_header goes with format sha256-ts, and only with it")
    if ts is not None and (not isinstance(ts, str) or not _HEADER.fullmatch(ts) or ts == sig):
        raise ValueError("timestamp_header is another lower-case header name")
    if not isinstance(idf, str) or not _FIELD.fullmatch(idf):
        raise ValueError("id_field is a dotted path of the event body")
    out = {"format": fmt, "signature_header": sig, "id_field": idf}
    if ts is not None:
        out["timestamp_header"] = ts
    return out


def check(scheme, spec) -> dict:
    """The spec of a new hook of this scheme, checked; ValueError naming what is wrong."""
    if scheme == "hmac":
        return hmac_spec(spec)
    if scheme == "token":
        return token_spec(spec)
    raise ValueError("scheme is hmac or token")



#: the words hooks were stored with before the generic schemes, and the hmac spec each meant (read only: rows are never rewritten)
LEGACY = {
    "stripe": {"format": "t-v1", "signature_header": "stripe-signature", "id_field": "id"},
    "vexa": {"format": "sha256-ts", "signature_header": "x-webhook-signature", "timestamp_header": "x-webhook-timestamp", "id_field": "event_id"},
}


def read_as(scheme: str, spec):
    """(scheme, spec) a stored hook is checked with: a row stored as `stripe` or `vexa` reads as `hmac` with its word's spec;
    any other row as stored"""
    if scheme in LEGACY:
        return "hmac", hmac_spec(LEGACY[scheme])
    return scheme, spec
