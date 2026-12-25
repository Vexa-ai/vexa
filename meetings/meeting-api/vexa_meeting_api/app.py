"""``create_app(...) -> FastAPI``: the whole meeting-api as one app.

Every collaborator is a port. One left out falls back to an in-memory stand-in, or, for a few, to the
adapter the environment names; so the same app runs with real adapters in
production (``boot/wiring.py``) and in one process in the tests and the gateway's conformance suite.
This file says which parts are mounted and what each is given; what a part does is in its own folder.
"""
from __future__ import annotations

from functools import partial
from typing import Awaitable, Callable, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from vexa_meeting_api import health
from vexa_meeting_api.events import webhooks
from vexa_meeting_api.bots import spawn as _spawn
from vexa_meeting_api.doors.inbound import identity_token
from vexa_meeting_api.outputs import recordings as _recordings
from vexa_meeting_api.doors.inbound import route_scopes
from vexa_meeting_api.outputs.transcripts.app import build_router as _build_collector_router
from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore
from vexa_meeting_api.bots.lifecycle.record import MeetingStore
from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink
from vexa_meeting_api.bots.lifecycle.callbacks.router import mount_lifecycle
from vexa_meeting_api.machinery import read_log as _read_log
from vexa_meeting_api.machinery.infra.declared_settings import settings
from vexa_meeting_api.machinery.infra.logs import TraceMiddleware, log_event as _log_event
from vexa_meeting_api.meeting.retention import router as _retention_router
from vexa_meeting_api.meeting.retention.hold import HeldStorage
from vexa_meeting_api.release_version import VERSION


