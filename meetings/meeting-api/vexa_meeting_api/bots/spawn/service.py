"""The ``POST /bots`` flow — port of the parent ``meetings.request_bot`` (P2 core + P3 control-plane).

P3 added (all behind the same injected ports, so the flow still runs offline):
  * **continue_meeting** (P3c) — when the prior meeting for (platform, native_id) is TERMINAL,
    reuse the SAME meeting row + create a NEW ``MeetingSession`` instead of a fresh meeting (the
    409 only fires for a CONCURRENT, still-active prior meeting). Transcripts/recordings stay keyed
    by the meeting row, so a continued run preserves them.
  * **max-bots** (P3e) — a per-user concurrency pre-check: count the user's ACTIVE bots (excluding
    infra ``browser_session``) and reject the N+1th with 429 BEFORE spawning; the runtime kernel's
    own ``QuotaExceeded`` remains the defense-in-depth backstop.

The flow (parent ``meetings.py`` lines ~1010-1403, reduced to the standard-bot branch):
  1. construct the meeting URL (or use the supplied one),
  2. dedup — 409 if the user already has an active/requested meeting for (platform, native_id),
  2b. max-bots — 429 if the user is at their per-user concurrency cap (P3e),
  2c. continue_meeting — reuse a TERMINAL prior meeting row + add a session (P3c),
  3. insert the ``Meeting`` row (status ``requested``) → meeting_id (unless reusing one),
  4. mint the MeetingToken + build the ``invocation.v1`` invocation (BOT_CONFIG),
  5. spawn the meeting-bot workload over ``runtime.v1`` (``RuntimeClient.create_workload``),
  6. eager-create the ``MeetingSession`` keyed by the bot's ``connectionId`` (== session_uid),
  7. write the kernel workload id back as ``bot_container_id``,
  8. return the ``api.v1`` ``MeetingResponse`` (now listing its ``sessions``).
"""
from __future__ import annotations

import os
import uuid
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots import transcription_language as tlang
from vexa_meeting_api.bots.authority import AllowAllServiceAuthority
from vexa_meeting_api.bots.spawn import admission, admission_queue, admission_recheck
from vexa_meeting_api.bots.spawn.bot_context import (
    bot_name_from_context, capture_signal_from_context, fetch_bot_context as _fetch_bot_context,
    transcription_from_context,
)
from vexa_meeting_api.bots.spawn.errors import (
    AuthSessionBusy, DuplicateMeeting, MaxBotsExceeded, MeetingStopped, StartsBusy,
)
from vexa_meeting_api.bots.spawn.invocation import (
    build_invocation, build_workload_spec, max_active_env, mint_meeting_token,
)
from vexa_meeting_api.bots.spawn.meeting_host import allowance_entries, check_meeting_url_async
from vexa_meeting_api.bots.spawn.planned_claim import claim_window
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps import (
    CALL_PLATFORM, VOICE_NOTE_PLATFORM, HotChoice, RunFacts, SignIn, SpawnRequest, apply_join_passcode,
    ask_authority, bot_redis_url, choose_hot_launch, construct_meeting_url, continued_row,
    delete_stale_workloads, launch_workload, may_queue, meeting_response, meeting_to_continue, new_row,
    queue_request, refuse_busy_session, refuse_if_stopped, resolve_bot_account, resolve_teams_base_host,
    respawned_row, sign_in, start_on_empty_stream, take_seat, teams_id_needs_meeting_url,
    tear_down_if_stopped, transcription_backend, transcription_language,
)
from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream
from vexa_meeting_api.bots.workloads import QuotaExceeded, RuntimeClient
from vexa_meeting_api.machinery.infra.logs import log_event

# Re-exported here (defined in ports.py to avoid an adapters→service circular import) so callers that
# already do ``from .service import DuplicateMeeting`` (the router) keep working.
__all__ = [
    "request_bot",
    "construct_meeting_url",
    "apply_join_passcode",
    "resolve_teams_base_host",
    "teams_id_needs_meeting_url",
    "DuplicateMeeting",
    "MeetingStopped",
    "LOBBY_BUDGET_MS",
    "DEFAULT_LOBBY_BUDGET_S",
    "lobby_budget_ms",
]

