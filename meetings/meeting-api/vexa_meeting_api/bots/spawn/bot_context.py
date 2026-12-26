"""What identity says about the caller's bots: one lookup per start, read by every step that needs it.

Best effort: identity unreachable, an answer other than 200 or an unset ``ADMIN_API_URL`` gives ``{}``,
and each reader falls to its own default. A failed lookup never stops a start.
"""
from __future__ import annotations

import httpx
import os
from typing import Awaitable, Callable, Optional

from vexa_meeting_api.bots.spawn.env_flags import capture_signal_unanswered
from vexa_meeting_api.machinery.infra.logs import log_event

#: How often one start asks identity before it goes on without an answer.
ATTEMPTS = 2


async def fetch_bot_context(user_id: int) -> dict:
    """The whole per-user spawn context from admin-api (``/internal/users/{id}/bot-context``).

    A fault of the network or of identity is asked about once more. After that the answer is ``{}`` and
    every caller below takes its own default, so the person's own speech service, language, bot name and
    capture choice do not reach this bot: ``bot_context_unavailable`` in the log says so. A failed lookup
    never blocks a start.
    """
    admin_api_url = (os.getenv("ADMIN_API_URL") or "").rstrip("/")
    internal_secret = os.getenv("INTERNAL_API_SECRET") or ""
    if not (admin_api_url and internal_secret):
        return {}
    reason = ""
    for _ in range(ATTEMPTS):
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.get(
                    f"{admin_api_url}/internal/users/{user_id}/bot-context",
                    headers={"X-Internal-Secret": internal_secret},
                )
            if r.status_code == 200:
                body = r.json()
                if isinstance(body, dict):
                    return body
                reason = "not an object"
                break
            reason = f"status {r.status_code}"
            if r.status_code < 500:
                break
        except Exception as e:  # noqa: BLE001
            reason = type(e).__name__
    log_event("bot_context_unavailable", audience="system", level="error", span="bots.create", user_id=user_id,
              fields={"reason": reason})
    return {}


async def in_person_of(user_id: int) -> Optional[str]:
    """The person's ``in_person`` setting as identity answers it now (``/internal/users/{id}/settings``), kept on a
    voice note when it starts: its voices are told apart only when it was on while the note was recorded. None when
    identity does not answer; a failed lookup never stops a start."""
    admin_api_url = (os.getenv("ADMIN_API_URL") or "").rstrip("/")
    internal_secret = os.getenv("INTERNAL_API_SECRET") or ""
    if not (admin_api_url and internal_secret):
        return None
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{admin_api_url}/internal/users/{int(user_id)}/settings",
                                 headers={"X-Internal-Secret": internal_secret})
        body = r.json() if r.status_code == 200 else None
        value = body.get("in_person") if isinstance(body, dict) else None
        return value if isinstance(value, str) and value else None
    except Exception:  # noqa: BLE001 — unknown is off
        return None


def bot_context_fetcher(identity_url: str, internal_secret: str
                        ) -> Optional[Callable[[int], Awaitable[Optional[dict]]]]:
    """The same lookup for a sweep, which spawns outside a request and must know a failed lookup from
    an empty one: the fetcher answers None when identity does not. None when no identity address or
    secret is configured."""
    if not identity_url or not internal_secret:
        return None

    async def fetch(user_id: int) -> Optional[dict]:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    f"{identity_url}/internal/users/{user_id}/bot-context",
                    headers={"X-Internal-Secret": internal_secret},
                )
            body = r.json() if r.status_code == 200 else None
        except Exception:  # noqa: BLE001 — a preference read never stops a bot joining
            return None
        return body if isinstance(body, dict) else None

    return fetch


def transcription_from_context(ctx: dict) -> dict:
    """The Settings-configured transcription backend out of a bot-context body: admin-api resolves
    user pref > platform setting into ``{"transcription": {url, token, provider}}``. Absent →
    ``{}``, and the spawn keeps the process env (the pre-Settings behaviour). The token crosses ONLY
    that internal hop."""
    transcription = ctx.get("transcription")
    return transcription if isinstance(transcription, dict) else {}


def capture_signal_from_context(ctx: dict) -> bool:
    """Whether this spawn tapes its raw captured-signal stream.

    admin-api resolves user > platform_settings > the deployment default and ALWAYS states the key
    as a real boolean, so that answer is final. Anything else means we could not read a decision:
    unreachable identity, an older admin-api that predates the field, or an unset ADMIN_API_URL.
    Those fall to the DEPLOYMENT's default (``VEXA_CAPTURE_SIGNAL_DEFAULT``): ON where it is unset,
    as on compose and Lite, because there prod meetings are the fixture source and an identity blip
    must not silently turn collection off; OFF where the operator set it so, as the Helm chart does,
    because there a blip must not silently turn it ON. A string is not an answer (contract drift).
    While a tape needs accepted terms (``VEXA_CAPTURE_SIGNAL_TERMS``) no answer means no tape.
    """
    answer = ctx.get("capture_signal")
    if isinstance(answer, bool):
        return answer
    return capture_signal_unanswered()


def bot_name_from_context(ctx: dict) -> Optional[str]:
    """This person's default bot name out of a bot-context body, or None.

    THE THIRD READER OF ONE FETCH. `POST /bots` used to resolve the name through a SECOND,
    router-level `fetch_bot_context` — a separate call to the same `/internal/users/{id}/bot-context`
    door, on the same request, with its own 10s timeout, while `request_bot` already fetched the
    same body at 5s. Worst case that was +15s on the path a person is waiting on for one string,
    and both fetchers' comments claimed to be the only one. The lookup is unchanged; there is one
    of it, and the transcription backend, the capture-signal decision and the bot name are three
    readers of one answer.

    Best-effort like its siblings: an unreachable identity yields None and the caller falls back to
    the deployment default. A name is a nicety; joining the call is the product."""
    name = ctx.get("bot_name")
    return name.strip() or None if isinstance(name, str) else None
