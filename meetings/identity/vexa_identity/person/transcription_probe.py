"""Judge a person's saved STT endpoint with the SAME oracle the deployment's own backend gets.

The request is the one the check of the settings makes (a real ~1s audio round-trip) and the
classification is the same oracle: 401/403 ``unauthorized``, 402 ``exhausted``, 404
``invalid_endpoint``, a 5xx or a network failure ``unreachable``, anything else ok. It is sent through the
outbound URL guard (``vexa_shared.outbound_url``): every address the host resolves to is checked, the connection is
pinned to a checked address at connect time, and redirects are not followed — so nothing internal is
ever dialled on a person's say-so. Callers get only the kind, the status and a fixed sentence —
never the URL, the token or the exception text.
"""
from __future__ import annotations

import asyncio
import logging

import httpx

from vexa_shared import outbound_url, settings_check

# Mirrors the request/oracle fields of meeting-api's `stt` probe in its config.v1.json (admin-api's
# own declaration has no stt capability); tests/test_transcription_save_probe.py fails if they drift
# apart. The spec's env-key fields are not mirrored: the URL, token and model are the
# person's own, passed in, so this module never names meeting-api's env keys.
STT_PROBE_SPEC = {
    "method": "POST", "path": "/v1/audio/transcriptions",
    "unauthorized_statuses": [401, 403],
    "invalid_statuses": [404], "exhausted_statuses": [402], "payload": "audio",
}
# Mirrors the declaration's `probe.timeout_s` (the same test pins it). It bounds the whole check: the lookup of
# the host, every address tried and the answer's status.
PROBE_TIMEOUT_S = 15.0

# httpx logs every request line (the person's URL) at INFO and httpcore traces at DEBUG; the URL
# must stay out of logs, so those loggers speak only for problems.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

REASONS = {
    "unauthorized": "the endpoint rejected the token (missing or wrong)",
    "exhausted": "the token is valid but the account cannot pay for transcription",
    "invalid_endpoint": "the endpoint path was not found; check the URL",
    "unreachable": "the endpoint could not be reached",
    # `internal_address` is answered with the guard's own sentence (outbound_url.SSRFError), not this table.
}


async def _status(url: str, token: str, resolver=None, model: str = "") -> int:
    """POST the probe audio and return the HTTP status, through the pinned transport, no redirects. The body of
    the answer is not read.
    It asks for the model the person's bots will ask for: a backend that knows only its own model ids
    answers any other with a 404, which reads as a wrong path."""
    content_type, body = settings_check.audio_probe_body(model or STT_PROBE_SPEC.get("payload_model") or "whisper-1")
    headers = {"Content-Type": content_type, settings_check.IDEMPOTENCY_HEADER: settings_check.new_idempotency_key()}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    transport = outbound_url.build_pinned_transport(resolver=resolver)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False, timeout=PROBE_TIMEOUT_S) as client:
        async with client.stream("POST", settings_check.probe_url(url, STT_PROBE_SPEC["path"]),
                                 content=body, headers=headers) as answer:
            return answer.status_code


async def probe_endpoint(url: str, token: str, resolver=None, model: str = "") -> dict:
    """``{"ok": True}`` or ``{"ok": False, "kind", "status"?, "reason"}`` (fixed reason), after
    ``PROBE_TIMEOUT_S`` at the latest.

    Raises ``outbound_url.SSRFError`` when the URL, or any address its host resolves to, is internal: it is
    refused before any connection is made."""
    async def check() -> int:
        await outbound_url.validate_url_async(url, resolver, what="url")
        return await _status(url, (token or "").strip(), resolver, (model or "").strip())

    try:
        status = await asyncio.wait_for(check(), PROBE_TIMEOUT_S)
    except outbound_url.HostUnresolvedError:
        return {"ok": False, "kind": "unreachable", "reason": REASONS["unreachable"]}
    except outbound_url.SSRFError:
        raise
    except Exception:  # noqa: BLE001 — a probe must never throw past here; the text is discarded
        return {"ok": False, "kind": "unreachable", "reason": REASONS["unreachable"]}
    kind = None
    if status in STT_PROBE_SPEC["unauthorized_statuses"]:
        kind = "unauthorized"
    elif status in STT_PROBE_SPEC["exhausted_statuses"]:
        kind = "exhausted"
    elif status in STT_PROBE_SPEC["invalid_statuses"]:
        kind = "invalid_endpoint"
    elif status >= 500:
        kind = "unreachable"
    if kind is None:
        return {"ok": True}
    return {"ok": False, "kind": kind, "status": status, "reason": REASONS[kind]}


def is_config_fault(kind: str) -> bool:
    return kind in settings_check.CONFIG_FAULT_KINDS