# The waiting-room budget the control plane ISSUES to every bot it spawns (``automatic_leave
# .waitingRoomTimeout``): how long the bot may sit in a lobby, silently polling, before it gives up
# and reports its own ``awaiting_admission_timeout``. It is a DEADLINE WE WROTE, so every window the
# control plane measures a not-yet-admitted bot against must outlast it — the reconcile sweep derives
# its pre-active grace from this budget (``lifecycle.reconcile.default_preactive_grace``) rather
# than carrying a second, independently-drifting number (#862).
#
# 15 minutes by default (#1208): an auto-joined bot is dispatched BEFORE the scheduled start
# (``AUTO_JOIN_LEAD_S``), so it reaches the lobby before a human host is there to admit it — the
# budget has to cover the human's lateness, not just the click. The prior 10-minute budget is
# exactly the ~10.4-minute banding the admission-timeout failure class shows in prod (#267): bots
# were dying ON the deadline we handed them, which is a budget too small, not a join defect.
DEFAULT_LOBBY_BUDGET_S = 900
LOBBY_BUDGET_MS = DEFAULT_LOBBY_BUDGET_S * 1000


def lobby_budget_ms() -> int:
    """The lobby budget (ms) this deployment issues — ``VEXA_LOBBY_BUDGET_S``, default 900.

    Read at CALL time, never frozen at import, so every window derived from it (the reconcile
    sweep's pre-active grace) sees the same value the spawn path issues even when the env is set
    after import. Unparseable or non-positive values fall back to the default rather than issuing a
    deadline of zero — a bot given a zero budget gives up before it has knocked."""
    raw = os.getenv("VEXA_LOBBY_BUDGET_S")
    if raw is None or not raw.strip():
        return DEFAULT_LOBBY_BUDGET_S * 1000
    try:
        seconds = float(raw)
    except ValueError:
        return DEFAULT_LOBBY_BUDGET_S * 1000
    if seconds <= 0:
        return DEFAULT_LOBBY_BUDGET_S * 1000
    return int(seconds * 1000)


def _voice_note_limits() -> tuple[int, int]:
    """(cap, idle timeout) in seconds — read lazily: the voice_notes module imports this package."""
    from vexa_meeting_api.outputs.voice_notes import idle_timeout_sec, max_duration_sec

    return max_duration_sec(), idle_timeout_sec()


def _log_over_the_ceiling(user_id: int, cap: Optional[int]) -> None:
    log_event("bot_spawn_max_bots_exceeded", audience="user", level="warning", span="bots.create",
              user_id=user_id, fields={"cap": cap})


