"""Judge a person's SAVED STT endpoint before a spawn uses it (``VEXA_CHECK_SAVED_STT``).

The question is the one the deployment's own backend is asked (the declared
``stt`` probe — a ~1 s audio POST, 401/403 ``unauthorized``, 402 ``exhausted``, 404
``invalid_endpoint``, a network failure or a 5xx ``unreachable``, anything else ok), sent through the outbound
URL guard: every address the host resolves to is checked, the connection is pinned to a checked
address, redirects are not followed. A host that does not resolve is ``unreachable``; any other guard
refusal is ``internal_address``. Callers get ``{ok, kind, status}`` only — never the URL, the token
or exception text. Verdicts are cached under a hash of (url, token, model): ok/unreachable for the declared
``ttl_s``, a fault for 60 s so an endpoint fixed at the provider heals quickly.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from typing import Dict, Optional, Tuple

import httpx

from vexa_meeting_api.machinery.infra.declared_settings import START_REFUSING_KINDS, declaration
from vexa_meeting_api.machinery.infra.env_flags import env_flag
from vexa_shared import outbound_url
from vexa_shared.settings_check import IDEMPOTENCY_HEADER, audio_probe_body, new_idempotency_key, probe_url

FAULT_KINDS = START_REFUSING_KINDS | {"internal_address"}
DEFAULT_MODEL = "whisper-1"     # what the bot sends when the person saved none
FAULT_TTL_S = 60.0
_CACHE_MAX = 4096  # the oldest verdict goes first
_MAX_TIMEOUT_S = 10.0  # bot-context, asked twice, 10 s + this + the spawn stays under the gateway's 30 s hop

REASONS = {
    "unauthorized": "the endpoint rejected the token (missing or wrong)",
    "exhausted": "the token is valid but the account cannot pay for transcription",
    "invalid_endpoint": "the endpoint path was not found; check the URL",
    "internal_address": "the endpoint resolves to an internal or private address",
    "unreachable": "the endpoint could not be reached",
}

# httpx logs the request line (the person's URL) at INFO; keep it out of logs.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

resolver = None  # DNS seam (tests); None = the system resolver
_now = time.monotonic  # clock seam (tests)
_cache: Dict[str, Tuple[float, float, dict]] = {}  # key-hash -> (at, ttl, verdict)


def enabled() -> bool:
    return env_flag("VEXA_CHECK_SAVED_STT", default=False)


def _spec() -> Tuple[dict, float, float]:
    probe = declaration["capabilities"]["stt"]["probe"]
    return probe["http"], min(float(probe.get("timeout_s", 15)), _MAX_TIMEOUT_S), float(probe.get("ttl_s", 900))


async def _status(url: str, token: str, model: str, path: str, timeout: float) -> int:
    """The status the endpoint answers to a second of audio. The body of the answer is not read."""
    await outbound_url.validate_url_async(url, resolver, what="url")
    content_type, body = audio_probe_body(model)
    headers = {"Content-Type": content_type, IDEMPOTENCY_HEADER: new_idempotency_key()}
    if (token or "").strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    transport = outbound_url.build_pinned_transport(resolver=resolver)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False, timeout=timeout) as client:
        async with client.stream("POST", probe_url(url, path), content=body, headers=headers) as answer:
            return answer.status_code


async def probe_endpoint(url: str, token: str, model: str = DEFAULT_MODEL) -> dict:
    """``{"ok", "kind", "status"}``, never raises. The whole check, the lookup of the host included, has the
    timeout of ``_spec``."""
    http, timeout, _ = _spec()
    try:
        status = await asyncio.wait_for(_status(url, token, model, http["path"], timeout), timeout)
    except outbound_url.HostUnresolvedError:
        return {"ok": False, "kind": "unreachable", "status": None}
    except outbound_url.SSRFError:
        return {"ok": False, "kind": "internal_address", "status": None}
    except Exception:  # noqa: BLE001 — the text may carry the URL; discarded
        return {"ok": False, "kind": "unreachable", "status": None}
    for kind, key in (("unauthorized", "unauthorized_statuses"), ("exhausted", "exhausted_statuses"),
                      ("invalid_endpoint", "invalid_statuses")):
        if status in http.get(key, ()):
            return {"ok": False, "kind": kind, "status": status}
    if status >= 500:
        return {"ok": False, "kind": "unreachable", "status": status}
    return {"ok": True, "kind": None, "status": status}


_probe = probe_endpoint  # the one function that dials; doubles/pytest_fixtures.py stubs it


def _key(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def reset_cache() -> None:
    _cache.clear()


async def verdict(url: str, token: str, model: Optional[str] = None) -> dict:
    """The cached verdict for the saved endpoint, asked at most once per TTL. ``model`` is the saved one: an
    endpoint may serve no other."""
    model = (model or "").strip() or DEFAULT_MODEL
    key = _key(url, token or "", model)
    hit = _cache.get(key)
    if hit is not None and _now() - hit[0] < hit[1]:
        return hit[2]
    result = await _probe(url, token or "", model)
    _, _, ok_ttl = _spec()
    ttl = FAULT_TTL_S if result.get("kind") in FAULT_KINDS else ok_ttl
    if len(_cache) >= _CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (_now(), ttl, {"ok": bool(result.get("ok")), "kind": result.get("kind"),
                                 "status": result.get("status")})
    return _cache[key][2]


def reason(kind: Optional[str]) -> str:
    return REASONS.get(kind or "", "the endpoint failed its check")
