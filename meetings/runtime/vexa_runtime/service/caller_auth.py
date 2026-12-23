"""caller_auth.py — who may drive the runtime's workload and schedule surfaces, and the key its events
are signed with.

The runtime starts containers, Pods and processes with the environment and mount set a caller
names, and fires the HTTP requests a caller schedules. Those are control-plane verbs, so every
route except ``/health`` requires the runtime caller credential: ``RUNTIME_API_TOKEN``, presented as
``Authorization: Bearer <token>``. agent-api and meeting-api hold it; no spawned workload does (the
docker and k8s backends forward an explicit allow-list into workloads, and the process backend
builds each child's environment from scratch — see ``process_backend.child_environment``).

The token is required at boot. A runtime without one refuses to start rather than serving the
workload API open, and a value shorter than :data:`MIN_TOKEN_BYTES` or published in this repository
is refused the same way.

``RUNTIME_CALLBACK_SECRET`` signs every event, and nothing else does. Without it, or with a value
published in this repository, the runtime refuses to start; neither key is read in place of the other.
Earlier releases signed with the caller token: with that value here, every signature is the one they
made. The two may be equal. A short secret only logs a warning, because an installation that brings an
older, shorter value must still start.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from typing import Callable, Mapping, Optional

from fastapi import HTTPException, Request

logger = logging.getLogger("vexa_runtime.caller_auth")

TOKEN_ENV = "RUNTIME_API_TOKEN"
CALLBACK_SECRET_ENV = "RUNTIME_CALLBACK_SECRET"
#: A caller token shorter than this is refused at boot, a callback secret only warned about
#: (32 hex characters = 128 bits).
MIN_TOKEN_BYTES = 32


def _published_values(name: str) -> frozenset[str]:
    """The literals that must never be this key: the ``forbidden_values`` the runtime's
    config.v1 declaration lists for it (the one list; the boot preflight checks the same)."""
    from vexa_runtime.service.declared_settings import declaration

    entry = next(k for k in declaration["keys"] if k["key"] == name)
    return frozenset(entry.get("forbidden_values") or ())


class CallerTokenError(RuntimeError):
    """A key of the runtime is absent or unusable — the runtime must not serve."""


def load_caller_token(env: Optional[Mapping[str, str]] = None) -> str:
    """The configured caller token, or :class:`CallerTokenError` naming what is wrong. Never echoes
    the value."""
    token = _load(TOKEN_ENV, env, "the runtime refuses to serve its workload API without a caller credential. "
                 "Generate one (`openssl rand -hex 32`) and set the same value on the runtime, agent-api and "
                 "meeting-api.")
    if _is_short(token):
        raise CallerTokenError(f"{TOKEN_ENV} must be at least {MIN_TOKEN_BYTES} bytes")
    return token


def load_callback_secret(env: Optional[Mapping[str, str]] = None) -> str:
    """The secret events are signed with, or :class:`CallerTokenError` naming what is wrong. One under
    :data:`MIN_TOKEN_BYTES` logs a warning. Never echoes the value or its length."""
    secret = _load(CALLBACK_SECRET_ENV, env, "the runtime refuses to send events it cannot sign. Set the same value "
                 "on the runtime and meeting-api: on an upgrade the value of RUNTIME_API_TOKEN, on a new install "
                 "one of its own (`openssl rand -hex 32`).")
    if _is_short(secret):
        logger.warning("%s is short: use at least %d bytes (`openssl rand -hex 32`), the same value on the "
                       "runtime and meeting-api", CALLBACK_SECRET_ENV, MIN_TOKEN_BYTES)
    return secret


def _is_short(value: str) -> bool:
    return len(value.encode("utf-8")) < MIN_TOKEN_BYTES


def _load(name: str, env: Optional[Mapping[str, str]], when_missing: str) -> str:
    env = os.environ if env is None else env
    value = (env.get(name) or "").strip()
    if not value:
        raise CallerTokenError(f"{name} is not set — {when_missing}")
    if value in _published_values(name):
        raise CallerTokenError(f"{name} holds a value published in the Vexa repository — generate a real one")
    return value


#: The header a RuntimeEvent callback carries its signature in: ``t=<unix seconds>,v2=<hex>``.
SIGNATURE_HEADER = "X-Runtime-Signature"
_CALLBACK_LABEL = b"vexa-runtime-callback.v2"
#: How far a callback's timestamp may be from the receiver's clock, either way (seconds). A receiver
#: refuses a signature outside it, and one it has already seen inside it.
CALLBACK_SKEW_SEC = 300


def _canonical(event: Mapping[str, object]) -> bytes:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def callback_message(timestamp: int, url: str, event: Mapping[str, object]) -> bytes:
    """What a callback signature covers: the signing time, the URL it is delivered to, and the event."""
    return f"{int(timestamp)}\n{url}\n".encode("utf-8") + _canonical(event)


def sign_callback(secret: str, event: Mapping[str, object], url: str, timestamp: int) -> str:
    """The signature a callback receiver checks: an HMAC over the signing time, the delivery URL and
    the event, keyed from the callback secret (which itself never travels to a callback URL).
    Made at every delivery attempt, so a retry carries a fresh time."""
    key = hmac.new(secret.encode("utf-8"), _CALLBACK_LABEL, hashlib.sha256).digest()
    digest = hmac.new(key, callback_message(timestamp, url, event), hashlib.sha256).hexdigest()
    return f"t={int(timestamp)},v2={digest}"


def bearer_guard(token: str) -> Callable[[Request], None]:
    """A FastAPI dependency admitting only requests that present ``token`` as a bearer credential.
    Compared in constant time; a missing or wrong credential is a 401 that says nothing else."""
    if not token:
        raise CallerTokenError("bearer_guard needs a non-empty caller token")
    expected = token.encode("utf-8")

    def guard(request: Request) -> None:
        header = request.headers.get("authorization") or ""
        scheme, _, presented = header.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(presented.strip().encode("utf-8"), expected):
            raise HTTPException(status_code=401, detail="runtime caller credential required",
                                headers={"WWW-Authenticate": "Bearer"})

    return guard