async def request_bot(
    repo: MeetingRepo,
    runtime: RuntimeClient,
    *,
    authority=None,
    user_id: int,
    platform: str,
    native_meeting_id: str,
    bot_name: Optional[str] = None,
    passcode: Optional[str] = None,
    meeting_url: Optional[str] = None,
    teams_base_host: Optional[str] = None,
    language: Optional[str] = None,
    allowed_languages: Optional[list] = None,
    task: Optional[str] = None,
    transcription_tier: str = "realtime",
    recording_enabled: bool = False,
    transcribe_enabled: bool = True,
    automatic_leave: Optional[dict] = None,
    continue_meeting: bool = False,
    # POST /bots `voice_agent_enabled` (#1866): the bot may speak in the call. Off unless asked for.
    voice_agent_enabled: bool = False,
    # The start of a plan whose time has come (the auto-join sweep): it serves that plan's occurrence.
    for_plan: bool = False,
    max_concurrent: Optional[int] = None,
    redis_url: Optional[str] = None,
    meeting_api_url: Optional[str] = None,
    token_secret: Optional[str] = None,
    # Defines the bot's own Redis user and returns the URL it connects with (bot_spawn.
    # workload_redis). None hands the bot ``redis_url`` (the in-process harness, and a deployment's
    # explicit REDIS_WORKLOAD_ACL=shared).
    redis_grant: "Optional[Callable[[str, int], Awaitable[str]]]" = None,
    # Per-user webhook config (the gateway forwards it from identity's /internal/validate). Persisted
    # into meeting.data so the lifecycle callback delivers status_change events with no users-table read.
    webhook_url: Optional[str] = None,
    webhook_secret: Optional[str] = None,
    webhook_events: Optional[dict] = None,
    # THE MEETING'S WORKSPACE, decided at spawn. A bot requested from inside a workspace makes the
    # WORKSPACE's meeting, not the requester's private one: `data.workspace_id` is the single fact
    # every member-facing surface reads (`list_meetings`' third access branch, `GET /meetings/{id}`,
    # the live SSE, the status fan-out, the write-up's recipients). Before this, an ad-hoc spawn had
    # no way to say which workspace it belonged to — `POST /bots` took no such field and nothing
    # called `POST /meetings/{platform}/{native}/workspace` — so every ad-hoc meeting was owner-only
    # by construction and a member "could not see the call" in their own terminal.
    #
    # Written on the FRESH-INSERT path only. `continue_meeting` reopens a row that already carries
    # whatever bind it was created with, and re-binding it here would let a later spawn move
    # somebody else's meeting between workspaces on a path that never asked about membership.
    workspace_id: Optional[str] = None,
    # Fresh-meeting stream hygiene: purge tc:meeting:{new_row_id} on a FRESH insert so a new meeting
    # never inherits a prior generation's transcript (a reused row id after a DB reset would otherwise
    # carry a stale session_end → "Meeting ended" before the first word). Injected (redis-backed in
    # prod, None in tests/offline). NOT called on continue_meeting — that reuse KEEPS the stream.
    transcript_stream_purge: "Optional[Callable[[int], Awaitable[None]]]" = None,
    # A voice note (#1783): the name its words are attributed to. Read only when the platform is
    # voice_note.
    speaker_name: Optional[str] = None,
    # A call (#1783): the listener's invocation.v1 `call` block and the meeting's `data.call`,
    # prepared by the calls module (the room already exists). Read only when the platform is
    # vexa_call.
    call_invocation: Optional[dict] = None,
    call_data: Optional[dict] = None,
    # THE BOT ACCOUNT this bot joins as (bot_accounts, ADR-0049): the account the router resolved
    # for this person and platform, or None for today's bot (a guest, or the deployment-wide
    # BOT_AUTHENTICATED session). With one, the bot is authenticated, restores the account's profile
    # from meeting-api (sessionRestoreUrl) instead of the userdata store, writes it back to the
    # account, and is serialized per account (`auth_userdata_path` = "bot-account:<id>").
    bot_account: Optional[dict] = None,
    # The caller's own ``bot_account`` choice (an id, "default", "none" or None). Only "none" matters
    # here: the person asked for a guest bot, so a failed guest is never retried with an account.
    bot_account_choice: Optional[str] = None,
    # A ROOM'S BOT (D2): ``{"principal", "principal_workspace"}`` when a room's turn — a workspace
    # principal — asked for it. The row is keyed to the account that pays (``user_id``), and this
    # records that it is the room's: ``data.room_principal`` (collector.share_access.ROOM_PRINCIPAL),
    # so no personal credential of the payer's is its owner. A continued meeting is reopened only
    # when it is the same principal's (or, with none, nobody's room meeting).
    room_principal: Optional[dict] = None,
    # A GOOGLE MEET RESPAWN (lifecycle/meet_respawn.py): the row of a meeting whose last bot Meet
    # refused. The next bot starts on THAT row — a new session and workload, no dedup, no insert,
    # no cap (the meeting is already one of the person's bots) — and the row stays `joining`.
    respawn_of: Optional[dict] = None,
    # Nodes the refused attempts ran on; the runtime prefers others (WorkloadSpec.avoidNodes).
    avoid_nodes: Optional[list] = None,
    # THE ADMISSION QUEUE (bot_spawn/admission_queue.py). ``queue_when_full``: a new meeting over the
    # account's ceiling is written as a ``queued`` row and answered as such, when identity's limits
    # turn the queue on (POST /bots only). ``admit_queued``: the queued row this start runs on; its
    # seat is counted under the account lock and the row moves to ``requested`` only if one is free.
    queue_when_full: bool = False,
    admit_queued: Optional[dict] = None,
    # The caller's API key id (gateway-identity.v1 ``key_id``, never the key), recorded on a queued
    # request so admit can ask identity whether that key is still live. No id: never queued.
    key_id: Optional[int] = None,
) -> dict:
    """Run the spawn flow and return a MeetingResponse-shaped dict.

    Raises ``DuplicateMeeting`` (409), ``MaxBotsExceeded`` / ``QuotaExceeded`` (429), or
    ``SpawnFailed`` (502/failed).

    ``continue_meeting`` (P3c): if the prior meeting for (platform, native_id) is TERMINAL, reuse
    that row + add a new session instead of creating a fresh meeting. ``max_concurrent`` (P3e): the
    per-user cap — the spawn is rejected if the user already has that many ACTIVE bots. A cap
    ``<= 0`` means the quota is DEPLETED (every spawn rejected) — 0 is never "unlimited"; ``None``
    means no cap was provided, so no pre-check.
    """
    authority = authority or AllowAllServiceAuthority()
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn
    # 0. The meeting tier of the transcription language (transcription-language.v1), checked before
    #    anything else: a refused value raises ``LanguageRefused`` (the router's 422) with no lookup,
    #    row or workload behind it.
    meeting_language = tlang.spawn_tier(language, allowed_languages)
    # A voice note has no meeting to join and no page to record from: no URL, no recording, no
    # lobby. Its audio arrives over the voice-note socket instead (voice_notes).
    is_voice_note = platform == VOICE_NOTE_PLATFORM
    # A call has no page either: its audio is the LiveKit room's tracks (calls).
    is_call = platform == CALL_PLATFORM
    no_page = is_voice_note or is_call
    if is_call:
        recording_enabled = False
        if call_invocation is None or call_data is None:
            raise ValueError("a vexa_call is spawned with its prepared call block")
    if is_voice_note:
        recording_enabled = False
        voice_note_cap, voice_note_idle = _voice_note_limits()
    # 1. URL. A caller-supplied URL is held to the meeting host rule here, on every spawn path
    #    (POST /bots and the calendar auto-join), before any DB write: its host belongs to the
    #    platform and resolves to a public or operator-listed address (meeting_host). A refusal is
    #    MeetingHostRefused (POST /bots → 422). A constructed URL is built on a fixed platform host.
    if meeting_url and not no_page:
        await check_meeting_url_async(platform, meeting_url)
    constructed_url = None if no_page else (meeting_url or construct_meeting_url(
        platform, native_meeting_id, teams_base_host=teams_base_host
    ))
    # The address the BOT gets, which is not the address we STORE: the passcode rides on the join
    # URL (Teams' own `?p=`) and stays off `data.constructed_meeting_url`, which every
    # MeetingResponse reads back. Both derive from the same constructed URL, so they address the
    # same meeting — they differ only in carrying the credential (#892 A1/A4).
    join_url = apply_join_passcode(platform, constructed_url, passcode)

    # 1a. HOT BOTS (bot_hot): the join code, page capture code and values this launch runs, from the
    #     signed rollout — on every spawn path (POST /bots, calendar auto-join, a Meet respawn). None: hot
    #     bots are off, there is no rollout, or it says off; the bot runs its image and nothing is sent.
    hot = HotChoice() if no_page else await choose_hot_launch(
        repo, user_id=user_id, platform=platform, native_meeting_id=native_meeting_id, workspace_id=workspace_id)

    # 1b. What identity says about this account, and what the bot transcribes with. Refused here, before
    #     any row: a row left behind would answer the retry with 409.
    bot_context = await _fetch_bot_context(user_id)
    # THE CAP THIS SPAWN COUNTS AGAINST (bot_spawn/admission.py): the caller's, unless identity's
    # bot_limits turn admission on. Before any row exists, so a refusal leaves nothing behind.
    if admit_queued is not None:
        # A queued start is counted against the account's cap as it is NOW, read from this same
        # bot-context, never the one captured when it was queued. An unreadable cap keeps it queued.
        max_concurrent = admission_queue.account_cap(bot_context)
        if max_concurrent is None:
            raise admission.AdmissionUnavailable("the account's bot cap is unavailable; still queued")
    max_concurrent = (await admission.admit(bot_context, max_concurrent, user_id=user_id, repo=repo)).cap
    backend = await transcription_backend(
        transcription_from_context(bot_context), transcribe=transcribe_enabled, user_id=user_id)
    # O-TEL-1 fixture collection, resolved from the SAME best-effort lookup (one hop, two readers).
    # Default ON: only an explicit false from identity stops the tape.
    capture_signal_enabled = capture_signal_from_context(bot_context)
    # THE NAME THIS PERSON'S BOT SHOWS UP AS — third reader of the same one hop. Precedence is
    # auto-join's, unchanged: an explicit name on THIS request, then this person's default from
    # identity, then the deployment's (applied at `build_invocation` below). An explicit name wins
    # without identity being consulted about it at all — the answer could not change anything.
    if not bot_name:
        bot_name = bot_name_from_context(bot_context)
    # THE LANGUAGE THE BOT TRANSCRIBES IN — fourth reader of the same hop. Whole-setting precedence:
    # this request, then this person's default, then the deployment's, then auto. Every spawn path
    # reaches here (POST /bots from the API, the terminal, the MCP and an invite-by-email flow; the
    # calendar sweep calls this function directly), so none of them carries its own copy of the rule.
    spoken = await transcription_language(repo, bot_context, meeting_language, user_id=user_id)

    # 1c. Who the bot joins as.
    signed_in = SignIn() if no_page else sign_in(bot_account, respawn=respawn_of is not None)

    ask = SpawnRequest(
        user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
        recording_enabled=recording_enabled, transcribe_enabled=transcribe_enabled,
        continue_meeting=continue_meeting, voice_agent_enabled=voice_agent_enabled, workspace_id=workspace_id,
        webhook_url=webhook_url, webhook_secret=webhook_secret, webhook_events=webhook_events,
        call_data=call_data, voice_note_max_sec=voice_note_cap if is_voice_note else None,
        room_principal=room_principal, respawn_of=respawn_of, avoid_nodes=avoid_nodes,
        queue_when_full=queue_when_full, admit_queued=admit_queued, key_id=key_id,
    )

    # 2. The row this run continues, if any, and the operator's answer for the run.
    reused_row = await meeting_to_continue(repo, ask)
    await refuse_busy_session(repo, signed_in, reused_row, user_id=user_id)
    connection_id = str(uuid.uuid4())
    admitted = await ask_authority(
        repo, authority, ask, session_uid=connection_id, transcription_provider=backend.provider,
        reused=reused_row, bot_context=bot_context, cap=max_concurrent)

    # The Meet respawn block a qualifying first spawn starts with (lifecycle/meet_respawn.py).
    respawn_block = (
        meet_respawn.initial_block({
            "bot_name": bot_name, "language": language, "allowed_languages": allowed_languages,
            "task": task, "transcription_tier": transcription_tier, "automatic_leave": automatic_leave,
        }, rule=(bot_context or {}).get(meet_respawn.POLICY_KEY), account_choice=bot_account_choice)
        if respawn_of is None and not no_page and meet_respawn.qualifies(
            platform, signed_in.authenticated, hot.record)
        else None
    )
    facts = RunFacts(language=spoken, provider=backend.provider, authority=admitted.record,
                     signed_in=signed_in, respawn_block=respawn_block, hot_record=hot.record, hot_used=hot.used)

    # 3. Write the row. A respawn's meeting is already counted; a continued one is counted again.
    if respawn_of is not None:
        await repo.merge_meeting_data(respawn_of["id"], respawned_row(facts, respawn_of))
        row = respawn_of
    elif reused_row is not None:
        try:
            row = await repo.reopen_meeting(
                meeting_id=reused_row["id"], user_id=user_id, max_concurrent=max_concurrent,
                data_patch=continued_row(ask, facts, reused_row), session_uid=connection_id,
            )
        except MaxBotsExceeded:
            _log_over_the_ceiling(user_id, max_concurrent)
            raise
    else:
        meeting_data = new_row(ask, facts, constructed_url)
        claim = {} if for_plan else claim_window(
            (automatic_leave or {}).get("waitingRoomTimeout"), lobby_budget_ms())
        try:
            if admitted.account_full:
                raise MaxBotsExceeded(user_id, max_concurrent)
            row = await take_seat(repo, ask, meeting_data, session_uid=connection_id,
                                  cap=max_concurrent, claim=claim)
        except MaxBotsExceeded:
            if may_queue(ask, bot_context):
                return await queue_request(
                    repo, ask, meeting_data, cap=max_concurrent, claim=claim,
                    replay=admission_queue.replay_of({
                        "bot_name": bot_name, "passcode": passcode, "meeting_url": meeting_url,
                        "teams_base_host": teams_base_host, "language": language,
                        "allowed_languages": allowed_languages, "task": task,
                        "transcription_tier": transcription_tier,
                        "recording_enabled": recording_enabled,
                        "transcribe_enabled": transcribe_enabled,
                        "automatic_leave": automatic_leave,
                        "bot_account_choice": bot_account_choice, "key_id": key_id,
                    }),
                )
            _log_over_the_ceiling(user_id, max_concurrent)
            raise
    meeting_id = row["id"]
    delete_stale_workloads(repo, runtime, row, user_id=user_id)
    hot.remembered()
    if reused_row is None and respawn_of is None and transcript_stream_purge is not None:
        await start_on_empty_stream(transcript_stream_purge, meeting_id, user_id=user_id)

    # 4. MeetingToken + invocation. connection_id IS the session_uid (parent's connectionId).
    redis_url = redis_url or os.getenv("REDIS_URL", "redis://redis:6379/0")
    meeting_api_url = meeting_api_url or os.getenv("MEETING_API_URL", "http://meeting-api:8080")
    if redis_grant is not None:
        redis_url = await bot_redis_url(repo, redis_grant, session_uid=connection_id, meeting_id=meeting_id,
                                        user_id=user_id)
    # Token must outlive the bot's max active time (default 4h, see bot deriveMaxActiveMs) or
    # transcription dies mid-meeting when the JWT expires. Default 5h; override per deployment.
    token_ttl_seconds = int(os.getenv("MEETING_TOKEN_TTL_SECONDS") or 18000)
    # The bot's ONLY credential: its lifecycle callbacks and uploads present this token, bound to
    # this session (connection_id). No service-tier secret is ever placed in an invocation.
    token = mint_meeting_token(
        meeting_id, user_id, platform, native_meeting_id, secret=token_secret,
        ttl_seconds=token_ttl_seconds, session_uid=connection_id,
    )
    invocation = build_invocation(
        meeting_id=meeting_id,
        platform=platform,
        meeting_url=join_url,
        bot_name=bot_name or (os.getenv("DEFAULT_BOT_NAME") or f"VexaBot-{uuid.uuid4().hex[:6]}"),
        passcode=passcode,
        token=token,
        native_meeting_id=native_meeting_id,
        connection_id=connection_id,
        language=spoken["language"],
        allowed_languages=spoken["allowed_languages"],
        task=task,
        transcription_tier=transcription_tier,
        redis_url=redis_url,
        meeting_api_callback_url=f"{meeting_api_url}/bots/internal/callback/lifecycle",
        transcribe_enabled=transcribe_enabled,
        voice_agent_enabled=True if voice_agent_enabled else None,
        transcription_service_url=backend.url,
        transcription_service_token=backend.token,
        transcription_model=backend.model,
        transcription_service_owner=backend.owner,
        recording_enabled=recording_enabled,
        capture_modes=(["audio", "video"] if recording_enabled else None),
        # O-TEL-1: the tape is INDEPENDENT of recording_enabled — a meeting the user never asked to
        # record still yields a fixture. Both ride the same upload endpoint below.
        capture_signal_enabled=capture_signal_enabled,
        recording_upload_url=f"{meeting_api_url}/internal/recordings/upload",
        authenticated=True if signed_in.authenticated else None,
        # A bot account's profile is not in the userdata store: no S3 path or key rides its invocation.
        userdata_s3_path=signed_in.userdata_path if signed_in.bot_account_id is None else None,
        **signed_in.s3,
        # session-profile.v1's write-back route on this meeting-api, for this session only. Sent only
        # in authenticated mode: an older bot refuses the field, and an anonymous bot has no session.
        session_writeback_url=(f"{meeting_api_url}/internal/browser-session/{connection_id}"
                               if signed_in.authenticated else None),
        voice_note=({
            "audioStream": voice_note_stream(meeting_id),
            "maxDurationSec": voice_note_cap,
            "idleTimeoutSec": voice_note_idle,
            **({"speakerName": speaker_name} if speaker_name else {}),
        } if is_voice_note else None),
        call=call_invocation if is_call else None,
        # session-profile.v1's restore route: where a bot-account bot reads its profile before launch.
        session_restore_url=(f"{meeting_api_url}/internal/browser-session/{connection_id}"
                             if signed_in.bot_account_id else None),
        # The operator's VEXA_MEETING_HOST_ALLOW entries: the internal meeting hosts the bot's
        # navigation guard may also reach. Sent only when the operator listed some (an older bot
        # refuses the field), and never for a bot with no page.
        meeting_host_allow=(allowance_entries() or None) if not no_page else None,
        # Explicit caller windows win; otherwise omit everyoneLeftTimeout so the bot's
        # silence-window module default applies (the lobby window stays forgiving for
        # human-in-the-loop dashboard joins).
        automatic_leave=None if no_page else (automatic_leave or {"waitingRoomTimeout": lobby_budget_ms()}),
    )

    # 4b. THE SPAWN FENCE (F2, row 90008). Re-read this row's user-stop flag from the
    #     store — NOT from the snapshot above — immediately before the workload is created. A DELETE
    #     that landed while the token was minted and the invocation built has already committed
    #     `stop_requested`; creating the pod now would put a bot in a meeting the user has already
    #     said no to, and the stop's own direct teardown cannot reach a workload that does not exist
    #     yet. Refusing HERE means the common case creates no pod at all.
    await refuse_if_stopped(repo, meeting_id, row.get("status"), user_id=user_id)

    # 5. The MeetingSession (connectionId == session_uid) is committed BEFORE the workload exists: the bot's
    #    callbacks and uploads resolve their meeting by it, so it must not depend on the runtime call
    #    returning (27 Oct, meeting 241: the create timed out after the kernel had started the bot, the
    #    row was never written, the meeting sat `requested` and its recordings 404'd). For a continued
    #    meeting this APPENDS a session to the reused row — N sessions per meeting (P3c).
    #    A new or reopened row got it in its own transaction; only a Meet respawn adds one here.
    if respawn_of is not None:
        await repo.create_session(meeting_id=meeting_id, session_uid=connection_id)

    # 6. Spawn over runtime.v1.
    #    Only the API key's own account can be the test-room account. A workspace principal's bot runs
    #    under its payer's user_id, so a room's bot (asked now, or the row it respawns) is never one.
    room_bot = room_principal is not None or bool(((row or {}).get("data") or {}).get("room_principal"))
    spec = build_workload_spec(
        workload_id=f"mtg-{meeting_id}-{connection_id[:8]}",
        invocation=invocation,
        callback_url=f"{meeting_api_url}/runtime/callback",
        # beside the invocation, never inside it: an older bot image ignores a variable it does not know
        extra_env={**hot.env, **({} if no_page else max_active_env(automatic_leave))},
        avoid_nodes=avoid_nodes,
        user_id=None if room_bot else user_id,
    )
    row, workload_id = await launch_workload(repo, runtime, spec, meeting_id=meeting_id, user_id=user_id)
    await tear_down_if_stopped(repo, runtime, meeting_id, session_uid=connection_id, workload_id=workload_id,
                               user_id=user_id)

    # The response lists the meeting's sessions (P3c) — all session_uids that ran against this row.
    sessions = await repo.list_sessions(meeting_id=meeting_id)

    # USER-facing: a bot was requested for this user.
    log_event(
        "bot_join_requested", audience="user", span="bots.create",
        user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
        fields={
            "platform": platform, "status": row.get("status", "requested"),
            "continued": reused_row is not None, "session_count": len(sessions),
            "respawn": respawn_of is not None,
        },
    )
    return meeting_response(row, sessions=sessions)


