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

import logging
from dataclasses import replace
from typing import Awaitable, Callable, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound import identity_token
from vexa_meeting_api.doors.inbound.regime import require_person_or_granted, shared_bot_workspace
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.record.meeting_link import nextcloud_talk_token
from vexa_meeting_api.bots.authority import (
    ServiceAuthorityDenied,
    ServiceAuthorityUnavailable,
)
from vexa_meeting_api.bots.spawn.errors import (
    ChatConsentRefused, ParticipantAudioRefused, ParticipantAudioUnknown, RoomStillLeaving,
)
from vexa_meeting_api.bots.spawn.meeting_host import MeetingHostRefused
from vexa_meeting_api.bots.spawn.ports import (
    DuplicateMeeting,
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
from vexa_meeting_api.bots.spawn.invocation import NO_MEETING_URL_PLATFORMS, SPAWNABLE_PLATFORMS
from vexa_meeting_api.bots.transcription_language import LanguageRefused, legacy_spawn_language
from vexa_meeting_api.bots.spawn.request_bot import request_bot
from vexa_meeting_api.bots.spawn.request_options import (
    chat_consent_fields,
    chat_leave_out_field,
    chat_notice_first_field,
    read_bot_account_choice, read_bot_name, read_caller, read_webhook_events, read_workspace,
    resolve_automatic_leave, resolve_max_concurrent, resolve_participant_audio, resolve_recording_enabled,
    resolve_transcribe_enabled,
    resolve_voice_agent_enabled,
)
from vexa_meeting_api.bots.spawn.request_target import check_address, read_body, read_target, resolve_target
from vexa_meeting_api.bots.spawn.requested_notice import RequestedNotice
from vexa_meeting_api.bots.spawn.shared_login import SharedLoginRefused, platform_is_off
from vexa_meeting_api.bots.spawn.source import SourceGrantFailed, SourceRefused, offered, read_source
from vexa_meeting_api.bots.spawn.steps import (
    CALL_PLATFORM, VOICE_NOTE_PLATFORM, construct_meeting_url, resolve_bot_account,
)


def build_router(
    repo: MeetingRepo,
    runtime: RuntimeClient,
    authority=None,
    *,
    transcript_stream_purge: "Optional[Callable[[int], Awaitable[None]]]" = None,
    redis_grant: "Optional[Callable[[str, int, int], Awaitable[str]]]" = None,
    calls=None,
    bot_accounts=None,
    system_webhook_sink=None,
    source_grants=None,
) -> APIRouter:
    """The bot-spawn routes over the injected ``MeetingRepo`` + ``RuntimeClient`` + authority ports."""
    router = APIRouter()
    notice = RequestedNotice(system_webhook_sink)

    # A worker dispatched without a person does not put a bot into a meeting (`regime.py`) — unless
    # it is a routine its person granted `bot.request` when they made it.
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
        caller = read_caller(request, x_user_id)
        user_id, room_principal = caller.user_id, caller.room_principal
        body = await read_body(request)
        target = read_target(body)
        # A call is a room on this deployment's LiveKit server, or one the person names on their own.
        # On ours: no URL, an id we mint, and
        # the room created (with its transcription notice) before the row and the listener exist.
        prepared_call = None
        if target.platform == CALL_PLATFORM:
            from vexa_meeting_api.meeting.calls import (
                CallsMisconfigured, CallsNotDeployed, OwnServerUnavailable, prepare_call, prepare_own_room,
            )
            own_room = body.get("livekit_room")
            # The key pair is the person's: somebody else in their workspace does not reach it through them.
            if own_room is not None and room_principal is not None:
                raise HTTPException(status_code=403, detail="only its owner may use a saved LiveKit server")
            try:
                prepared_call = await prepare_own_room(
                    bot_accounts.broker if bot_accounts is not None else None, user_id=user_id, room=own_room,
                    transcribe=body.get("transcribe"),
                ) if own_room is not None else await prepare_call(calls, user_id=user_id, session_id=body.get("session_id"),
                                                   transcribe=body.get("transcribe"))
            except CallsNotDeployed as e:
                raise HTTPException(status_code=503, detail={"error": "calls_not_deployed", "message": str(e)})
            except OwnServerUnavailable as e:
                raise HTTPException(status_code=503, detail={"error": "own_server_unavailable", "message": str(e)})
            except CallsMisconfigured as e:
                log_event("bot_spawn_calls_misconfigured", audience="system", level="error", span="bots.create",
                          fields={"setting": e.setting, "minimum": e.minimum})
                raise HTTPException(status_code=503, detail=str(e))
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e))
            target = replace(target, native_meeting_id=prepared_call.native_meeting_id)
            # AN UNTRANSCRIBED CALL STARTS NO TRANSCRIBER (a private or incognito chat's call): no
            # listener joins the room, so nothing captures its audio, and no meeting row keeps a
            # trace of it. The room alone is the call; it closes on its own when it empties.
            if not prepared_call.transcribed:
                return JSONResponse(status_code=201, content={
                    "id": None, "platform": CALL_PLATFORM,
                    "native_meeting_id": target.native_meeting_id,
                    "status": "active", "transcribed": False, "data": {"call": prepared_call.data},
                })
        # Everything from here to the spawn may still refuse the request; the call's room, made above, goes with it.
        try:
            target = resolve_target(target)
            check_address(target)
            platform, native_meeting_id, meeting_url = target.platform, target.native_meeting_id, target.meeting_url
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
            # only the full URL says WHICH deployment to join).
            if (platform not in (VOICE_NOTE_PLATFORM, CALL_PLATFORM) and platform not in NO_MEETING_URL_PLATFORMS
                    and not meeting_url
                    and construct_meeting_url(platform, native_meeting_id) is None):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"unsupported platform '{platform}' without a meeting_url — "
                        "use google_meet/teams, or provide meeting_url "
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

            # An official source is used or refused, never replaced by a browser bot.
            try:
                source = read_source(body.get("source"), platform, offered(source_grants))
            except SourceRefused as e:
                raise HTTPException(status_code=422, detail=str(e))
            transcribe_enabled = resolve_transcribe_enabled(body.get("transcribe_enabled"))
            chat_notice, chat_stop_words = chat_consent_fields(
                body.get("chat_notice"), body.get("chat_stop_words"), platform, source=source)
            chat_notice_first = chat_notice_first_field(body.get("chat_notice_first"), chat_notice, platform)
            chat_leave_out_words = chat_leave_out_field(
                body.get("chat_leave_out_words"), platform=platform, notice_first=chat_notice_first,
                stop_words=chat_stop_words, recording=body.get("recording_enabled"))
            voice_agent_enabled = resolve_voice_agent_enabled(body.get("voice_agent_enabled"))
            participant_audio = resolve_participant_audio(
                body.get("participant_audio"), platform,
                own_key=room_principal is None and not identity_token.is_delegated(request.headers))
            if prepared_call is not None:
                # A call's transcription is the room's notice: one source, set when the room was made.
                transcribe_enabled = prepared_call.transcribed

            # Before any row: an account that cannot be used is a refusal, never a row that then fails.
            bot_account_choice = read_bot_account_choice(body)
            from vexa_meeting_api.bots.bot_accounts import BotAccountRefused

            try:
                bot_account = await resolve_bot_account(
                    repo, bot_accounts, user_id, platform, native_meeting_id, bot_account_choice)
            except BotAccountRefused as e:
                raise HTTPException(status_code=e.status, detail=e.detail)

            bot_name = read_bot_name(body)
            workspace_id = read_workspace(request, body, x_user_workspaces, x_user_delegation_target)
            shared_bot_workspace(request, workspace_id)

            # 0.12 request shapes (`en-US`, `EN`, `English`) are read as the code they name — 0.12
            # forwarded `language` untouched, so its callers never saw a 422 for them.
            spawn_language, language_note = legacy_spawn_language(
                body.get("language"), body.get("allowed_languages"))
            if language_note:
                logging.getLogger(__name__).info("legacy_spawn_language: %s", language_note)
        except Exception:
            if prepared_call is not None:
                from vexa_meeting_api.meeting.calls import discard_call
                await discard_call(calls, prepared_call)
            raise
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
                    passcode=target.passcode,
                    meeting_url=meeting_url,
                    teams_base_host=target.teams_base_host,
                    # transcription-language.v1 SpawnFields: request_bot checks them first and resolves
                    # them against the person's and the deployment's defaults.
                    language=spawn_language,
                    allowed_languages=body.get("allowed_languages"),
                    task=body.get("task"),
                    transcription_tier=body.get("transcription_tier", "realtime"),
                    recording_enabled=chat_leave_out_words is None and resolve_recording_enabled(body.get("recording_enabled")),
                    transcribe_enabled=transcribe_enabled,
                    voice_agent_enabled=voice_agent_enabled,
                    automatic_leave=resolve_automatic_leave(body.get("automatic_leave")),
                    # P3c — continue_meeting is accepted off the OPEN api.v1 request body (MeetingCreate
                    # has no additionalProperties:false), so the wire is not rejected; documenting it as
                    # a public typed field needs a vN+1 (contract change) — see the folder's README.
                    continue_meeting=bool(body.get("continue_meeting", False)),
                    workspace_id=workspace_id,
                    max_concurrent=resolve_max_concurrent(x_user_limits),
                    webhook_url=x_user_webhook_url,
                    webhook_secret=x_user_webhook_secret,
                    webhook_events=read_webhook_events(x_user_webhook_events),
                    transcript_stream_purge=transcript_stream_purge,
                    redis_grant=redis_grant,
                    speaker_name=target.speaker_name,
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
                    chat_notice_first=chat_notice_first,
                    chat_stop_words=chat_stop_words,
                    chat_leave_out_words=chat_leave_out_words,
                    participant_audio=participant_audio,
                    source={"kind": source} if source else None,
                    source_grants=source_grants,
                )
            except Exception:
                # The room exists before the meeting does; a spawn refused or failed takes it away.
                if prepared_call is not None:
                    from vexa_meeting_api.meeting.calls import discard_call
                    await discard_call(calls, prepared_call)
                raise
            if prepared_call is not None:
                from vexa_meeting_api.meeting.calls import record_meeting
                # Whether the room carries its meeting's id: a caller that binds the call by it can
                # tell an unnamed room from a named one.
                meeting = {**meeting, "room_named": await record_meeting(calls, prepared_call, int(meeting["id"]))}
            if room_principal is not None:
                logging.getLogger(__name__).info(
                    "room bot: meeting=%s keyed to payer=%s for principal=%s workspace=%s",
                    meeting.get("id"), user_id, room_principal["principal"],
                    room_principal["principal_workspace"])
        except (LanguageRefused, MeetingHostRefused, ChatConsentRefused, ParticipantAudioRefused) as e:
            raise HTTPException(status_code=422, detail=str(e))
        except ParticipantAudioUnknown as e:
            raise HTTPException(status_code=503, detail=str(e), headers={"Retry-After": "5"})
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
        except RoomStillLeaving as e:
            raise HTTPException(status_code=409, detail=str(e),
                                headers={"Retry-After": str(RoomStillLeaving.RETRY_AFTER_S)})
        except DuplicateMeeting as e:
            raise HTTPException(status_code=409, detail=str(e))
        except StartsBusy as e:
            raise HTTPException(status_code=503, detail=str(e), headers={"Retry-After": "5"})
        except (MaxBotsExceeded, QuotaExceeded) as e:
            raise HTTPException(status_code=429, detail=str(e) or "Bot concurrency limit reached")
        except SourceGrantFailed as e:
            raise HTTPException(status_code=502, detail={"code": e.code, "message": str(e)})
        except SpawnFailed as e:
            raise HTTPException(status_code=502, detail=str(e))

        if meeting.get("status") == "queued":
            # Over the account's ceiling with the admission queue on: accepted, not started. The
            # answer carries the queue entry (position, expected admit time, deadline).
            notice.queued(meeting)
            return JSONResponse(status_code=202, content=meeting)
        notice.requested(meeting)
        return JSONResponse(status_code=201, content=meeting)

    return router
