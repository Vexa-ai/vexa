"""The ``POST /bots`` route — mounts the bot-spawn flow onto the unified meeting-api app.

A mountable ``APIRouter`` (the modular-monolith composition, P2). The caller's identity arrives in
the ``x-user-id`` header the gateway injects after it resolves ``x-api-key`` (the gateway strips any
client-supplied identity header first — anti-spoofing). The route maps the spawn outcomes onto the
HTTP status the gateway forwards verbatim:

  * 201 + ``api.v1`` MeetingResponse on success,
  * 409 when the user already has an active meeting for (platform, native_id),
  * 429 when the runtime kernel rejects the spawn for owner quota,
  * 502 when the kernel could not start the workload.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import re
import secrets
from typing import Awaitable, Callable, Optional
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.meeting.record.meeting_link import nextcloud_talk_token, parse_meeting_url
from vexa_meeting_api.doors.outbound.meeting_url import redact_url, strip_host_tokens
from vexa_meeting_api.doors.inbound import identity_token
from vexa_meeting_api.doors.inbound.regime import require_person_or_granted, shared_bot_workspace
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.doors.inbound.workspace_write import require_writable, writable_workspaces
from vexa_meeting_api.bots.authority import (
    ServiceAuthorityDenied,
    ServiceAuthorityUnavailable,
)
from vexa_meeting_api.bots.spawn.env_flags import InvalidFlagValue, resolve_spawn_flag
from vexa_meeting_api.bots.spawn.meeting_host import MeetingHostRefused, meeting_host_allowance
from vexa_meeting_api.bots.spawn.ports import (
    AuthSessionBusy,
    AUTH_SESSION_SENTENCE,
    AuthSessionNotConfigured,
    MaxBotsExceeded,
    MeetingRepo,
    MeetingStopped,
    QuotaExceeded,
    RuntimeClient,
    SpawnFailed,
    StartsBusy,
    TranscriptionNotConfigured,
)
from vexa_meeting_api.bots.spawn.invocation import SPAWNABLE_PLATFORMS
from vexa_meeting_api.bots.spawn.shared_login import SharedLoginRefused, platform_is_off
from vexa_meeting_api.bots.transcription_language import LanguageRefused, legacy_spawn_language
from vexa_meeting_api.bots.spawn.service import (
    NO_MEETING_URL_PLATFORMS,
    VOICE_NOTE_PLATFORM,
    CALL_PLATFORM,
    DuplicateMeeting,
    construct_meeting_url,
    request_bot,
    resolve_teams_base_host,
    teams_id_needs_meeting_url,
)

#: Max length of a native meeting id, mirroring the `meetings.platform_specific_id`
#: varchar(255) column. Bounded at the request boundary so an over-long id is a typed
#: 422 here rather than an asyncpg truncation 500 deep in the spawn path (#843).
NATIVE_MEETING_ID_MAX_LEN = 255

#: Max length of a requested bot display name. A meeting UI shows a few dozen characters; an
#: unbounded name used to ride the whole spawn path into the runtime (a 12 MB name failed there
#: with a 502 and left a created container behind; a 5,000-char one spawned a bot).
BOT_NAME_MAX_LEN = 100

#: Max length of a meeting passcode, sent or read off the link. A Zoom passcode is at most 10
#: characters and the token its links carry instead (``?pwd=``) is 34; Teams' are under 20; a Jitsi
#: room password has no limit of its own, so the bound leaves room for a passphrase.
PASSCODE_MAX_LEN = 128

#: The words that keep a bot's meeting private to the caller, whatever workspace their chat works in.
PRIVATE_WORKSPACE_WORDS = frozenset({"personal", "desk"})

#: URL-structural characters that must never appear in a native_meeting_id. The id is
#: interpolated into a URL PATH SEGMENT (`construct_meeting_url` — google_meet/teams) and reused
#: as the DELETE path param and the dashboard lookup key, so any of these breaks that use (#892):
#: a Teams passcode left on the id (`…345?p=TEST…`) built `…/meetup-join/…345?p=TEST…`
#: (join_failure) and stored an unfindable `platform_specific_id`. No valid id across platforms
#: carries them — Meet dash-codes (`abc-defg-hij`), Zoom digits, Teams `19:…@thread.v2` / bare
#: short ids, and Jitsi rooms all exclude `? # & = /` and whitespace (see collector.meeting_link).
NATIVE_MEETING_ID_URL_CHARS = "?#&=/"

#: Top-level body keys that MEAN "passcode" but are not the api.v1 field. A caller who reaches for
#: one of these is asking for a credential to be used; accepting the request and ignoring the key
#: hands them a bot that joins nothing and a 201 that says it worked — the failure mode a hosted
#: integrator reported after spending hours on it (#892 A2). Named and refused, with the real
#: field in the message.
#:
#: Deliberately a NAMED FAMILY rather than a blanket unknown-key guard. The api.v1 ``POST /bots``
#: request body is OPEN by contract (no ``additionalProperties: false``; ``continue_meeting`` and
#: ``teams_base_host`` both ride on it), so refusing every undeclared key would be a contract
#: break that 422s working integrations — including the ones this refusal exists to protect. The
#: silent-drop class this closes is the one where the DROPPED FIELD IS A CREDENTIAL.
PASSCODE_ALIASES = (
    "password",
    "meeting_password",
    "meetingPassword",
    "meeting_passcode",
    "meetingPasscode",
    "passCode",
    "pass_code",
    "pwd",
)



#: The longest notice a bot posts, the same bound as a chat send (lifecycle/chat_router.py).
CHAT_NOTICE_MAX_CHARS = 2000
#: How many stop words a bot takes, and how long each may be.
CHAT_STOP_WORDS_MAX = 20
CHAT_STOP_WORD_MAX_CHARS = 64


def chat_consent_fields(
    notice: Optional[object], stop_words: Optional[object], platform: str,
) -> tuple[Optional[str], Optional[list[str]]]:
    """``chat_notice`` and ``chat_stop_words`` off the open POST /bots body (MeetingCreate has no
    additionalProperties:false, as ``continue_meeting``): the line the bot posts into the meeting chat
    the moment it is admitted, and the whole chat lines from another participant that make it leave.
    Both optional; a malformed value is a 422, never dropped silently, and so is either field on a
    platform whose bot cannot use the chat: a caller must not believe the room was told. Returns
    ``(None, None)`` when neither is set, so the invocation carries neither field."""
    if notice is None and stop_words is None:
        return None, None
    from vexa_meeting_api.outputs.chat.send import CHAT_PLATFORMS  # lazy: chat imports this package

    if platform not in CHAT_PLATFORMS:
        raise HTTPException(
            status_code=422,
            detail=f"chat_notice and chat_stop_words are not available on {platform}; "
                   f"supported: {', '.join(sorted(CHAT_PLATFORMS))}")
    if notice is not None:
        if not isinstance(notice, str) or not notice.strip():
            raise HTTPException(status_code=422, detail="chat_notice must be a non-blank string")
        if len(notice) > CHAT_NOTICE_MAX_CHARS:
            raise HTTPException(status_code=422,
                                detail=f"chat_notice is {len(notice)} characters; the maximum is {CHAT_NOTICE_MAX_CHARS}")
        notice = notice.strip()
    words: Optional[list[str]] = None
    if stop_words is not None:
        if not isinstance(stop_words, list) or not stop_words:
            raise HTTPException(status_code=422, detail="chat_stop_words must be a non-empty list of strings")
        if len(stop_words) > CHAT_STOP_WORDS_MAX:
            raise HTTPException(status_code=422,
                                detail=f"chat_stop_words has {len(stop_words)} entries; the maximum is {CHAT_STOP_WORDS_MAX}")
        words = []
        for w in stop_words:
            if not isinstance(w, str) or not any(c.isalnum() for c in w) or len(w) > CHAT_STOP_WORD_MAX_CHARS:
                raise HTTPException(status_code=422,
                                    detail="each chat_stop_words entry must be a string with a letter or a digit, of at most "
                                           f"{CHAT_STOP_WORD_MAX_CHARS} characters")
            words.append(w.strip())
    return notice, words


def _resolve_recording_enabled(value: Optional[object]) -> bool:
    """Recording default for POST /bots: the HTTP skin over the shared ``resolve_spawn_flag`` —
    an explicit request value wins, else the ``RECORDING_ENABLED`` env (default ``true``), so a
    dashboard bot records by default. An unparseable value is a 422, never a silent ``bool()``
    coercion (which would turn the string ``"false"`` into ``True``).

    The resolution itself lives in ``env_flags`` so the auto-join sweep resolves IDENTICALLY
    (#1216): calendar-joined bots record exactly like manual ones."""
    try:
        return resolve_spawn_flag("RECORDING_ENABLED", value, default=True,
                                  field="recording_enabled")
    except InvalidFlagValue as e:
        raise HTTPException(status_code=422, detail=str(e))


def _resolve_transcribe_enabled(value: Optional[object]) -> bool:
    """Transcription default for POST /bots — same shared resolver, same 422 skin (CC3)."""
    try:
        return resolve_spawn_flag("TRANSCRIBE_ENABLED", value, default=True,
                                  field="transcribe_enabled")
    except InvalidFlagValue as e:
        raise HTTPException(status_code=422, detail=str(e))


def _resolve_voice_agent_enabled(value: Optional[object]) -> bool:
    """POST /bots ``voice_agent_enabled`` (#1866): ``true`` arms the bot's voice; ``false``, ``null``
    or absent leave it off. Anything else is a 422 — consent is never inferred from a string."""
    if value is None or isinstance(value, bool):
        return bool(value)
    raise HTTPException(status_code=422, detail="voice_agent_enabled must be true or false")


def _resolve_automatic_leave(value: Optional[object]) -> dict:
    """Translate the public snake_case timeout names into invocation.v1's camelCase shape.

    Admission keeps its deployment default. The active-phase silence timeout is omitted when the
    caller does not set it, allowing the bot module's configurable ten-minute default to apply.
    """
    from vexa_meeting_api.bots.spawn.service import lobby_budget_ms

    if value is None:
        return {"waitingRoomTimeout": lobby_budget_ms()}
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail="automatic_leave must be an object")

    allowed = {
        "max_bot_time", "max_wait_for_admission", "max_time_left_alone",
        "no_one_joined_timeout", "waiting_room_timeout", "everyone_left_timeout",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise HTTPException(status_code=422, detail=f"automatic_leave has unknown field(s): {', '.join(unknown)}")

    def timeout(primary: str, legacy: Optional[str] = None) -> Optional[int]:
        raw = value.get(primary)
        if raw is None and legacy is not None:
            raw = value.get(legacy)
        if raw is None:
            return None
        if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
            raise HTTPException(status_code=422, detail=f"automatic_leave.{primary} must be a positive integer")
        return raw

    waiting_room = timeout("max_wait_for_admission", "waiting_room_timeout") or lobby_budget_ms()
    resolved = {"waitingRoomTimeout": waiting_room}
    no_one_joined = timeout("no_one_joined_timeout")
    everyone_left = timeout("max_time_left_alone", "everyone_left_timeout")
    if no_one_joined is not None:
        resolved["noOneJoinedTimeout"] = no_one_joined
    if everyone_left is not None:
        resolved["everyoneLeftTimeout"] = everyone_left
    return resolved


def _validate_meeting_url(url: object) -> str:
    """SSRF hygiene for the caller-supplied ``meeting_url`` passthrough (zoom AND jitsi — the
    bot's browser navigates wherever this points, so an authenticated caller must not be able to
    aim it at internal infrastructure). Entry-point validation, 422 on violation:

      * must parse cleanly and use ``https`` (the bot joins real deployments over TLS only),
      * host must be non-empty and not ``localhost``/``*.localhost``,
      * host must not be an IP literal (deployments are hostname-addressed; IP literals are the
        cheap way to reach loopback/link-local/private ranges — 10.x, 169.254.x, 127.x, …),
        unless the operator's ``VEXA_MEETING_HOST_ALLOW`` lists its network.

    These are the static checks. The host rule — the host belongs to the platform, and every
    address it resolves to is public or operator-listed — runs in ``request_bot``
    (``meeting_host.check_meeting_url``) once the platform is known, on every spawn path."""
    if not isinstance(url, str) or not url.strip():
        raise HTTPException(status_code=422, detail="meeting_url must be a non-empty string")
    raw = url.strip()
    try:
        parsed = urlparse(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"meeting_url does not parse as a URL: {redact_url(raw)!r}")
    if parsed.scheme != "https":
        raise HTTPException(
            status_code=422,
            detail="meeting_url must use https:// — the bot only joins TLS deployments",
        )
    try:
        host = parsed.hostname
    except ValueError:
        host = None
    if not host:
        raise HTTPException(status_code=422, detail="meeting_url must have a valid hostname")
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        raise HTTPException(
            status_code=422,
            detail="meeting_url cannot target localhost",
        )
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        pass  # hostname, not an IP literal — OK
    else:
        if meeting_host_allowance().admits_ip(literal):
            return raw
        raise HTTPException(
            status_code=422,
            detail="meeting_url cannot be an IP literal — use the deployment's hostname",
        )
    # A host-only token (Zoom's `zak`) starts the meeting AS ITS HOST; the bot joins as a guest and
    # never uses it, so it is dropped here, before it can reach a stored row, a log or the bot.
    return strip_host_tokens(raw)


def _resolve_user_id(x_user_id: Optional[str]) -> int:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


def _resolve_max_concurrent(x_user_limits: Optional[str]) -> Optional[int]:
    """Parse the gateway's ``X-User-Limits`` header → the per-user max-bots cap (P3e).

    The gateway resolves the user via ``/internal/validate`` (identity.v1) and forwards the limit as
    a header (the parent's ``auth.validate_request`` reads ``X-User-Limits`` as a bare int or a JSON
    ``{"max_concurrent_bots"|"max_concurrent": …}``). Absent/unparseable → ``None`` (no pre-check).
    ``0`` is a REAL value (quota depleted — every spawn rejected), not absence."""
    if not x_user_limits:
        return None
    raw = x_user_limits.strip()
    try:
        return int(raw)
    except (TypeError, ValueError):
        pass
    try:
        import json

        obj = json.loads(raw)
        if isinstance(obj, dict):
            v = obj.get("max_concurrent_bots", obj.get("max_concurrent"))
            return int(v) if v is not None else None
    except Exception:
        return None
    return None


def _passcode_from_url(meeting_url: str) -> Optional[str]:
    """The passcode a meeting URL itself carries — zoom's ``?pwd=`` / teams' ``?p=`` query param.
    Consulted only on the derive path (url-only body) and only when the body sent no explicit
    ``passcode``; anything else returns None."""
    try:
        query = parse_qs(urlparse(meeting_url).query)
    except Exception:
        return None
    for key in ("pwd", "p"):
        values = query.get(key)
        if values and values[0]:
            return values[0]
    return None


def build_router(
    repo: MeetingRepo,
    runtime: RuntimeClient,
    authority=None,
    *,
    transcript_stream_purge: "Optional[Callable[[int], Awaitable[None]]]" = None,
    redis_grant: "Optional[Callable[[str, int], Awaitable[str]]]" = None,
    calls=None,
    bot_accounts=None,
    system_webhook_sink=None,
) -> APIRouter:
    """The bot-spawn routes over the injected ``MeetingRepo`` + ``RuntimeClient`` + authority ports.

    NO ``fetch_bot_context`` HERE, on purpose. The person's default bot name is still resolved by
    the domain that owns the bot, on every path a bot is spawned (there is no
    second store for it) — but ``request_bot`` ALREADY fetches that person's whole spawn context, on this
    same request, to resolve the transcription backend and the capture-signal decision. A
    router-level fetcher made `POST /bots` ask identity for the same body TWICE, with two different
    timeouts (10s here, 5s there), for one string: up to +15s on a path a person is waiting on,
    while each fetcher's comment claimed to be the only one. The name now comes out of the context
    the service already has (``service._bot_name_from_context``)."""
    router = APIRouter()
    # requested sends to the operator's named system targets still in flight; held only so the
    # tasks are not collected before they finish. Nothing waits on them.
    requested_sends: set = set()

    def _announce_requested(meeting: dict) -> None:
        """meeting.status_change → requested to the named system targets, on its own task.

        The 201 never waits for it and no fault here reaches the caller: the spawn already
        happened. Only a row that is still ``requested`` is announced."""
        if system_webhook_sink is None or not hasattr(system_webhook_sink, "takes"):
            return
        try:
            if not isinstance(meeting, dict) or meeting.get("status") != "requested":
                return
            sessions = (meeting.get("data") or {}).get("sessions") or []
            connection_id = sessions[-1] if sessions else f"meeting:{meeting.get('id')}"
            from vexa_meeting_api.bots.lifecycle.status_webhook import build_requested_envelope
            from vexa_meeting_api.events.webhooks import deliver_pre_active

            # The envelope is stamped with the moment the row was created, not the moment this
            # send is built: the requested fact is then never newer than the bot's own joining
            # (which may reach a target first, the bot being already spawned), so a receiver that
            # keeps the newest status by envelope time never steps back to requested.
            created_at = meeting.get("created_at")
            envelope = build_requested_envelope(
                {key: meeting.get(key) for key in (
                    "id", "user_id", "platform", "native_meeting_id", "status",
                    "start_time", "end_time", "created_at", "data")},
                connection_id=connection_id,
                created_at=created_at if isinstance(created_at, str) and created_at else None,
            )
            if not system_webhook_sink.takes(envelope):
                return
            task = asyncio.ensure_future(deliver_pre_active(
                system_webhook_sink, envelope,
                label=f"meeting:{meeting.get('id')}",
                meeting_id=meeting.get("id"),
                span="bots.create",
            ))
            requested_sends.add(task)
            task.add_done_callback(requested_sends.discard)
            from vexa_meeting_api.events.webhooks import track_send
            track_send(task)
        except Exception as e:  # noqa: BLE001 — the bot is spawned; announcing it is best-effort
            logging.getLogger(__name__).warning(
                "system webhook requested not sent: %s", type(e).__name__)

    def _announce_queued(meeting: dict) -> None:
        """meeting.status_change → queued to the named system targets, on its own task; best-effort
        like ``_announce_requested``."""
        if system_webhook_sink is None or not hasattr(system_webhook_sink, "takes"):
            return
        try:
            from vexa_meeting_api.bots.lifecycle.status_webhook import build_system_status_envelope
            from vexa_meeting_api.events.webhooks import deliver_pre_active, track_send

            created_at = meeting.get("created_at")
            envelope = build_system_status_envelope(
                {key: meeting.get(key) for key in (
                    "id", "user_id", "platform", "native_meeting_id", "status",
                    "start_time", "end_time", "created_at", "data")},
                connection_id=f"meeting:{meeting.get('id')}",
                new_status="queued", old_status=None, transition_source="creation",
                created_at=created_at if isinstance(created_at, str) and created_at else None,
            )
            if not system_webhook_sink.takes(envelope):
                return
            task = asyncio.ensure_future(deliver_pre_active(
                system_webhook_sink, envelope, label=f"meeting:{meeting.get('id')}",
                meeting_id=meeting.get("id"), span="bots.create"))
            requested_sends.add(task)
            task.add_done_callback(requested_sends.discard)
            track_send(task)
        except Exception as e:  # noqa: BLE001 — the request is queued; announcing it is best-effort
            logging.getLogger(__name__).warning(
                "system webhook queued not sent: %s", type(e).__name__)

    # A worker dispatched without a person does not put a bot into a meeting (`regime.py`) — unless
    # it is a routine its person granted `bot.request` when they made it (flows phase 0).
    @router.post("/bots", status_code=201, dependencies=[Depends(require_person_or_granted("bot.request"))])
    async def create_bot(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        x_user_limits: Optional[str] = Header(default=None),
        # The caller's workspace memberships, injected by the gateway from identity. Read ONLY to
        # authorize a `workspace_id` — named in the body or defaulted below — against membership.
        x_user_workspaces: Optional[str] = Header(default=None),
        # The chat's target workspace, on a worker's signed identity. A DEFAULT for `workspace_id`,
        # never a grant: it binds only a workspace the caller is already a member of.
        x_user_delegation_target: Optional[str] = Header(default=None),
        x_user_webhook_url: Optional[str] = Header(default=None),
        x_user_webhook_secret: Optional[str] = Header(default=None),
        x_user_webhook_events: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        max_concurrent = _resolve_max_concurrent(x_user_limits)
        # A ROOM'S BOT IS KEYED TO ITS PAYER (int-s1, D2): a workspace principal's own account owns
        # nothing and may run no bot (`max_concurrent_bots` 0), so the bot — its row, its concurrency
        # count and its spend — is the account the principal bills to (`x-user-bills-to`, signed by
        # the gateway from identity's `principals` table). The principal and its workspace ride on the
        # meeting's data (`data.room_principal`): the meeting is the ROOM'S, and no personal
        # credential of the payer's owns it (collector.share_access.owns) — they read it as a member of
        # its workspace. `shared_bot_workspace` below still binds the bot to a workspace in the room's
        # ceiling, never to the payer's private meetings. identity answers the payer's cap.
        room_principal = None
        if identity_token.is_workspace_principal(request.headers):
            payer = (request.headers.get(identity_token.DELEGATION_HEADERS["bills_to"]) or "").strip()
            if not payer.isdigit():
                raise HTTPException(status_code=403, detail="a workspace principal with no payer runs no bot")
            room_principal = {"principal": str(user_id),
                              "principal_workspace": (request.headers.get(
                                  identity_token.DELEGATION_HEADERS["principal_workspace"]) or "").strip()}
            user_id = int(payer)
        # Per-user webhook config the gateway forwarded from identity (persisted into meeting.data).
        webhook_events = None
        if x_user_webhook_events:
            try:
                import json as _json

                parsed = _json.loads(x_user_webhook_events)
                webhook_events = parsed if isinstance(parsed, dict) else None
            except Exception:
                webhook_events = None
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="body must be an object")

        # A passcode sent under a name we do not read is a credential DROPPED — refuse before any
        # DB, runtime or network work, and name the field that works. Only a NON-EMPTY alias is
        # refused: a caller whose client emits `"password": null` for an unset field asked for
        # nothing, and 422-ing them would break working integrations over an absent value.
        supplied_aliases = [
            k for k in PASSCODE_ALIASES
            if isinstance(body.get(k), str) and body.get(k).strip()
        ]
        if supplied_aliases:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"{', '.join(repr(a) for a in supplied_aliases)} is not a recognized field and "
                    "the meeting passcode it carries would be ignored — send the passcode as "
                    "'passcode', or supply the full 'meeting_url' with the passcode in its query"
                ),
            )

        platform = str(body.get("platform", "")).strip()
        native_meeting_id = str(body.get("native_meeting_id", "")).strip()
        meeting_url = body.get("meeting_url")
        # A VOICE NOTE (#1783) has no meeting to join: no URL, and its id is ours to mint when the
        # caller sends none. Its audio arrives over WS /voice-notes/{native_meeting_id}/stream.
        speaker_name = None
        if platform == VOICE_NOTE_PLATFORM:
            if meeting_url is not None or body.get("passcode") or body.get("teams_base_host"):
                raise HTTPException(
                    status_code=422,
                    detail="a voice_note has no meeting to join: send no meeting_url, passcode or "
                           "teams_base_host",
                )
            if not native_meeting_id:
                native_meeting_id = f"vn-{secrets.token_hex(6)}"
            speaker_name = body.get("speaker_name")
            if speaker_name is not None:
                if not isinstance(speaker_name, str) or not speaker_name.strip() or len(speaker_name) > 120:
                    raise HTTPException(status_code=422,
                                        detail="'speaker_name' must be a non-empty string of at most 120 characters")
                speaker_name = speaker_name.strip()
        # A CALL (#1783) is a room on this deployment's LiveKit server: no URL, an id we mint, and
        # the room created (with its transcription notice) before the row and the listener exist.
        prepared_call = None
        if platform == CALL_PLATFORM:
            if meeting_url is not None or body.get("passcode") or body.get("teams_base_host") or native_meeting_id:
                raise HTTPException(
                    status_code=422,
                    detail="a vexa_call is a room we create: send no meeting_url, passcode, "
                           "teams_base_host or native_meeting_id",
                )
            from vexa_meeting_api.meeting.calls import CallsMisconfigured, CallsNotDeployed, prepare_call
            try:
                prepared_call = await prepare_call(calls, user_id=user_id, session_id=body.get("session_id"),
                                                   transcribe=body.get("transcribe"))
            except CallsNotDeployed as e:
                raise HTTPException(status_code=503, detail={"error": "calls_not_deployed", "message": str(e)})
            except CallsMisconfigured as e:
                log_event("bot_spawn_calls_misconfigured", audience="system", level="error", span="bots.create",
                          fields={"setting": e.setting, "minimum": e.minimum})
                raise HTTPException(status_code=503, detail=str(e))
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e))
            native_meeting_id = prepared_call.native_meeting_id
            # AN UNTRANSCRIBED CALL STARTS NO TRANSCRIBER (a private or incognito chat's call): no
            # listener joins the room, so nothing captures its audio, and no meeting row keeps a
            # trace of it. The room alone is the call; it closes on its own when it empties.
            if not prepared_call.transcribed:
                return JSONResponse(status_code=201, content={
                    "id": None, "platform": CALL_PLATFORM, "native_meeting_id": native_meeting_id,
                    "status": "active", "transcribed": False, "data": {"call": prepared_call.data},
                })
        # A caller-supplied meeting_url is an any-URL passthrough to the bot's browser
        # (zoom/jitsi) — validate at the point of entry (SSRF hygiene, 422 on violation).
        if meeting_url is not None:
            meeting_url = _validate_meeting_url(meeting_url)
        passcode = body.get("passcode")
        # api.v1's `teams_base_host` — WHICH Teams web client a constructed URL is built on. The
        # MCP link parser fills it from the link it parsed (gov./dod. clouds, teams.live.com for
        # personal meetings); without it every constructed URL lands on the world-wide host, so a
        # GCC-High caller's bot browses to a meeting that is not theirs. The bot navigates this
        # host, so an unrecognized one is a typed 422 here, never a passthrough (same SSRF rule
        # `_validate_meeting_url` applies to the URL path).
        teams_base_host = body.get("teams_base_host")
        if teams_base_host is not None:
            if not isinstance(teams_base_host, str):
                raise HTTPException(status_code=422, detail="teams_base_host must be a string")
            if resolve_teams_base_host(teams_base_host) is None:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"teams_base_host '{teams_base_host}' is not a Teams web client host — "
                        "use teams.microsoft.com, teams.live.com, gov.teams.microsoft.us or "
                        "dod.teams.microsoft.us"
                    ),
                )
        # api.v1 promise: a meeting_url provided WITHOUT native_meeting_id is parsed to extract
        # platform, native_meeting_id, and passcode (collector.meeting_link — the same parser the
        # planned-meeting routes use). An underivable URL is a typed 422, NEVER a persisted ''
        # key: (platform, native_meeting_id) is the only user-facing address for stop/transcripts,
        # so an empty id would be a 201 that creates a meeting no API call can reach again.
        # Runs AFTER the SSRF validator (derivation never bypasses the URL guard) and only when
        # the explicit id is absent — a supplied native_meeting_id is authoritative.
        if not native_meeting_id and meeting_url:
            derived = parse_meeting_url(meeting_url)
            if derived is None:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "'native_meeting_id' is required: it could not be derived from "
                        f"meeting_url '{redact_url(meeting_url)}' (unrecognized meeting link)"
                    ),
                )
            derived_platform, native_meeting_id = derived
            if platform and platform != derived_platform:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"platform '{platform}' disagrees with meeting_url "
                        f"(which is a '{derived_platform}' link) — drop one or make them agree"
                    ),
                )
            platform = derived_platform
            if not passcode:
                passcode = _passcode_from_url(meeting_url)
        if passcode is not None and not isinstance(passcode, str):
            raise HTTPException(status_code=422, detail="passcode must be a string")
        if passcode and len(passcode) > PASSCODE_MAX_LEN:
            raise HTTPException(
                status_code=422,
                detail=f"passcode is {len(passcode)} characters; the maximum is {PASSCODE_MAX_LEN}",
            )
        if not platform or (not native_meeting_id and not meeting_url):
            raise HTTPException(
                status_code=422,
                detail="'platform' and 'native_meeting_id' (or 'meeting_url') are required",
            )
        # Bound the id to what the column can hold, HERE — not at the INSERT. `meetings
        # .platform_specific_id` is varchar(255); an over-long or NUL-bearing id used to travel the
        # whole spawn path and die on asyncpg's StringDataRightTruncationError — a 500 roughly 5.6s
        # in, while every other malformed field is refused at this boundary with a typed 422 (#843).
        # Applied after URL-derivation so a derived id is bounded too.
        #
        # Length and control bytes; plus the URL-structural chars below. The id's SEMANTIC shape is
        # STILL not validated: ids that look wrong do join (a bare-numeric Teams id transcribed a
        # real meeting in production), so a format rule would refuse working meetings. The one shape
        # rule is that the id must be a bare, URL-safe token — it is embedded into a URL path segment
        # and a lookup key, not carrying its own query string.
        if native_meeting_id:
            if len(native_meeting_id) > NATIVE_MEETING_ID_MAX_LEN:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"'native_meeting_id' is {len(native_meeting_id)} characters; "
                        f"the maximum is {NATIVE_MEETING_ID_MAX_LEN}"
                    ),
                )
            if any(ch == "\x7f" or ch < " " for ch in native_meeting_id):
                raise HTTPException(
                    status_code=422,
                    detail="'native_meeting_id' contains control characters",
                )
            # URL-structural chars (#892). A passcode accidentally left on the id
            # (`123456789012345?p=TEST…`) is short and control-free, so it passed both guards above,
            # then built a broken join URL and stored an unfindable id. Refuse at the door and name
            # the fix. Whitespace beyond the control range (a literal space) is caught here too.
            if any(ch in NATIVE_MEETING_ID_URL_CHARS or ch.isspace() for ch in native_meeting_id):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "'native_meeting_id' must be the bare meeting id and cannot contain URL "
                        "characters ('?', '#', '&', '=', '/') or spaces — pass any passcode in "
                        "'passcode' or supply the full 'meeting_url' instead"
                    ),
                )
        if (platform == "teams" and not meeting_url
                and re.fullmatch(r"[a-zA-Z]{3}-[a-zA-Z]{4}-[a-zA-Z]{3}", native_meeting_id or "")):
            raise HTTPException(
                status_code=422,
                detail="This looks like a Google Meet code. Use platform 'google_meet' or supply a Teams join link.",
            )
        # A Teams THREAD id without its link is an address Teams answers with a sign-in page: the
        # tenant that makes it joinable rides in the link's `context`, not in the id
        # (`service._TEAMS_THREAD_ID`). Accepting it was a 201 for a bot that could only end
        # `teams_auth_redirect`; refuse it here, before any DB write, and name the fix.
        if platform == "teams" and not meeting_url and teams_id_needs_meeting_url(native_meeting_id or ""):
            raise HTTPException(
                status_code=422,
                detail=(
                    "a Teams meeting-thread id ('19:…@thread.v2') cannot be joined on its own: "
                    "Teams needs the organizer's tenant from the link's 'context' and otherwise "
                    "sends the bot to a sign-in page — supply the full 'meeting_url' (the Join link "
                    "as Teams gave it), or the meeting's numeric ID with its 'passcode'"
                ),
            )
        # Reject a platform the meeting-bot flow cannot invoke, up front (→ 422) and BEFORE any DB
        # write. Without this, a platform outside the sealed invocation.v1 enum but WITH a
        # meeting_url (api.v1 seals more platforms than invocation.v1 — `browser_session`, #816)
        # sailed past the constructibility guard below, wrote its `requested` meeting row, and then
        # died inside build_invocation's schema validation: a 500, plus an ORPHANED active row that
        # 409s the user's retry on the dedup guard. The refusal names the real state of the world.
        request.state.bot_platform = platform    # the launch metric's label (metrics.py bounds it)
        if platform not in SPAWNABLE_PLATFORMS or platform_is_off(platform):
            supported = ", ".join(sorted(p for p in SPAWNABLE_PLATFORMS if not platform_is_off(p)))
            raise HTTPException(
                status_code=422,
                detail=(
                    f"platform '{platform}' cannot be spawned as a meeting bot — supported: "
                    f"{supported}"
                    + (
                        ". browser_session is a provisioning workload, not a meeting bot; its "
                        "0.12 runtime path is not yet restored (tracked in "
                        "https://github.com/Vexa-ai/vexa/issues/816)"
                        if platform == "browser_session" else ""
                    )
                ),
            )
        # Reject an unsupported platform up front (→ 422), instead of letting the spawn flow fail deep in
        # the invocation builder with an uncaught jsonschema error (→ 500): a meeting URL must be
        # CONSTRUCTIBLE — the platform has a URL template (google_meet/teams), or the caller supplied an
        # explicit meeting_url (required for zoom AND jitsi — a jitsi room name is deployment-scoped, so
        # only the full URL says WHICH deployment to join), or the platform has none (a voice note, a
        # call, and NO_MEETING_URL_PLATFORMS).
        if (
            platform not in (VOICE_NOTE_PLATFORM, CALL_PLATFORM)
            and platform not in NO_MEETING_URL_PLATFORMS
            and not meeting_url
            and construct_meeting_url(platform, native_meeting_id) is None
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"unsupported platform '{platform}' without a meeting_url — "
                    "use google_meet/teams/telemost, or provide meeting_url "
                    "(required for zoom/jitsi/nextcloud_talk)"
                ),
            )

        # The Talk bot signs in with a deployment account: only a declared host may receive it.
        if platform == "nextcloud_talk" and nextcloud_talk_token(meeting_url or "") != native_meeting_id:
            raise HTTPException(
                status_code=422,
                detail=(
                    "nextcloud_talk needs meeting_url https://<host>/call/<native_meeting_id> on a host "
                    "declared in VEXA_NEXTCLOUD_HOSTS"
                ),
            )

        transcribe_enabled = _resolve_transcribe_enabled(body.get("transcribe_enabled"))
        chat_notice, chat_stop_words = chat_consent_fields(
            body.get("chat_notice"), body.get("chat_stop_words"), platform)
        voice_agent_enabled = _resolve_voice_agent_enabled(body.get("voice_agent_enabled"))
        if prepared_call is not None:
            # A call's transcription is the room's notice: one source, set when the room was made.
            transcribe_enabled = prepared_call.transcribed

        # WHICH BOT ACCOUNT THE BOT JOINS AS (ADR-0049). Optional: an id, "default" (also when the
        # field is absent) or "none". "default" is the caller's most recently verified account for
        # this platform, else a company account they may use, else none — today's bot, unchanged.
        # Resolved BEFORE any DB write: an explicit account that cannot be used is a typed refusal,
        # never a row that then fails.
        bot_account_choice = body.get("bot_account")
        if bot_account_choice is not None and not isinstance(bot_account_choice, str):
            raise HTTPException(status_code=422,
                                detail="bot_account must be a bot account id, 'default' or 'none'")
        bot_account = None
        if bot_accounts is not None:
            from vexa_meeting_api.bots.bot_accounts import BotAccountRefused

            try:
                from vexa_meeting_api.bots.spawn.room_memory import room_verdict

                room = (await room_verdict(repo, platform, native_meeting_id)
                        if bot_account_choice in (None, "default") else None)

                async def _load(account):
                    return await repo.count_active_by_userdata(f"bot-account:{account['id']}")

                bot_account = await bot_accounts.resolve_for_spawn(user_id, platform, bot_account_choice,
                                                                   room=room, load=_load)
            except BotAccountRefused as e:
                raise HTTPException(status_code=e.status, detail=e.detail)
        elif bot_account_choice not in (None, "default", "none"):
            raise HTTPException(status_code=409, detail="bot accounts are not configured on this deployment")

        # THE NAME THIS PERSON'S BOT SHOWS UP AS — an explicit name on THIS request, and nothing
        # else here. `request_bot` fills in this person's default from identity out of the bot
        # context it already fetches (one hop, three readers: transcription backend, capture-signal
        # decision, bot name), and the deployment default underneath that. A FAILED LOOKUP NEVER
        # STOPS THE SPAWN: a name is a nicety, joining the call is the product.
        bot_name = body.get("bot_name")
        if bot_name is not None:
            if not isinstance(bot_name, str):
                raise HTTPException(status_code=422, detail="bot_name must be a string")
            if len(bot_name) > BOT_NAME_MAX_LEN:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"bot_name is {len(bot_name)} characters; "
                        f"the maximum is {BOT_NAME_MAX_LEN}"
                    ),
                )

        # WHICH WORKSPACE THIS MEETING BELONGS TO. Optional and additive: a caller that sends nothing
        # gets exactly the meeting it got before — its own, visible to itself alone.
        #
        # The caller's OWN membership is what makes this safe to accept from a request body. The
        # gateway resolves the api key to an identity and injects `x-user-workspaces` from that
        # identity's memberships; the body cannot forge that header. So a `workspace_id` the caller
        # does not belong to is REFUSED here rather than persisted — without the check, anyone with an
        # api key could publish a meeting into a workspace they are not in, and every member of it
        # would find a stranger's call in their list, on their meeting page and in its live
        # transcript, since `data.workspace_id` is exactly what those surfaces trust.
        #
        # A WORKER'S BOT BELONGS TO WHERE ITS CHAT IS WORKING. An agent worker carries its chat's
        # target workspace on the signed identity; with no `workspace_id` of its own, a bot it sends
        # is that workspace's meeting when the caller is a member of it — the target may be their own
        # desk, which is not a membership, and that is a private meeting as before. `personal` (or
        # `desk`) keeps any bot private explicitly.
        #
        # A MEMBER WHO MAY ONLY READ cannot put a meeting into the workspace (`workspace_write`):
        # binding publishes it to every member, which is a write. A worker's default follows the same
        # rule — a read-only target leaves the bot private rather than failing the spawn.
        workspace_id = body.get("workspace_id")
        member_of = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        may_write = writable_workspaces(request.headers)
        if isinstance(workspace_id, str) and workspace_id.strip() in PRIVATE_WORKSPACE_WORDS:
            workspace_id = None
        elif workspace_id is None:
            target = (x_user_delegation_target or "").strip()
            workspace_id = target if target and target in member_of and target in may_write else None
        elif not isinstance(workspace_id, str) or not workspace_id.strip():
            raise HTTPException(
                status_code=422, detail="'workspace_id' must be a non-empty string")
        else:
            workspace_id = workspace_id.strip()
            if workspace_id not in member_of:
                raise HTTPException(
                    status_code=403, detail=f"not a member of workspace '{workspace_id}'")
            require_writable(workspace_id, request.headers)
        shared_bot_workspace(request, workspace_id)

        # 0.12 request shapes (`en-US`, `EN`, `English`) are read as the code they name — 0.12
        # forwarded `language` untouched, so its callers never saw a 422 for them.
        spawn_language, language_note = legacy_spawn_language(
            body.get("language"), body.get("allowed_languages"))
        if language_note:
            logging.getLogger(__name__).info("legacy_spawn_language: %s", language_note)
        try:
            try:
                meeting = await request_bot(
                    repo,
                    runtime,
                    authority=authority,
                    user_id=user_id,
                    platform=platform,
                    native_meeting_id=native_meeting_id,
                    bot_name=bot_name,
                    passcode=passcode,
                    meeting_url=meeting_url,
                    teams_base_host=teams_base_host,
                    # transcription-language.v1 SpawnFields: request_bot checks them first and resolves
                    # them against the person's and the deployment's defaults.
                    language=spawn_language,
                    allowed_languages=body.get("allowed_languages"),
                    task=body.get("task"),
                    transcription_tier=body.get("transcription_tier", "realtime"),
                    recording_enabled=_resolve_recording_enabled(body.get("recording_enabled")),
                    transcribe_enabled=transcribe_enabled,
                    voice_agent_enabled=voice_agent_enabled,
                    automatic_leave=_resolve_automatic_leave(body.get("automatic_leave")),
                    # P3c — continue_meeting is accepted off the OPEN api.v1 request body (MeetingCreate
                    # has no additionalProperties:false), so the wire is not rejected; documenting it as
                    # a public typed field needs a vN+1 (contract change) — see the bot_spawn README.
                    continue_meeting=bool(body.get("continue_meeting", False)),
                    workspace_id=workspace_id,
                    max_concurrent=max_concurrent,
                    webhook_url=x_user_webhook_url,
                    webhook_secret=x_user_webhook_secret,
                    webhook_events=webhook_events,
                    transcript_stream_purge=transcript_stream_purge,
                    redis_grant=redis_grant,
                    speaker_name=speaker_name,
                    call_invocation=prepared_call.invocation if prepared_call else None,
                    call_data=prepared_call.data if prepared_call else None,
                    bot_account=bot_account,
                    bot_account_choice=bot_account_choice,
                    room_principal=room_principal,
                    # Only a person's own API key waits in the queue: admit asks identity whether
                    # that key is still live, by its id. A worker's delegation, or a request with no
                    # key id, is answered 429 as without the queue.
                    queue_when_full=not identity_token.is_delegated(request.headers),
                    key_id=identity_token.key_id_of(request.headers),
                    chat_notice=chat_notice,
                    chat_stop_words=chat_stop_words,
                )
            except Exception:
                # The room exists before the meeting does; a spawn refused or failed takes it away.
                if prepared_call is not None:
                    from vexa_meeting_api.meeting.calls import discard_call
                    await discard_call(calls, prepared_call)
                raise
            if prepared_call is not None:
                from vexa_meeting_api.meeting.calls import record_meeting
                await record_meeting(calls, prepared_call, int(meeting["id"]))
            if room_principal is not None:
                logging.getLogger(__name__).info(
                    "room bot: meeting=%s keyed to payer=%s for principal=%s workspace=%s",
                    meeting.get("id"), user_id, room_principal["principal"],
                    room_principal["principal_workspace"])
        except (LanguageRefused, MeetingHostRefused) as e:
            raise HTTPException(status_code=422, detail=str(e))
        except SharedLoginRefused as e:
            raise HTTPException(status_code=403, detail=str(e))
        except TranscriptionNotConfigured as e:
            raise HTTPException(status_code=503, detail=str(e))
        except AuthSessionNotConfigured as e:
            # Deployment misconfiguration (BOT_AUTHENTICATED without a complete userdata store) —
            # a service-side 503 like the transcription gate, never a silent anonymous join.
            log_event("bot_spawn_auth_session_not_configured", audience="system", level="error",
                      span="bots.create", fields={"reason": str(e)})
            raise HTTPException(status_code=503, detail=AUTH_SESSION_SENTENCE)
        except AuthSessionBusy as e:
            # One stored session, one live bot: the second concurrent authenticated spawn is
            # refused naming the conflicting meeting (per-identity serialization, #725).
            raise HTTPException(status_code=409, detail=str(e))
        except ServiceAuthorityDenied as e:
            # `code` and `reason` are for a program to branch on; `message` and `action_url` are
            # for whoever has to DO something about it. This service authors neither of the second
            # pair — it carries what the deciding service said, so a deployment can change what it
            # tells people without an OSS release, and a deployment that says nothing is unchanged
            # (both fields OMITTED, never null).
            #
            # `reason` is passed through WHATEVER it says. There is no allow-list here and there
            # must not be one: a reason this build has never heard of still reaches the caller
            # intact, because the alternative is a refusal that no surface can explain.
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "service_not_allowed",
                    "reason": e.reason,
                    "decision_id": e.decision_id,
                    **e.caller_fields(),
                },
            )
        except ServiceAuthorityUnavailable:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "service_authority_unavailable",
                    "reason": "service_authority_unavailable",
                },
            )
        except MeetingStopped as e:
            # The user's stop wins over this spawn — either it raced the workload creation, or the
            # request asked to CONTINUE a stopped meeting. 409 (conflicting state), not 5xx: nothing
            # is broken, and the detail names the request that works.
            raise HTTPException(status_code=409, detail=str(e))
        except DuplicateMeeting as e:
            raise HTTPException(status_code=409, detail=str(e))
        except StartsBusy as e:
            raise HTTPException(status_code=503, detail=str(e), headers={"Retry-After": "5"})
        except (MaxBotsExceeded, QuotaExceeded) as e:
            raise HTTPException(status_code=429, detail=str(e) or "Bot concurrency limit reached")
        except SpawnFailed as e:
            raise HTTPException(status_code=502, detail=str(e))

        if meeting.get("status") == "queued":
            # Over the account's ceiling with the admission queue on: accepted, not started. The
            # answer carries the queue entry (position, expected admit time, deadline).
            _announce_queued(meeting)
            return JSONResponse(status_code=202, content=meeting)
        _announce_requested(meeting)
        return JSONResponse(status_code=201, content=meeting)

    return router