async def admit_queued_request(repo: MeetingRepo, runtime: RuntimeClient, row: dict, *,
                               workspace_roles: Any = None, api_keys: Any = None,
                               bot_accounts: Any = None, **spawn: Any) -> dict:
    """Run a queued request's start again on its row (bot_spawn/admission_queue.py's sweep).

    What the request was allowed when it was made is asked again now: the API key that made it is
    still live (``api_keys``), the requester can still write to the meeting's workspace
    (``workspace_roles``), the bot account is resolved again from the caller's choice with every rule
    the route applies (``bot_accounts``), and the account's cap and ceiling are read from identity's
    bot-context (in ``request_bot``). A check that fails raises ``admission_queue.Refused``. Raises ``admission_queue.StillQueued`` while its
    account has no free seat, the runtime has no room or identity cannot answer; any other refusal
    is final for that request. ``spawn`` carries the deployment wiring the sweep holds (authority,
    token secret, Redis URL and grant)."""
    from vexa_meeting_api.bots.bot_accounts import BotAccountRefused

    data = row.get("data") or {}
    replay = data.get(admission_queue.REQUEST_KEY)
    if not isinstance(replay, dict):
        raise ValueError("the queued request has nothing to start from")
    user_id = row["user_id"]
    await admission_recheck.check_key(
        api_keys if api_keys is not None else admission_recheck.api_keys_from_env(),
        user_id, replay.get("key_id"))
    if data.get("workspace_id"):
        if workspace_roles is None:
            from vexa_meeting_api.bots.lifecycle.reconfigure import workspace_roles_from_env
            workspace_roles = workspace_roles_from_env()
        await admission_recheck.check_workspace(workspace_roles, user_id, data.get("workspace_id"))
    native_meeting_id = row.get("native_meeting_id") or row.get("platform_specific_id")
    try:
        bot_account = await resolve_bot_account(
            repo, bot_accounts, user_id, row["platform"], native_meeting_id, replay.get("bot_account_choice"))
    except BotAccountRefused as e:
        raise admission_queue.Refused("bot_account_unavailable") from e
    try:
        return await request_bot(
            repo, runtime,
            user_id=row["user_id"],
            platform=row["platform"],
            native_meeting_id=native_meeting_id,
            bot_name=replay.get("bot_name"),
            passcode=replay.get("passcode"),
            meeting_url=replay.get("meeting_url"),
            teams_base_host=replay.get("teams_base_host"),
            language=replay.get("language"),
            allowed_languages=replay.get("allowed_languages"),
            task=replay.get("task"),
            transcription_tier=replay.get("transcription_tier") or "realtime",
            recording_enabled=bool(replay.get("recording_enabled", False)),
            transcribe_enabled=bool(replay.get("transcribe_enabled", True)),
            automatic_leave=replay.get("automatic_leave"),
            workspace_id=data.get("workspace_id"),
            room_principal=data.get("room_principal"),
            webhook_url=data.get("webhook_url"),
            webhook_secret=data.get("webhook_secret"),
            webhook_events=data.get("webhook_events"),
            bot_account=bot_account,
            bot_account_choice=replay.get("bot_account_choice"),
            admit_queued=row,
            **spawn,
        )
    except (MaxBotsExceeded, QuotaExceeded, StartsBusy, AuthSessionBusy) as e:
        # Still queued only while the row is: a refusal after the row moved to ``requested`` (the
        # runtime's own quota) is that start's outcome, handled as for any start.
        now_row = await repo.get_meeting(row["id"])
        if now_row is not None and now_row.get("status") == admission_queue.STATUS:
            raise admission_queue.StillQueued(str(e)) from e
        raise