def create_app(
    *,
    # transcript ports
    transcript_store: Optional[TranscriptStore] = None,
    redis: Optional[RedisBus] = None,
    # bots.spawn ports
    meeting_repo: Optional["_spawn.MeetingRepo"] = None,
    runtime: Optional["_spawn.RuntimeClient"] = None,
    service_authority: Optional["object"] = None,
    # recordings ports
    recording_repo: Optional["_recordings.RecordingRepo"] = None,
    storage: Optional["_recordings.Storage"] = None,
    # transcribe port (#525) — None calls the STT backend the caller's own bots would use
    stt: Optional["object"] = None,
    # the voice separator of a voice note's voices — None asks the service beside the caller's speech backend
    voices_separator: Optional["object"] = None,
    # whether a person switched recording in a room on (outputs/transcribe/voices.py) — None asks identity's
    # admin-api from ADMIN_API_URL / INTERNAL_API_SECRET
    voices_switch: Optional["object"] = None,
    # lifecycle store
    meeting_store: Optional[MeetingStore] = None,
    token_secret: Optional[str] = None,
    # user-stop (DELETE /bots) and live-change (PUT /bots/.../config) redis command publisher
    command_publisher: Optional["object"] = None,
    # what a bot answered to a command it cannot carry out (bots.commands.ActResults). None → in this process
    act_results: Optional["object"] = None,
    # the caller's role in a meeting's workspace, for the live language change
    # (doors/outbound/workspace_roles.py). None → identity's admin-api from ADMIN_API_URL /
    # INTERNAL_API_SECRET, or, without them, a reader that confirms no member's role.
    workspace_roles: Optional["object"] = None,
    # what a transcription backend says its model is, for GET /transcription/languages
    # (bots.spawn.language_catalog.ModelProbe). None → ask the backend's /health.
    language_probe: Optional["object"] = None,
    # per-user webhook delivery sink (WebhookSink) — delivers meeting.status_change on each FSM advance
    webhook_sink: Optional["object"] = None,
    # operator-owned terminal callback — boot-frozen destination, never user/meeting input
    system_webhook_sink: Optional["object"] = None,
    # per-user delivery ledger (#841) — the queryable record GET /webhooks/deliveries reads. The
    # lifecycle callback records each delivery outcome here so the dashboard's Delivery History
    # reflects real deliveries, not just the Test button. None → in-memory fake (app-factory/tests).
    delivery_ledger: Optional["object"] = None,
    # completion finalizer — awaited with the NUMERIC meeting id when the FSM lands on a TERMINAL
    # status (completed/failed). Production wires outputs/transcripts/db_writer.finalize_meeting: flush the
    # meeting's remaining redis segments to Postgres + persist the processed doc into meeting.data,
    # so a finished meeting's transcript is durable IMMEDIATELY. Best-effort — never fails the callback.
    transcript_finalizer: Optional["object"] = None,
    # calendar-sync user edges (async callables from the composition root; None → routes 503)
    calendar_sync_now: Optional["object"] = None,
    calendar_sync_status: Optional["object"] = None,
    # gateway-identity.v1 — the gateway's Ed25519 PUBLIC key, and the internal tier's secret. With a
    # key, every x-user-* header must be signed by the gateway or carried by the internal tier, or
    # the request is refused before any route reads it. The production entrypoint always passes one
    # (the boot refuses without it); None is the in-process harness, which drives the routes directly.
    identity_key=None,
    internal_secret: Optional[str] = None,
    # Defines each bot's own Redis user (bots.spawn.workload_redis.BotRedisUsers): spawns hand the bot
    # that user's URL and a terminal session removes it. None hands bots the service Redis URL — the
    # in-process harness, and a deployment's explicit REDIS_WORKLOAD_ACL=shared.
    bot_redis: Optional["object"] = None,
    # The runtime caller credential: a /runtime/callback must carry the runtime's signature over its
    # event, keyed from it (doors/inbound/replay_guard.py). The production entrypoint always passes it.
    runtime_callback_token: Optional[str] = None,
    # The in-process harness's explicit opt-in to drive the bot and runtime callbacks with no key
    # wired. Without it, a callback door whose key (token_secret / runtime_callback_token) is unset
    # refuses every caller with 401. The production entrypoint never sets it.
    open_callbacks: bool = False,
    # A voice note's audio door (voice_notes): appends the frames a person streams to the note's
    # Redis stream. None → the in-memory writer (the in-process harness).
    voice_note_writer: Optional["object"] = None,
    # The rooms a declared Jitsi server may send sound for, and the start of one by itself
    # (platforms/jitsi_bridge). None → in this process, and nothing starts by itself.
    jitsi_rooms: Optional["object"] = None,
    jitsi_servers: Optional["object"] = None,       # None → read from the environment
    jitsi_start_room: Optional["object"] = None,
    # A call's LiveKit server (calls.Calls): None → this deployment has no calls, and
    # POST /bots {"platform": "vexa_call"} answers 503 calls_not_deployed.
    calls: Optional["object"] = None,
    # bot_accounts.BotAccounts — saved signed-in browser profiles a bot joins as (ADR-0049): the
    # browser-session routes, the spawn's account resolution, the restore/write-back and the
    # signed-out hook. None → one with no broker (every bot-account route answers 409) over the
    # runtime below and an in-memory session store.
    bot_accounts: Optional["object"] = None,
    # The official sources this deployment can prepare for a meeting, by kind (bots/spawn/source.py).
    source_grants: Optional[dict] = None,
    # the heartbeats and the backlog of the background loops. None → /health leaves the pipeline out.
    pipeline_watch: Optional[health.PipelineWatch] = None,
    # asks the database one short question, raising when it does not answer. None → /ready leaves it out.
    database_answers: Optional[Callable[[], Awaitable[None]]] = None,
    # who read which meeting, and when (machinery/read_log). None → the log is off.
    read_log: Optional["_read_log.ReadLog"] = None,
) -> FastAPI:
    """Build the unified meeting-api app from the injected ports.

    Any port left ``None`` falls back to its in-memory fake so the app factory stands up a fully
    in-process meeting-api (no DB, no redis, no MinIO, no runtime kernel) — the shape the unified
    health + conformance harnesses drive. Production wires the real adapters in ``boot/wiring.py``.
    """
    # THE EDGE'S SCOPES, CHECKED AGAIN ON THE ROUTE A REQUEST MATCHED (route_scopes). A request
    # carrying the gateway's signed identity is refused when its key holds none of the scopes of the
    # meetings rows that reach this route, or when no row reaches it at all — so a hop that landed
    # on a route other than the one the edge checked is refused here too. App-level, so every route
    # is covered and none asks for it by hand.
    # …AND A TURN OTHER PEOPLE READ REACHES NOTHING HERE (ADR-0048 decision 4, `regime.refuse_shared`).
    from fastapi import Depends as _Depends

    from vexa_meeting_api.doors.inbound.regime import refuse_shared as _refuse_shared

    app = FastAPI(title="Vexa Meeting API", version=VERSION,
                  dependencies=[route_scopes.SCOPE_GATE, _Depends(_refuse_shared)])
    # The edge: read/mint X-Trace-Id and bind it for the request (logevent.v1 trace_id).
    app.add_middleware(TraceMiddleware)
    # A delete whose files are still in the store is a failure, whichever route asked for it.
    from vexa_meeting_api.outputs.recordings.errors import ObjectsLeft as _ObjectsLeft

    @app.exception_handler(_ObjectsLeft)
    async def _files_left(_request, exc):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    # Every answer says whether it carries the person's meeting data (`privacy_label.py`).
    from vexa_meeting_api.doors.inbound.privacy_label import PrivacyLabel
    app.add_middleware(PrivacyLabel)
    # THE DOOR FOR x-user-* (gateway-identity.v1). meeting-api derives the owner, the bot limit, the
    # workspace memberships and the webhook from these headers; a request that names a person
    # without the gateway's signature or the internal tier is refused here. Bot and runtime
    # callbacks name no person and pass through to the routes that authenticate them.
    if identity_key is not None:
        app.add_middleware(identity_token.IdentityGuard, verify_key=identity_key,
                           internal_secret=internal_secret or "", service="meeting-api")
    # VEXA_FEATURES (bot_accounts/feature.py): a release install does not serve the unproven
    # browser_bots feature — every public /bot-accounts… route refuses `feature_disabled` here,
    # outermost, before identity. Added last so it runs first.
    from vexa_meeting_api.bots.bot_accounts import BrowserBotsGate as _BrowserBotsGate
    app.add_middleware(_BrowserBotsGate)
    # Bot launch answers by platform and outcome, for /metrics (counts only, `metrics.py`).
    from vexa_meeting_api.machinery.infra import metrics as _metrics
    app.add_middleware(_metrics.LaunchMetricsMiddleware)

    # --- Prometheus metrics (counts only: no user, workspace or meeting id is a label). Not at the
    # edge, like /health: scraped inside the cluster. ---
    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        from fastapi.responses import PlainTextResponse

        return PlainTextResponse(_metrics.render(), media_type=_metrics.CONTENT_TYPE)

    # GET /health and /ready, open: every probe reads them. The pipeline section is there when the loops are.
    app.include_router(health.build_router(pipeline_watch, database_answers))
    # Every route that shows a meeting writes to this log (read_log.note_read).
    app.state.read_log = read_log or _read_log.ReadLog()
    # What reads this Redis by name: the replay guard of the runtime's callbacks.
    app.state.pipeline_redis = pipeline_watch.redis if pipeline_watch is not None else None

    # --- the meetings domain's MCP tool manifest (ADR-0037), SERVED rather than baked into the MCP
    # edge, so the tools it lists are the routes this build runs. OPEN, like /health: it names
    # routes, never data or a credential. `meetings/meeting-api/mcp.tools.v1.json` in the repository;
    # `meetings/meeting-api/mcp.tools.v1.json` under /app in the image, found by the same walk-up as
    # route_scopes' routes.v1.json. ---
    @app.get("/.well-known/mcp-tools.json", include_in_schema=False)
    async def mcp_tools_manifest():
        import json as _json
        from pathlib import Path as _Path

        for parent in _Path(__file__).resolve().parents:
            candidate = parent / "meetings" / "meeting-api" / "mcp.tools.v1.json"
            if candidate.is_file():
                return _json.loads(candidate.read_text(encoding="utf-8"))
        raise HTTPException(status_code=503, detail="this build carries no tool manifest")

    # --- bots.spawn ports (resolved FIRST: the meeting_repo is also the lifecycle-persistence target) ---
    if meeting_repo is None:
        meeting_repo = _spawn_fakes().InMemoryMeetingRepo()
    # fail_meeting's six paths (no FSM) also tell the operator's system targets: failed
    from vexa_meeting_api.bots.lifecycle.system_status import announce_failures
    meeting_repo = announce_failures(meeting_repo, system_webhook_sink)
    if runtime is None:
        runtime = _spawn_fakes().FakeRuntimeClient()
    if service_authority is None:
        from vexa_meeting_api.bots.authority import AllowAllServiceAuthority

        service_authority = AllowAllServiceAuthority()
    app.state.service_authority = service_authority

    # A voice note's audio stream (voice_notes): the writer is resolved here because the lifecycle
    # (a note ended) and meeting erasure both drop the stream through it.
    from vexa_meeting_api.outputs.voice_notes import InMemoryAudioStreamWriter, drop_voice_note_stream
    if voice_note_writer is None:
        voice_note_writer = InMemoryAudioStreamWriter()

    async def _drop_voice_note_stream(meeting_id: int) -> None:
        await drop_voice_note_stream(voice_note_writer, meeting_id)

    if bot_accounts is None:
        from vexa_meeting_api.bots.bot_accounts import BotAccounts

        bot_accounts = BotAccounts(broker=None, runtime=runtime)
    app.state.bot_accounts = bot_accounts

    # A delete made while the bot was still running completes when the lifecycle ends; the transcripts
    # router (mounted below) owns that deletion, so the hook reaches it through this late binding.
    _deferred_delete: list = []

    # A voice note that ended is told apart by voice where its owner switched it on; bound below.
    _voices_after_end: list = []

    async def _meeting_ended(user_id, meeting_id):
        if _deferred_delete and user_id is not None:
            await _deferred_delete[0](int(user_id), int(meeting_id))
        if _voices_after_end and user_id is not None:
            _voices_after_end[0](int(user_id), int(meeting_id))

    # A call's meeting ended: its room is marked ended (and removed when nobody is in it), so the
    # session's next start makes a fresh meeting (meeting/calls/end.py). None without calls.
    _call_ended = None
    if calls is not None:
        from vexa_meeting_api.meeting.calls import end_call_room

        async def _call_ended(meeting_row):
            await end_call_room(calls, meeting_row)

    from vexa_meeting_api.bots.spawn.steps import forget_source

    async def _source_ended(meeting_row: dict, run: str) -> dict:
        return await forget_source(meeting_repo, source_grants, meeting_row, run=run)

    tape_fault_days = settings.integer("SIGNAL_TAPE_FAULT_DAYS", None)

    async def _tape_ended(meeting_row: dict, run: str, reason: Optional[str]) -> None:
        await _recordings.settle_signal_tape_at_end(
            recording_repo, storage, deleting=transcript_store.deleting, meeting_id=meeting_row["id"],
            session_uid=run, reason=reason, fault_days=tape_fault_days)

    # --- lifecycle: bot lifecycle callbacks + FSM (lifecycle.v1), PERSISTED to the meeting row ---
    sink = LifecycleSink(store=meeting_store if meeting_store is not None else MeetingStore())
    app.state.lifecycle_sink = sink
    app.state.lifecycle_store = sink.store
    app.state.webhook_sink = webhook_sink
    # #841: the per-user delivery ledger the read endpoint serves. Default to the in-memory fake so
    # the app-factory / conformance path stands up without redis (same pattern as the other ports).
    if delivery_ledger is None:
        from vexa_meeting_api.events.webhooks.fakes import InMemoryDeliveryLedger

        delivery_ledger = InMemoryDeliveryLedger()
    app.state.delivery_ledger = delivery_ledger
    # The lifecycle callback publishes each persisted FSM advance to bm:meeting:{id}:status so the
    # gateway /ws (which SUBSCRIBEs that channel) forwards a ws.v1 BotStatus frame to the dashboard.
    mount_lifecycle(
        app,
        sink,
        meeting_repo,
        webhook_sink,
        system_webhook_sink,
        redis,
        transcript_finalizer,
        delivery_ledger,
        callback_secret=token_secret,
        internal_secret=internal_secret,
        bot_redis=bot_redis,
        runtime_callback_token=runtime_callback_token,
        open_callbacks=open_callbacks,
        voice_note_drop=_drop_voice_note_stream,
        bot_account_terminal=bot_accounts.on_terminal,
        meeting_ended=_meeting_ended,
        call_ended=_call_ended,
        source_ended=_source_ended,
        tape_ended=_tape_ended,
        runtime=runtime,
    )

    # --- bots.spawn: POST /bots (invocation.v1 + runtime.v1) ---
    # No `fetch_bot_context` here: `request_bot` resolves this person's default bot name out of the
    # spawn context it already fetches for the transcription backend and the capture-signal
    # decision. Injecting a second fetcher made POST /bots ask identity for the same body twice.
    app.include_router(_spawn.build_router(
        meeting_repo,
        runtime,
        service_authority,
        redis_grant=bot_redis.grant if bot_redis is not None else None,
        calls=calls,
        bot_accounts=bot_accounts,
        system_webhook_sink=system_webhook_sink,
        source_grants=source_grants,
    ))

    # --- user-stop: DELETE /bots/{platform}/{native_meeting_id} (bots/lifecycle/stop over redis) ---
    from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher, build_stop_router

    if command_publisher is None:
        command_publisher = InMemoryCommandPublisher()
    app.state.command_publisher = command_publisher

    if act_results is None:
        from vexa_meeting_api.bots.commands import ActResults

        act_results = ActResults()
    app.state.act_results = act_results
    # The stop router also gets the runtime client so a stop can directly tear down a still-booting bot's
    # workload (the leave command alone is fire-and-forget — a booting bot may never receive it → orphan).
    stop_router = build_stop_router(meeting_repo, command_publisher, runtime,
                                    system_webhook_sink=system_webhook_sink)
    app.include_router(stop_router)

    # --- live language change: PUT /bots/{platform}/{native_meeting_id}/config (acts.v1 reconfigure,
    #     transcription-language.v1) over the same command bus ---
    from vexa_meeting_api.bots.lifecycle.reconfigure import build_reconfigure_router
    from vexa_meeting_api.doors.outbound.workspace_roles import workspace_roles_from_env

    app.include_router(build_reconfigure_router(meeting_repo, command_publisher,
                                                workspace_roles or workspace_roles_from_env()))

    # --- the read log's search: GET /read-log ---
    async def _is_admin(user_id: int) -> bool:
        return (await bot_accounts.admin.roles(user_id))["is_admin"]

    app.include_router(_read_log.build_router(app.state.read_log, is_admin=_is_admin,
                                              roles=workspace_roles or workspace_roles_from_env()))

    # --- the languages a caller's bots can transcribe: GET /transcription/languages
    #     (transcription-language.v1 LanguageCatalog) ---
    #     The caller's backend is read through the same bot-context hop a spawn makes.
    from vexa_meeting_api.bots.spawn import bot_context as _bot_context
    from vexa_meeting_api.bots.spawn.language_catalog import HealthProbe, build_language_catalog_router

    app.include_router(build_language_catalog_router(
        lambda user_id: _bot_context.fetch_bot_context(user_id), language_probe or HealthProbe()))

    # --- chat-send: POST /bots/{platform}/{native_meeting_id}/chat → acts.v1 `chat_send` on the same
    #     command bus (outputs/chat) ---
    from vexa_meeting_api.outputs.chat.router import build_router as build_chat_router

    app.include_router(build_chat_router(meeting_repo, command_publisher))

    # --- speak: POST/DELETE /bots/{platform}/{native_meeting_id}/speak → acts.v1 `speak` /
    #     `speak_stop` on the same command bus (bots/commands/speak.py) ---
    from vexa_meeting_api.bots.commands.speak import build_speak_router

    app.include_router(build_speak_router(meeting_repo, command_publisher))

    # Resolve the shared recording storage before mounting the transcripts: completed-meeting erasure
    # uses this same port to delete objects before its transcript/JSONB finalization.
    if storage is None:
        storage = _recordings_fakes().InMemoryStorage()

    def _held_storage(user_id, meeting_id) -> HeldStorage:
        """The storage, whose deletes for this meeting a legal hold refuses."""
        return HeldStorage(storage, partial(transcript_store.deleting, user_id or 0, meeting_id))

    async def _delete_recording_objects(recording: dict) -> list[str]:
        from vexa_meeting_api.outputs.recordings.deletion import delete_recording_objects

        held = _held_storage(recording.get("user_id"), recording["meeting_id"])
        return await delete_recording_objects(held, recording)

    def _refuse_other_store(recording: dict) -> None:
        from vexa_meeting_api.outputs.recordings.deletion import RecordingInAnotherStore, refuse_other_store

        try:
            refuse_other_store(storage, recording)
        except RecordingInAnotherStore as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    async def _delete_meeting_fixtures(user_id: int, meeting_id: int) -> list[str]:
        from vexa_meeting_api.outputs.recordings.deletion import delete_meeting_fixtures
        from vexa_meeting_api.outputs.join_screenshots import delete_meeting_screenshots
        held = _held_storage(user_id, meeting_id)
        deleted = await delete_meeting_fixtures(held, user_id=user_id, meeting_id=meeting_id)
        # The join-failure screenshots of every attempt go with the meeting.
        deleted += await delete_meeting_screenshots(held, meeting_id=meeting_id)
        # So does the transcript a new one replaced.
        from vexa_meeting_api.outputs.transcribe import delete_previous_transcripts
        deleted += await delete_previous_transcripts(held, user_id=user_id, meeting_id=meeting_id)
        # Erasing a meeting's artifacts also drops a voice note's audio stream, if one is left.
        async with transcript_store.deleting(user_id, meeting_id):
            await _drop_voice_note_stream(meeting_id)
        return deleted

    # A completed delete tells the named system targets, so a listening system can take it off the owner's list.
    from vexa_meeting_api.bots.lifecycle.system_status import announce_deleted as _announce_deleted_to

    def _announce_deleted(row, *, user_id, meeting_id):
        _announce_deleted_to(system_webhook_sink, row, user_id=user_id, meeting_id=meeting_id)

    def _announce_speaker_erased(row, **what):
        webhooks.announce_speaker_erased(webhook_sink, delivery_ledger, row, **what)

    async def _has_raw_capture(user_id, meeting_id) -> bool:
        from vexa_meeting_api.outputs.recordings.signal_tapes import SIGNAL_MARKERS, signal_meeting_prefix

        prefix = signal_meeting_prefix(user_id=user_id, meeting_id=meeting_id)
        return any(key.rsplit("/", 1)[-1] not in SIGNAL_MARKERS for key in await storage.list(prefix))

    async def _delete_raw_capture(user_id: int, meeting_id: int) -> int:
        from vexa_meeting_api.outputs.recordings.deletion import delete_meeting_fixtures

        return len(await delete_meeting_fixtures(_held_storage(user_id, meeting_id), user_id=user_id,
                                                 meeting_id=meeting_id))

    # --- transcripts: transcripts + meetings + ws-authorize (api.v1) ---
    if transcript_store is None:
        transcript_store = _collector_fakes().InMemoryTranscriptStore()
    from vexa_meeting_api.outputs.transcribe import PreviousTranscripts

    earlier_transcripts = PreviousTranscripts(storage, transcript_store.deleting)
    collector_router = _build_collector_router(transcript_store, redis, log_event=_log_event,
                                               calendar_sync_now=calendar_sync_now,
                                               calendar_sync_status=calendar_sync_status,
                                               artifact_object_deleter=_delete_recording_objects,
                                               artifact_store_check=_refuse_other_store,
                                               fixture_object_deleter=_delete_meeting_fixtures,
                                               meeting_stopper=stop_router.stop_meeting,
                                               meeting_deleted=_announce_deleted,
                                               earlier_transcripts=earlier_transcripts,
                                               raw_capture=_has_raw_capture,
                                               speaker_erased=_announce_speaker_erased,
                                               recordings_store=getattr(storage, "store", None),
                                               raw_capture_deleter=_delete_raw_capture)
    _deferred_delete.append(collector_router.complete_deferred_delete)
    # The retry of a delete that the meeting's end did not finish (boot/loops_transcript.deferred_deletes).
    app.state.complete_left_deferred = collector_router.complete_left_deferred
    app.include_router(collector_router)

    # --- account delete: identity has this service erase what it stores for the person, first ---
    from vexa_meeting_api.meeting.calls import forget
    from vexa_meeting_api.meeting.record.account_erase import build_router as _build_account_erase_router

    from vexa_meeting_api.bots.bot_accounts import forget_person as _forget_person

    app.include_router(_build_account_erase_router(
        transcript_store, storage, erase_meeting=collector_router.erase_meeting,
        meeting_stopper=stop_router.stop_meeting, forget_sign_ins=partial(_forget_person, bot_accounts),
        forget_server=partial(forget, bot_accounts.broker), internal_secret=internal_secret or ""))

    # --- retention: legal holds and the ages after which meetings are erased. The sweep erases a meeting
    #     the way DELETE /meetings/{id} does, so the loop takes that erase from the app (boot/loops_outbound.py). ---
    _retention_router.answer_held(app)
    app.include_router(_retention_router.build_router(
        transcript_store, is_admin=_is_admin, roles=workspace_roles or workspace_roles_from_env(),
        default_days=settings.integer("MEETING_RETENTION_DAYS", None)))
    app.state.erase_meeting = collector_router.erase_meeting
    app.state.speaker_erase = collector_router.speaker_erase

    # --- recordings: chunk upload + finalize → meeting.data JSONB (recording.v1) ---
    if recording_repo is None:
        recording_repo = _recordings_fakes().InMemoryRecordingRepo()
    app.include_router(_recordings.build_router(
        recording_repo, storage, token_secret=token_secret,
        tape_fault_days=tape_fault_days, tape_deleting=transcript_store.deleting))
    # The raw copies a bot kept (signal/), for an instance admin, each read with a row in the read log.
    app.include_router(_recordings.build_signal_tape_router(recording_repo, storage, is_admin=_is_admin))
    # One join-failure PNG per attempt, beside the recordings (join_screenshots/): same edge, same
    # credential, its own keyspace.
    from vexa_meeting_api.outputs.join_screenshots import build_router as _build_join_screenshot_router
    app.include_router(_build_join_screenshot_router(recording_repo, storage, token_secret=token_secret))

    # meeting-bundle.v1: export a meeting the caller owns as one portable file, import one as a new
    # meeting. Composed over the same three ports as the routes above — the transcript store, the
    # recording repo and object storage — so an import lands every byte through its one writer.
    from vexa_meeting_api.outputs import bundle as _bundle

    app.include_router(_bundle.build_router(
        transcript_store, recording_repo, storage,
        finalize=_recordings.finalize_master, log_event=_log_event, secret=token_secret,
    ))

    # --- session_profile: PUT /internal/browser-session/{session_uid} — the authenticated bot's write-back ---
    from vexa_meeting_api.bots.session_profile import build_router as _build_session_profile_router
    app.include_router(_build_session_profile_router(meeting_repo, token_secret=token_secret,
                                                     bot_accounts=bot_accounts))

    # --- bot_accounts: browser sessions, bot accounts, the restore route (ADR-0049) ---
    from vexa_meeting_api.bots.bot_accounts import build_router as _build_bot_accounts_router
    app.include_router(_build_bot_accounts_router(bot_accounts, meeting_repo=meeting_repo,
                                                  token_secret=token_secret))

    # --- voice notes: WS /voice-notes/{native_meeting_id}/stream — the person's audio (#1783) ---
    from vexa_meeting_api.outputs.voice_notes import build_router as _build_voice_note_router
    app.include_router(_build_voice_note_router(meeting_repo, voice_note_writer))
    # --- voice notes: POST /voice-notes/recorder — the MCP tool record_voice_note (#1783) ---
    from vexa_meeting_api.outputs.voice_notes import build_recorder_router as _build_voice_note_recorder_router
    app.include_router(_build_voice_note_recorder_router())

    # --- calls: the link, joining, the participant's choice, ending (meeting/calls) ---
    from vexa_meeting_api.meeting.calls import build_router as _build_calls_router
    app.include_router(_build_calls_router(calls, bot_accounts.broker))

    # --- jitsi bridge: a declared Jitsi server sends a room's sound, and the names in it ---
    from vexa_meeting_api.platforms import jitsi_bridge as _jitsi
    from vexa_meeting_api.platforms.jitsi_bridge.door import Door as _JitsiDoor
    app.include_router(_jitsi.build_router(_JitsiDoor(
        servers=_jitsi.servers_from_env() if jitsi_servers is None else jitsi_servers, rooms=jitsi_rooms or _jitsi.InMemoryExpectedRooms(),
        writer=voice_note_writer, start_room=jitsi_start_room)))

    # --- upload: POST /meetings/upload — a recording becomes a meeting (#1694) ---
    from vexa_meeting_api.bots.spawn.language_catalog import transcription_backend
    from vexa_meeting_api.meeting.record.status_publish import publish_user_meeting_status
    from vexa_meeting_api.outputs.upload import build_router as _build_upload_router

    async def _stt_backend(user_id: int) -> tuple:
        return transcription_backend(await _bot_context.fetch_bot_context(user_id))

    _authority_configured = bool(getattr(service_authority, "configured", False))

    app.include_router(_build_upload_router(
        transcript_store, _stt_backend, partial(publish_user_meeting_status, redis, log_event=_log_event),
        authority_configured=_authority_configured))

    app.include_router(webhooks.build_router(delivery_ledger))

    # --- transcribe: POST /meetings/{id}/transcribe — deferred STT from the recording (#525) ---
    from vexa_meeting_api.outputs import transcribe as _transcribe

    async def _recording_stt(user_id: int):
        return stt if stt is not None else _transcribe.transcriber_for(*await _stt_backend(user_id))

    app.include_router(_transcribe.build_router(
        transcript_store, _recording_stt, _transcribe.master_audio_resolver(recording_repo, storage),
        _transcribe.every_master_resolver(recording_repo, storage),
        earlier_transcripts,
        authority_configured=_authority_configured))

    # --- voices: /meetings/voice_note/{native_meeting_id}/voices — who spoke when in a voice note (beta) ---
    import asyncio as _asyncio
    import os as _os

    from vexa_meeting_api.outputs.transcribe import voices as _voices
    from vexa_meeting_api.outputs.transcribe.voices_router import build_voices_router, switched_on as _voices_on

    async def _voices_separator(user_id: int):
        return voices_separator if voices_separator is not None else _voices.separator_from_env()

    _switch = voices_switch or _voices.IdentitySwitch(_os.getenv("ADMIN_API_URL") or "",
                                                      _os.getenv("INTERNAL_API_SECRET") or "")
    _every_master = _transcribe.every_master_resolver(recording_repo, storage)
    app.include_router(build_voices_router(transcript_store, _voices_separator, _every_master, _switch))
    _voices_running: set = set()

    def _voices_when_ended(user_id: int, meeting_id: int) -> None:
        if not _voices_on():
            return
        task = _asyncio.get_running_loop().create_task(_voices.after_note_ends(
            store=transcript_store, separator_for=_voices_separator, every_master=_every_master, switch=_switch,
            user_id=user_id, meeting_id=meeting_id))
        _voices_running.add(task)
        task.add_done_callback(_voices_running.discard)

    _voices_after_end.append(_voices_when_ended)

    route_scopes.require_every_route_listed(app)
    return app


# ── lazy fake imports (keep the default in-memory stack off the prod import path) ────────────────


def _spawn_fakes():
    from vexa_meeting_api.bots.spawn import fakes

    return fakes


def _collector_fakes():
    from vexa_meeting_api.outputs.transcripts import fakes

    return fakes


def _recordings_fakes():
    from vexa_meeting_api.outputs.recordings import fakes

    return fakes
