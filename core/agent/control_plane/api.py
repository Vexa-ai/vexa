"""api.py — the agent-api HTTP front door (the unit control plane's entrypoint).

A thin FastAPI surface mirroring ``runtime_kernel/api.py``. Routes (the gateway api.v1 proxies these):
  POST /invocations          — the dispatcher sink: a unit.v1 dispatch → a runtime.v1 agent spawn
  POST /api/chat             — a chat *now*-dispatch, streamed back as an SSE VIEW of its Stream
  POST /api/chat/reset       — drop a session
  GET  /api/sessions         — list a subject's sessions
  GET  /api/routines …       — routines (compile to schedule.v1 cron jobs)
  POST /events               — the generic event ingress (event.v1 → unit.v1)
  GET  /api/workspace/…      — read the workspace tree/file
  GET  /health               — liveness

Chat is **not** run in-process (agents never run in the control plane). ``/api/chat`` builds a now
dispatch, asks the Dispatcher to spawn the isolated container, then RELAYS the dispatch's output Stream
(``unit:<id>:out``) as SSE via the injected ``StreamReader``. When no reader is wired it answers ``501``
honestly. Built lazily (PEP 562) so ``uvicorn control_plane.api:app`` wires the real adapters at startup.
"""
from __future__ import annotations

from control_plane.workspace_reader import home_of

import os

import functools
import hashlib
import hmac
import json
import logging
import re
import time
from pathlib import Path
from typing import Callable, Iterator, Optional

from fastapi import APIRouter, Body, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from jsonschema.exceptions import ValidationError
from pydantic import BaseModel

from control_plane import broker_client, identity_token
from shared import obs
from control_plane import meeting_mint as meeting_mint_mod
from control_plane import meeting_room
from control_plane import meeting_steering
from control_plane import schedule_digest as schedule_digest_mod
from control_plane.config_preflight import NOT_CONFIGURED, capability_state, missing_capability_keys
from shared import units
from workspaces.shared import entities as entities_mod
from control_plane import link_resolver as link_resolver_mod
from control_plane import workspace_ids as ids_mod
from shared.seeding import resolve_seed_dir, seed_workspace, validate_seed
from control_plane.workspace_attach import (
    CloneError,
    activate_workspace,
    active_workspaces,
    attach_shared_workspace,
    attached_workspaces,
    create_shared_workspace_dir,
    create_workspace,
    deactivate_workspace,
    delete_workspace,
    ensure_workspace_private,
    ensure_workspace_shareable,
    rename_workspace,
    set_archived,
    set_shared_active,
    shared_active_mounts,
    shared_attached_state,
    swap_workspace,
    workspace_dir_for,
    home_dir as home_dir_for,
    NoHome as attach_mod_NoHome,
    workspace_slot_dir,
)
from control_plane.repo_ref import RepoRefError, assert_fetchable
from control_plane.workspace_publish import PublishError, RepoExistsError, publish_workspace, published_remote_url
from control_plane import publish as publish_mod
from control_plane.workspace_git_sync import RemoteSyncError, pull_origin, push_origin, remote_status
from control_plane.workspace_purpose import read_purpose, write_purpose
from control_plane import workspace_membership as membership_mod
from control_plane import git_credentials as git_creds
from control_plane import dispatch as dispatch_mod
from control_plane import unit_faults as unit_faults_mod
from shared.release_version import VERSION
from shared.runtime_fault import RuntimeFault
from control_plane import deploy_keys as deploy_keys_mod
from control_plane import git_secret_store
from control_plane import workspace_credentials as wcreds
from control_plane import repo_ref
from shared.git_redaction import redact as redact_secrets
from workspaces.shared import workspace_paths as wpaths
from control_plane import global_layer
from control_plane import version as version_mod
from control_plane import system_mounts
from control_plane import features as features_mod
from control_plane import scaffolds as scaffolds_mod
from control_plane import model_endpoint
from control_plane import chat_intents
from control_plane.workspace_membership import MembershipError, MembershipIndex, InMemoryMembershipIndex
from control_plane.dispatch import Dispatcher
from control_plane.events import event_to_invocation
from shared.ports import SchedulerPort, StreamReader
from control_plane.workspace_reader import WorkspaceReader

# The models, pure helpers and constants every route is built out of. They live in
# `api_shared` so the routers can import them too — see that module's docstring.
from control_plane.routers import health as routers_health
from control_plane.routers import calls as routers_calls
from control_plane.routers import notifications as routers_notifications
from control_plane import livekit_rooms
from control_plane.routers import chats as routers_chats
from control_plane.routers import ingress as routers_ingress
from control_plane.routers import routines as routers_routines
from control_plane.routers import agent_messages as routers_agent_messages
from control_plane.routers import held as routers_held
from control_plane.routers import asks as routers_asks
from control_plane.routers import person_call as routers_person_call
from control_plane.routers import admin as routers_admin
from control_plane.routers import meetings as routers_meetings
from control_plane.routers import scaffolds as routers_scaffolds
from control_plane.routers import friction as routers_friction
from control_plane.routers import proposals as routers_proposals
from control_plane.routers import forget as routers_forget
from control_plane.routers import refs as routers_refs
from control_plane.routers import pins as routers_pins
from control_plane.routers import home as routers_home
from control_plane.routers import budgets as routers_budgets
from control_plane.routers import usage as routers_usage
from control_plane.routers import levels as routers_levels
from control_plane.routers import people as routers_people
from control_plane.routers import identity_media as routers_identity_media
from control_plane.routers import desktop as routers_desktop
from control_plane.routers import rooms as routers_rooms
from control_plane.routers import room_people as routers_room_people
from control_plane.routers import workspace_store as routers_workspace_store
from control_plane.routers import connections as routers_connections
from control_plane.routers import clock as routers_clock
from control_plane.routers import pages as routers_pages
from control_plane.routers import workspaces as routers_workspaces
from control_plane.routers import sharing as routers_sharing
from control_plane.routers import meeting_bundle as routers_meeting_bundle
from control_plane.routers import sessions as routers_sessions
from control_plane.routers import chat_read as routers_chat_read
from control_plane.routers import workspace_states as routers_workspace_states
from control_plane.routers import workspace_templates as routers_workspace_templates
from control_plane import route_policy
from control_plane import admin_account_scope
from control_plane.ceiling import (DESK_ALIASES, reads_within, require_in_ceiling,
                                   require_read_in_ceiling)
from control_plane.api_shared import (
    logger, _PHASE_WORD, _iso, _provenance_line, _epoch_text, _Sessions, _LiveMeetings)
from control_plane.peer_lookups import (
    _ROOM_SOURCE, _http_email_subject_lookup, _http_meeting_owner_lookup,
    _http_meeting_transcript_lookup)
# Re-exported for the tests that import them from here.
from control_plane.api_shared import (  # noqa: F401
    CONTEXT_SENTINEL, LIVE_SILENCE_TTL_SEC, _ambient_gated,
    _context_grounding, _decode_sse_cursor, _encode_sse_cursor, _fold_meeting_transcript,
    _has_custom_model_endpoint, _meeting_grounding, _truncate_title)
from control_plane.bodies import ChatBody, ChatContextBody  # noqa: F401

#: Said when a workspace's GitHub login came from a deleted workspace and was not this person's own.
ORPHANED_CREDENTIAL = ("GitHub login inherited from a deleted workspace — reconnect: add this workspace's "
                       "deploy key to the repository (it is offered on the next sync) or save a GitHub token "
                       "in Connections → Git.")

def create_app(
    dispatcher: Dispatcher,
    *,
    stream_reader: Optional[StreamReader] = None,
    sessions: Optional[_Sessions] = None,
    reader: Optional[WorkspaceReader] = None,
    scheduler: Optional[SchedulerPort] = None,
    invocations_url: Optional[str] = None,
    redis_url: Optional[str] = None,
    membership_index: Optional[MembershipIndex] = None,
    meeting_owner_lookup: "Optional[object]" = None,
    meeting_transcript_lookup: "Optional[object]" = None,
    schedule_source: "Optional[Callable[[str], list]]" = None,
    email_subject_lookup: "Optional[object]" = None,
    meeting_note_recorder: "Optional[object]" = None,
    meeting_annotator: "Optional[object]" = None,
    meeting_titler: "Optional[object]" = None,
    default_subject: str = "",
    session_store: "Optional[object]" = None,
    livekit: "Optional[object]" = None,
    call_share_redeemer: "Optional[object]" = None,
    notify_publish: "Optional[Callable[[str, str], None]]" = None,
    call_starter: "Optional[Callable]" = None,
) -> FastAPI:
    """Build agent-api. ``default_subject`` is for an in-process test harness only: the subject a
    request that names nobody runs as, honoured only when the app has no identity door. The
    production entrypoint never passes it."""
    if sessions is not None:
        sess = sessions
    elif redis_url:
        import redis as _redis

        sess = _Sessions(_redis.from_url(redis_url, decode_responses=True))
    else:
        sess = _Sessions()
    live = _LiveMeetings()
    # THE SCAFFOLD STORE (PRD 5.5). Same redis client as the session index and the same in-memory
    # fallback, for the same reasons — see control_plane/scaffolds.py for why it is redis and not
    # the workspace volume (it must outlive a wipe of the recipient's desk and exist before the
    # recipient does).
    if redis_url:
        import redis as _redis_for_scaffolds

        scaffolds = scaffolds_mod.ScaffoldStore(_redis_for_scaffolds.from_url(redis_url, decode_responses=True))
    else:
        scaffolds = scaffolds_mod.ScaffoldStore()
    # A REFUSED model endpoint is friction, not a log line (F84). #1510's C1/C5: there is no more
    # store to attach — the sink is `control_plane.publish.file_friction_report`, which
    # normalizes the raw record and forwards it onto flows' own /friction route, the same door the
    # HTTP route (`routers/friction.py`) forwards onto. A fake dispatcher in a test simply has no
    # such method.
    if hasattr(dispatcher, "attach_friction"):
        dispatcher.attach_friction(publish_mod.file_friction_report)
    wsr = reader or WorkspaceReader("/workspaces")
    mindex: MembershipIndex = membership_index if membership_index is not None else InMemoryMembershipIndex()
    # THE WORKSPACE REGISTRY (PRD decision 26.1) — id → where that workspace is NOW. Same redis
    # client and the same in-memory fallback as the scaffold store, for the same reason: the unit
    # tests need no redis and the deployment needs no second store. It is a DERIVED index — every
    # field but the display name is recomputable by walking the volume — so a redis loss costs the
    # names and nothing else.
    if redis_url:
        import redis as _redis_for_ids

        _ws_redis = _redis_for_ids.from_url(redis_url, decode_responses=True)
    else:
        _ws_redis = None
    workspace_registry = ids_mod.WorkspaceRegistry(_ws_redis)
    # THE USAGE SIGNAL (founder refinement, 2026-09-02: the desk README is "mostly links to the
    # other cards in different workspaces"). A list of links is only useful if the ones this person
    # uses are at the top, and the only place that knows which those are is the panel that opens
    # them. Same redis, same in-memory fallback.
    workspace_touches = ids_mod.TouchLog(_ws_redis)
    # THE MIGRATION, at startup and idempotent. Every workspace already on the volume gets an id
    # written into it and a row in the registry; parked trees get the id file so it survives the
    # swap that brings them back. It runs HERE rather than in a script because a workspace with no
    # id is one nothing can link to, and a link that silently does nothing is the defect being
    # fixed — a migration nobody remembered to run would reproduce it exactly.
    try:
        # WS-S3: on the s3 backend workspaces load on first use, and every tree in the bucket came
        # from a store this migration already ran over (new ones get their id at creation), so the
        # walk — which would hydrate every workspace at boot — is skipped.
        from control_plane import workspace_store_service as _ws_store_svc  # noqa: PLC0415

        _migrated = ({"minted": [], "parked_minted": [], "indexed": []} if _ws_store_svc.lazy()
                     else ids_mod.migrate(wsr.root, workspace_registry))
        if _migrated["minted"] or _migrated["parked_minted"]:
            logger.info("workspace ids: minted %d live, %d parked; %d indexed",
                        len(_migrated["minted"]), len(_migrated["parked_minted"]),
                        len(_migrated["indexed"]))
    except Exception as exc:  # noqa: BLE001 — a volume that cannot be walked must not stop the boot
        logger.warning("workspace-id migration could not run: %s: %s", type(exc).__name__, exc)
    # WHICH VERBS NEED A PERSON IN THE LOOP is data — `routes.v1.json`'s `verbs` rows — and this is
    # the one place it is enforced: an app-level dependency, so it runs for the route a request
    # matched, before the handler, and no route asks for it by hand (`route_policy.py`).
    settings = dispatcher.settings if dispatcher is not None else None
    # THE PRIVACY MARK AND WHAT IT HOLDS (D6, `shared/taint.py`, `held_store.py`): Redis, never a
    # process dict and never a desk. Configured only when a Redis is named; without one the mark
    # cannot be read, and every write into a surface other people read is held (fail closed).
    if _ws_redis is not None:
        from shared import taint as _taint_mod
        from control_plane import held_store as _held_store_mod

        _taint_mod.configure(_taint_mod.TaintStore(_ws_redis))
        _held_secret = (settings.internal_api_secret.get_secret_value() if settings is not None else "")
        _held_store_mod.configure(_held_store_mod.HeldStore(_ws_redis, _held_secret) if _held_secret else None)
    # Legacy on-desk held writes (`.vexa/held-writes/`, H7) leave every desk at boot.
    try:
        from control_plane import held_store as _held_sweep

        _held_sweep.sweep_root(Path(wsr.root))
    except Exception:  # noqa: BLE001 — a sweep that fails is retried on the next boot and per room
        logging.getLogger("agent_api.held_store").warning("legacy held-writes sweep did not finish", exc_info=True)
    # THE ADMIN ACCOUNT'S DOORS (founder ruling 2026-10-11), the same shape: an app-level dependency
    # over the route a request matched, declared as data in `admin_account_scope.REFUSED` — creating,
    # importing or joining a workspace, and every meeting surface. Identity answers who the admin
    # account is (`global_layer.is_admin_account`); with no settings (a bare harness) nobody is.
    _admin_account_gate = admin_account_scope.gate(
        (lambda subj: global_layer.is_admin_account(settings, subj)) if settings is not None
        else (lambda subj: False))
    # A MEETING SIGNAL'S TURN WRITES ONE PAGE (transcript signals, `signal_scope`): the same shape
    # again — an app-level dependency over the matched route, so a new write route is closed to it
    # the day it lands. The dispatcher records the page; this reads it back by the caller's unit.
    from control_plane import signal_scope as _signal_scope  # noqa: PLC0415
    _signal_grants = _signal_scope.reader(redis_url)
    app = FastAPI(title="vexa-agent-api", version=VERSION,
                  dependencies=[route_policy.PERSON_GATE, route_policy.SHARED_GATE,
                                Depends(_admin_account_gate),
                                Depends(_signal_scope.gate(_signal_grants))])
    # THE SESSION STORE (ADR-0048) — conversations apart from workspaces. Off unless configured;
    # with it off every chat keeps the workspace layout, byte for byte.
    if session_store is None and settings is not None:
        try:
            from control_plane import session_store as _session_store_mod

            session_store = _session_store_mod.from_settings(settings)
        except Exception as exc:  # noqa: BLE001 — a store that cannot open leaves chats on the old layout
            logger.error("session store did not open (%s); chats keep the workspace layout",
                         type(exc).__name__)
            session_store = None
    if session_store is not None and hasattr(dispatcher, "attach_sessions"):
        _saver = None
        if redis_url:
            import redis as _redis_for_sessions

            from control_plane import session_sync as _session_sync

            _saver = _session_sync.SessionSaver(
                session_store, _redis_for_sessions.from_url(redis_url, decode_responses=True),
                output_topic=units.output_topic)
            _saver.start()
        dispatcher.attach_sessions(session_store, _saver)
    # WHO IS IN A ROOM (0.13.4 D36): an open room's members are its workspace's, a closed room's are
    # the identity registry's `room:` rows — installed in front of the store's role check, so every
    # existing can_read/can_write asks the authority, never the participant projection.
    if session_store is not None and hasattr(session_store, "set_room_role"):
        from control_plane import room_membership as _room_membership
        _room_membership.install(session_store, lambda: wsr.root)
    # NOTIFICATIONS (#1783) live in the session store's database and go live on the recipient's own
    # redis channel, which the gateway's /ws fans in for every tab they have open. `notify_publish`
    # is a test's bus; production publishes on redis when there is one, and stores only when not.
    from control_plane import notifications as _notifications_mod

    notifier = None
    if session_store is not None:
        try:
            _pub = notify_publish if notify_publish is not None else _notifications_mod.redis_publisher(redis_url)
        except Exception as exc:  # noqa: BLE001 — stored, read on load; live delivery is the extra
            logger.warning("notifications publish off (%s)", type(exc).__name__)
            _pub = None
        notifier = _notifications_mod.Notifier(session_store, publish=_pub)
    # THE LLM SPEND CAP (llm_budget.py): every dispatch asks it first, and the meter counts what each
    # dispatched turn's model calls report. Wired whenever the app is built from settings; a test that
    # wired its own keeps it. Without redis there is no ledger: only the kill switch applies.
    if settings is not None and hasattr(dispatcher, "set_llm_budget") \
            and getattr(dispatcher, "_llm_budget", None) is None:
        from control_plane import llm_budget as _llm_budget_mod

        _budget_redis = None
        if redis_url:
            import redis as _redis_for_budget

            _budget_redis = _redis_for_budget.from_url(redis_url, decode_responses=True)
        _budget_notifier = notifier

        def _notify_budget(recipients, notice, _n=_budget_notifier):
            if _n is None:
                return
            when = "daily" if notice["period"] == "day" else "monthly"
            whose = "the deployment's" if notice["scope"] == "org" else "one person's"
            _n.emit(list(recipients), kind="llm_budget", actor="vexa", actor_name="Vexa",
                    object_kind="none",
                    object_id=f"{notice['scope']}:{notice['period']}:{notice['percent']}",
                    object_name=f"{notice['percent']}% of {whose} {when} AI budget")

        def _features_now(_s=settings):
            from control_plane import system_mounts as _sm  # noqa: PLC0415
            return features_mod.effective(_sm.global_root(_s))

        _llm_budget = _llm_budget_mod.Budget(
            _budget_redis, lambda: _llm_budget_mod.read_global_policy(settings), notify=_notify_budget,
            features=_features_now)
        _llm_meter = None
        if _budget_redis is not None:
            _llm_meter = _llm_budget_mod.UsageMeter(_llm_budget, _budget_redis, output_topic=units.output_topic)
            _llm_meter.start()
        else:
            logger.warning("no redis: the LLM spend cap is not counted; only %s applies",
                           _llm_budget_mod.KILL_ENV)
        dispatcher.set_llm_budget(_llm_budget, _llm_meter)
        # agent-api's own model calls (home, titles, summaries) go into the same one ledger
        _llm_budget_mod.set_ledger(_llm_budget)
    # THE DOOR FOR `x-user-*` (gateway-identity.v1). Every request that names a person must carry the
    # gateway's signature over that identity, or come from the internal tier (flows, the terminal's
    # server-side admin routes, the dogfood rig) with `X-Internal-Secret`. Anything else that names a
    # person is a 401 at this middleware, before any route reads a header. The production boot
    # requires the key (config.v1 required-explicit), so a deployed agent-api always has this door;
    # an app built without one is the in-process test harness. The key is the gateway's Ed25519
    # PUBLIC key: this process can check the gateway's signature and cannot make one. A file that
    # is unreadable, or is anything but an Ed25519 public key (the private key included), refuses
    # the boot here, naming the fault and never the key.
    _identity_key_file = settings.gateway_identity_public_key_file if settings is not None else ""
    _identity_guarded = bool(_identity_key_file)
    # Holds the guard-verified person for the broker calls made while serving the request (the Git
    # credential store acts only for that person). Added first, so it sits INSIDE the guard.
    # A WORKSPACE IS CALLED WHAT THE PERSON SEES (Vexa-ai/vexa#1783): every workspace argument a
    # request carries may be the display name the Files pane shows, resolved to its slug here —
    # innermost, so it runs on the identity the guard rebuilt (`workspace_names.py`).
    from control_plane import workspace_names as workspace_names_mod
    # UNPROVEN FEATURES ARE SWITCHES (founder, 2026-10-13): a route of a feature that is off answers
    # `feature_disabled` here, innermost, so the guard has already admitted the caller
    # (`features.py`: VEXA_FEATURES, then `features:` in _global/POLICIES.md, read per request).
    app.add_middleware(
        features_mod.FeatureGate,
        global_dir=lambda: (wsr.root / system_mounts.GLOBAL_SLUG) if settings is None
        else system_mounts.global_root(settings, wsr.root))
    app.add_middleware(
        workspace_names_mod.NameResolution,
        rows_for=lambda subj: workspace_names_mod.listing(
            wsr.root, subj, registry=workspace_registry, index_list=mindex.list))
    app.add_middleware(broker_client.ForwardedIdentity)
    # EVERY ANSWER SAYS WHETHER IT IS PRIVATE (D6, `privacy_label.py`): the gateway marks a worker's
    # session from this label; an unlabelled answer is private there.
    from control_plane import privacy_label as privacy_label_mod
    app.add_middleware(privacy_label_mod.PrivacyLabelMiddleware)
    # THE TRACE AND THE SESSION (logevent.v1, Vexa-ai/vexa#1783): inside the guard, so the session it
    # binds from `x-user-delegation-unit` is the one the guard rebuilt from the gateway's signature.
    app.add_middleware(obs.TraceMiddleware)
    # WHO THIS INSTALL SERVES THE AGENT TIER TO (VEXA_AGENT_ALLOW, read per request): directly
    # inside the identity door, so it reads the signed person. Unset or empty serves everyone.
    from control_plane import agent_admission as agent_admission_mod

    app.add_middleware(
        agent_admission_mod.AgentAdmission,
        internal_secret=(settings.internal_api_secret.get_secret_value() if settings is not None else ""))
    if _identity_guarded:
        try:
            _identity_key = identity_token.read_verify_key(_identity_key_file)
        except identity_token.KeyUnavailable as e:
            from control_plane.config_preflight import ConfigError

            raise ConfigError(
                f"agent-api refuses to boot: VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE — {e}") from None
        app.add_middleware(
            identity_token.IdentityGuard, verify_key=_identity_key, service="agent-api",
            internal_secret=settings.internal_api_secret.get_secret_value())

    # There is NO company-layer gate here (founder ruling 2026-10-08: "let's remove global setup at
    # all so that there is no need to setup global at all - let it be empty with no data - it's
    # fine"). The per-request middleware that refused non-admins while `_global` was unwritten (the
    # 2026-09-02 ruling) is gone: every authenticated subject is served whatever `_global` holds.

    # A RUNTIME FAULT IS NEVER A 500 (P18). Every door a dispatch can come through — the chat, the
    # internal sink, an event, a routine's run-now — answers a failed spawn with the TYPED fault
    # (`shared.runtime_fault`): 502 when the runtime answered wrongly, 503 when it is down or full.
    # The chat route handles its own (it also withdraws the turn); this is the floor under the rest.
    @app.exception_handler(attach_mod_NoHome)
    async def _no_home(_request, _exc):  # noqa: ANN001
        from fastapi.responses import JSONResponse  # noqa: PLC0415
        return JSONResponse(status_code=409, content={"detail": {
            "refused": "no workspace to write to", "said": attach_mod_NoHome.message}})

    @app.exception_handler(RuntimeFault)
    async def _runtime_fault(_request: Request, fault: RuntimeFault) -> JSONResponse:
        return JSONResponse(status_code=fault.http_status, content=unit_faults_mod.answer(fault))

    # NO WORKSPACE, NO WORKER: a person's first workspace could not be created, so nothing ran.
    @app.exception_handler(dispatch_mod.WorkspaceUnavailable)
    async def _workspace_unavailable(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": dispatch_mod.WorkspaceUnavailable.detail})

    # NO GIT CREDENTIAL WITHOUT THE BROKER, AND NEVER A SILENT ANONYMOUS RUN. Git tokens and deploy
    # keys live in the credential broker only (ADR-0040); when it is unconfigured, down, or cannot
    # act for this person, every door that needs one answers this typed refusal.
    @app.exception_handler(git_secret_store.GitStoreUnavailable)
    async def _git_store_unavailable(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc), "fault": git_secret_store.FAULT})

    app.state.dispatcher = dispatcher
    app.state.sessions = sess
    # Reachable for the operator seams that rename a workspace and for the tests that prove a
    # rename moves nothing else.
    app.state.workspace_registry = workspace_registry
    # THE ORG BOUNDARY (architecture A1): every workspace access check asks identity for the
    # viewer's org (orgs.OrgDirectory, cached). One org per install: every answer is the default org.
    if settings is not None:
        from control_plane import orgs as _orgs_mod  # noqa: PLC0415
        _orgs_mod.configure_from_settings(settings)
    app.state.live_meetings = live
    app.state.scheduler = scheduler
    app.state.session_store = session_store
    app.state.notifier = notifier
    app.state.llm_budget = getattr(dispatcher, "_llm_budget", None)
    if settings is not None:
        # An out-of-store `_global` is read where the worker mount serves it from, not from a stale
        # slot in the store (`system_mounts.global_root`).
        wsr.allow(system_mounts.global_root(settings, wsr.root))
    _internal_secret_value = (settings.internal_api_secret.get_secret_value()
                              if settings is not None else "")
    # The SSE ownership gate's owner-lookup (P0): default = HTTP to meeting-api; injectable for L2 tests.
    _meeting_owner_lookup = meeting_owner_lookup or _http_meeting_owner_lookup(
        settings.meeting_api_url if settings is not None else "", _internal_secret_value)
    # CALLS (ADR-0048 decision 6): the deployment's LiveKit server, and the redeemer that gives a
    # participant joining a session's call that call's transcript. Off without LIVEKIT_URL.
    if livekit is None and settings is not None:
        try:
            livekit = livekit_rooms.LiveKit.from_settings(settings)
        except ValueError as exc:
            logger.error("calls are off: %s", exc)
            livekit = None
    if call_share_redeemer is None and livekit is not None:
        call_share_redeemer = livekit_rooms.http_share_redeemer(
            settings.meeting_api_url if settings is not None else "", _internal_secret_value)
    # The meeting's words, read as the caller (the Highlight scan): same door, same seam style.
    _meeting_transcript_lookup = meeting_transcript_lookup or _http_meeting_transcript_lookup(
        settings.meeting_api_url if settings is not None else "", _internal_secret_value)
    # The ambient schedule digest's rows source (context bundle): TTL-cached meeting-api fetch;
    # injectable for L2 tests, same seam style as meeting_owner_lookup.
    # The post-meeting room's participant ADDRESS → subject resolver; injectable for L2 tests, same
    # seam style as meeting_owner_lookup. See _http_email_subject_lookup for why this door is awkward.
    _email_subject_lookup = email_subject_lookup or _http_email_subject_lookup(
        (settings.admin_api_url if settings is not None else "") or "",
        settings.internal_api_secret.get_secret_value() if settings is not None else "",
        settings.admin_api_token.get_secret_value() if settings is not None else "",
    )
    _schedule_source = schedule_source or schedule_digest_mod.digest_source(
        settings.meeting_api_url if settings is not None else "", mindex.list,
        internal_secret=_internal_secret_value)
    # WHERE A MEETING'S PAGE IS, PUT ON THE ROW ITSELF (Vexa-ai/vexa#1601): default = an owner-scoped
    # annotate on meeting-api; injectable for L2 tests, the same seam style as the two above. The
    # path stops being a thing two services each compose — whoever mints records, everybody reads.
    _meeting_annotator = meeting_annotator or meeting_mint_mod.http_annotator(
        settings.meeting_api_url if settings is not None else "", internal_secret=_internal_secret_value)
    # A CALL'S NAME (who or where, then its topic: call_names, founder O1 2026-10-18) — the same door.
    _meeting_titler = meeting_titler or meeting_mint_mod.http_titler(
        settings.meeting_api_url if settings is not None else "", internal_secret=_internal_secret_value)
    _meeting_note_recorder = meeting_note_recorder or meeting_mint_mod.http_recorder(
        settings.meeting_api_url if settings is not None else "", internal_secret=_internal_secret_value)

    # TOPOLOGY BOUNDARY (Lane M vector 3, gateway-identity.v1): agent-api reads X-User-Id / X-User-Email as
    # ground truth, and that is sound only because of the door installed above — the gateway signs
    # the identity it resolved, `IdentityGuard` verifies the signature and rebuilds every x-user-*
    # header from the signed claims, and an unsigned header is believed only from the internal tier.
    # Restricted-mode invites and the scaffold recipient checks rely on X-User-Email for exactly
    # that reason.

    def subject_of(request: Request) -> str:
        """The authenticated subject (P20): ``X-User-Id`` as the door above let it through — signed
        by the gateway, or asserted by the internal tier. agent-api derives the workspace/chat/quota
        partition from THAT, never from the client body/query, and fails closed (401) when no subject
        is named. A harness's ``default_subject`` applies only to an app built without the door."""
        uid = request.headers.get("x-user-id")
        if uid:
            return uid
        if default_subject and not _identity_guarded:
            return default_subject
        raise HTTPException(status_code=401, detail="missing X-User-Id (agent-api is fronted by the gateway)")

    def _resolve_room(request: Request, subject: str, meeting_id: str,
                      participants: "Optional[list[str]]" = None,
                      names: "Optional[dict]" = None,
                      speakers: "Optional[list[str]]" = None,
                      read_max: Optional[int] = None) -> dict:
        """Turn a caller-named MEETING into the post-meeting room.

        DESKS ARE PERSONAL (founder decision 3, 2026-10-17): the write-up reads the transcript, the
        room's workspace (the meeting's group desk) and explicit shares — never another attendee's
        desk. `participants`, `names`, `speakers` and `read_max` are still accepted from flows (an
        older flows sends them) and change nothing: no address becomes a mount.

        GATES, all fail-CLOSED, in this order:

        0. CALLER TIER — the internal-tier shared secret. The room is a FLOWS/OPERATOR capability:
           the post-meeting run is dispatched by `core/flows` talking to agent-api directly, while
           browser clients reach `/api/chat` through the gateway and hold no internal secret.
        1. ENTITLEMENT — `_meeting_owner_lookup`, the EXISTING meeting access check.
        2. OWNERSHIP — `meeting_room.assert_owner`: the row must be the caller's OWN meeting.
        3. GROUP DESK — `meeting_room.group_workspace_id` reads the meeting's BOUND shared workspace.
           Under decision 22 that is the ONE workspace a room run may write; the dispatcher re-reads
           the subject's role from that workspace's own member list.
        """
        secret = settings.internal_api_secret.get_secret_value() if settings is not None else ""
        provided = request.headers.get("x-internal-secret", "")
        if not secret or not hmac.compare_digest(provided, secret):
            logger.warning("room REFUSED subject=%s meeting=%s reason=not-internal-caller",
                           subject, meeting_id)
            raise HTTPException(status_code=403,
                                detail="the meeting room is an internal-tier capability")
        owned = _meeting_owner_lookup(subject, meeting_id)
        try:
            meeting_room.assert_owner(owned, requester=subject)
        except meeting_room.RoomRefused as e:
            logger.warning("room REFUSED subject=%s meeting=%s reason=%s", subject, meeting_id, e.reason)
            raise HTTPException(status_code=403, detail=e.reason)
        # DECISION 22: the ONE writable desk of a room run is the meeting's GROUP desk, when the
        # meeting is bound to a shared workspace. Server-derived — meeting-api owns the binding
        # (`POST /meetings/{platform}/{native}/workspace`, owner-scoped), so a caller cannot name a
        # group. Returning the id grants nothing: the dispatcher still asks that workspace's own
        # policy/members.json whether THIS subject may write it.
        group = meeting_room.group_workspace_id(owned)
        return {"meeting_id": str(meeting_id), "source": _ROOM_SOURCE, "group_workspace_id": group}

    # ── routines (MVP2) — a scheduled routine compiles to a schedule.v1 cron job whose body is a
    #    unit.v1 dispatch POSTed back to /invocations when due (the runtime owns the durable cron) ──

    # ── events (MVP3) — the GENERIC event-source ingress: any event.v1 Event → a unit.v1 dispatch →
    #    the one Dispatcher. agent-api knows no tool/domain; the unit reaches email/calendar via its
    #    toolbelt. Email-triage, post-meeting, news all POST here (one front door, P6) ──

    def _read_mounts(subject) -> list:
        mounts = active_workspaces(wsr.root, subject)  # own actives (real .attached paths); may raise ValueError
        try:
            mounts = mounts + shared_active_mounts(wsr.root, subject, mindex.list(subject))
        except Exception:  # noqa: BLE001 — a shared-mount hiccup must not break a plain own-workspace read
            pass
        return mounts

    def _read_target(request: Request, slug: Optional[str], *, write: bool = False) -> Path:
        """Resolve which workspace dir a read or write targets, returning its ABSOLUTE PATH. Default (no
        slug) = the caller's primary baseline. A `slug` addresses ANOTHER mount in the caller's active set —
        their own non-primary private workspaces (which live under .attached, NOT <root>/<slug>) OR a SHARED
        workspace they're a member of. The set is built for THIS subject (own actives +
        shared_active_mounts over their memberships), which is what lets the KNOWLEDGE panel render one
        section per active mount without leaking arbitrary workspaces.

        THE MOUNT SET IS NOT THE AUTHORIZATION, and both fall-throughs below exist because it was
        mistaken for one. It is a per-session DISPLAY state — a workspace switched off, an index row gone
        stale, a chat whose own mount set parked everything else — while the GRANT is a member row in the
        workspace's own git. So a read reaches, beyond the mount set: any signed-in subject to another
        person's DESK (the ruling below), and any MEMBER to the shared workspace they belong to
        (Vexa-ai/vexa#1643). Both are exactly what `access_for` already answers `readable` for, which is
        the point — a resolver that says you may open something and an endpoint that refuses it is worse
        than either answer alone.

        ``write=True`` STOPS THERE, and that asymmetry is the founder's ruling of 2026-09-02: a desk is
        **readable by any signed-in member of this instance and writable by its owner**. So a read may fall
        through to another person's desk (below) and a write may never. `write=True` is therefore exactly
        today's behaviour, unchanged, and the widening is confined to the read path — which is the only way
        to add it without weakening a write seam by accident.

        The read fall-through is not a convenience: without it the link resolver would answer `readable` for
        a colleague's desk and the panel would then 403 on the click. A chip that says you may open
        something and an endpoint that refuses it is worse than either answer alone."""
        subject = subject_of(request)
        target = (slug or "").strip()
        # THE ADMIN ACCOUNT ADDRESSES `_global` AND `_system`, NOTHING ELSE (admin_account_scope, seam
        # 2). Not its own desk — it has none — and not anybody else's workspace, read or write. Asked
        # only when the slug is something else, so the company layer's own reads cost no lookup.
        if (not admin_account_scope.confined_slug(target, global_slug=system_mounts.GLOBAL_SLUG,
                                                  system_slug=system_mounts.SYSTEM_SLUG)
                and settings is not None
                and global_layer.is_admin_account(settings, str(subject))):
            raise HTTPException(status_code=403, detail=admin_account_scope.REFUSAL)
        # `personal` (or `desk`) is what the MCP verbs call the person's own workspace
        # (`ceiling.WRITE_SLUG_HELP`). Every verb that writes knew the word; the tree, read and
        # git reads did not, so a new person's first `workspace_tree(slug="personal")` answered
        # 403 (Vexa-ai/vexa#1783). It names the DESK, exactly as an omitted slug does.
        if target in DESK_ALIASES:
            target = ""
        # _system — the caller's OWN private-system workspace (RW, surfaced hidden-by-default in the files
        # panel). It's a per-subject dispatch mount, not in the active set, so authorize it directly here:
        # it can only ever resolve to THIS subject's own .system store — never another user's.
        if target == system_mounts.SYSTEM_SLUG:
            # A turn other people read never reaches the person's private system store.
            if identity_token.is_shared(request.headers):
                require_in_ceiling(request, target)
            return system_mounts.system_store_path(wsr.root, subject)
        # The _global org tier is readable by EVERY subject — it is mounted ro into every worker,
        # so the read API mirrors that; writes still go only through the admin's worker mount.
        if target == system_mounts.GLOBAL_SLUG:
            if write:
                # read by everyone; WRITTEN by the admin account alone (founder ruling 2026-10-11),
                # and a dispatch of it only inside its ceiling. Every write door resolves here, so
                # no route can reach `_global` for a write without this answer. Fails closed: no
                # settings, no identity answer — nobody writes it.
                require_in_ceiling(request, target)
                if settings is None or not global_layer.is_admin_account(settings, str(subject)):
                    raise HTTPException(status_code=403, detail="only the admin account may write into _global")
            g = _global_root()
            if g.exists():
                return g
            raise HTTPException(status_code=404, detail="the organisation tier is not configured")
        # THE DISPATCH'S CEILING, for a worker dispatched without a person: a named workspace must be
        # in the isolation set it was granted. Checked before any resolution, so a workspace outside
        # the set is refused the same way whether or not it exists. A READ is held to the read
        # ceiling (what the dispatch may write, plus what it has mounted read-only), a write to the
        # write ceiling (Vexa-ai/vexa#1783).
        if write:
            require_in_ceiling(request, target)
        else:
            require_read_in_ceiling(request, target)
        # A WORKSPACE PRINCIPAL (D2, a room's turn under VEXA_ROOM_WS_PRINCIPAL) is W's writer and a
        # reader of what its ceiling mounts read-only — and nothing else: it has no desk, no home and
        # no memberships of its own, so the person paths below would refuse it. identity matched the
        # token's workspace to the `principals` table; the ceiling checks above already confined the
        # slug. W must still exist in the platform's policy store (S1-A; unreadable = 503, FD3), and
        # every write keeps the privacy hold (S1-D) — its readers are all of W's members.
        if identity_token.is_workspace_principal(request.headers):
            own = (request.headers.get(identity_token.DELEGATION_HEADERS["principal_workspace"]) or "").strip()
            if not target or target in (system_mounts.SYSTEM_SLUG,) or (write and target != own):
                raise HTTPException(status_code=403, detail="not authorized for this workspace")
            try:
                roster = membership_mod.read_members(wsr.root, target)
            except MembershipError as e:
                if e.status == 503:
                    raise HTTPException(status_code=503, detail="policy_unreadable") from None
                roster = []
            if target == own and not roster:
                raise HTTPException(status_code=403, detail="not authorized for this workspace")
            d = membership_mod._ws_dir(wsr.root, target)
            if d.is_dir():
                return d
            raise HTTPException(status_code=403, detail="not authorized for this workspace")
        # once per membership read scope: a page resolves a dozen workspaces for one person
        mounts = membership_mod.scope_memo(("read_mounts", str(wsr.root), str(subject)),
                                           lambda: _read_mounts(subject))
        if not target or target == subject:
            # THE DESK, never "whatever is mounted first" (Vexa-ai/vexa#1783, founder 2026-10-15):
            # with an attached repo first in the set, "personal" used to read and WRITE that repo.
            desk = next((m for m in mounts if m.desk), None)
            # …and never a Personal the person HID: then the home (#1783)
            return Path(desk.path) if desk else home_dir_for(wsr.root, subject)
        for m in mounts:
            if m.slug == target:
                # A MOUNTED MATCH IS NOT THE SAME AS A WRITABLE ONE. `shared_active_mounts` mounts
                # a viewer's workspace too (`write=False`) — read this far unguarded, `write=True`
                # returned it anyway, so any viewer of any currently-active shared workspace could
                # write to it via this path, role checked nowhere. Fall through instead of
                # returning: the ownership check below re-derives the real role authoritatively
                # and gives the correct 403 for exactly this subject.
                if write and not m.write:
                    break
                return Path(m.path)
        # ANOTHER PERSON'S DESK — readable, never writable (the ruling above). The registry is asked
        # rather than the directory layout, so this can only ever resolve something that IS a desk:
        # a group the caller does not belong to still 403s here, and `_system` has no registry row
        # at all, by construction, precisely so nothing can reach it this way.
        if not write and subject:
            rec = workspace_registry.by_slug(target)
            if (rec and rec.get("kind") == "desk" and ids_mod.addressable(rec, wsr.root)
                    and ids_mod.private_owner(rec, wsr.root) is None):
                d = Path(str(rec.get("dir") or ""))
                if d.is_dir():
                    return d
        # …AND A SHARED WORKSPACE THIS CALLER IS A MEMBER OF, MOUNTED OR NOT (Vexa-ai/vexa#1643).
        # The READ twin of the write fix directly below, and the same divergence: the mount set is a
        # per-session DISPLAY state, membership is the grant, and a page is readable because of the
        # grant. A member who had switched a workspace off — or, far more commonly, whose CHAT
        # switched it off for them, since `mountSet` parks every shared workspace outside the chat's
        # own set on every open — met the identical 403 a stranger gets, on a page the link resolver
        # had already told them was `readable`.
        #
        # That mismatch is not a cosmetic one and this function's own docstring says so about the
        # desk fall-through immediately above: "a chip that says you may open something and an
        # endpoint that refuses it is worse than either answer alone". `access_for` answers off
        # `policy/members.json`; so, now, does this.
        #
        # ANY ROLE READS — viewer included, which is the whole of "readable by everyone it is shared
        # with". WRITE does not come through here: it is the branch below, still gated on
        # `require_role(..., "contributor")`, so a viewer reads and does not write.
        if not write and target and subject:
            try:
                member_role = membership_mod.is_member(wsr.root, target, subject)
            except MembershipError:
                member_role = None      # a slug that is not addressable is not a membership question
            if member_role is not None:
                d = membership_mod._ws_dir(wsr.root, target)
                if d.is_dir():
                    return d
        # OWNERSHIP, NOT MOUNT STATE (F196/F198/F200). The active set built above is a per-session
        # DISPLAY toggle — `shared_active_mounts` drops a workspace the subject switched off
        # (`hidden_shared_set`) even though their membership is unchanged — so a write to a shared
        # workspace the caller genuinely owns or contributes to 403'd here whenever it happened not
        # to be "on" for THIS mount set, the identical answer a stranger gets. The docstring above
        # already promises "authorized... by construction: own actives + shared_active_mounts over
        # their memberships" — which only holds if membership and mount state can never diverge, and
        # `hidden_shared_set` is exactly a way they do.
        #
        # The authoritative answer is one call away and already the pattern this module uses
        # correctly elsewhere: `_require_shared_write` (this file, the parallel MANAGEMENT-write
        # gate) calls the same `require_role`, which reads `policy/members.json` directly — the
        # same authority `shared_active_mounts` itself defers to via `is_member`, just not gated on
        # whether the workspace happens to be mounted right now.
        if write and target and subject:
            try:
                membership_mod.require_role(wsr.root, target, subject, "contributor")
            except MembershipError:
                pass  # not a member, or below contributor — the 403 below is the real answer
            else:
                d = membership_mod._ws_dir(wsr.root, target)
                if d.is_dir():
                    return d
        raise HTTPException(status_code=403, detail="not authorized for this workspace")

    def _manage_dir(request: Request, slug: Optional[str]) -> Path:
        """Resolve a workspace dir for a MANAGEMENT op (git sync, purpose) — unlike ``_read_target`` this
        also reaches the caller's PARKED slots (a workspace need not be mounted to manage it). Own slots
        first (active or parked); a slug that isn't one of them but IS a shared workspace the caller belongs
        to resolves to the shared dir. Neither path can ever reach another user's private workspace. A
        named workspace outside a delegated dispatch's ceiling is refused before anything resolves."""
        require_in_ceiling(request, slug)
        subject = subject_of(request)
        try:
            # NO SLUG IS THE PERSON'S HOME (#1783): Personal while it is on, never a switched-off one.
            if not (slug or "").strip():
                return home_of(wsr, subject)
            return workspace_dir_for(wsr.root, subject, slug)
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid subject")
        except KeyError:
            pass
        target = (slug or "").strip()
        try:
            if target and membership_mod.is_member(wsr.root, target, subject) is not None:
                return membership_mod._ws_dir(wsr.root, target)
        except MembershipError:
            pass                # not one workspace name: nothing to manage
        raise HTTPException(status_code=404, detail="workspace not found")

    def _repo(raw: "Optional[str]") -> "Optional[str]":
        """The value a PERSON typed into "Repository", normalized — or a 422 they can act on.

        It runs before a subprocess exists, which is the whole point: on 2026-09-02 a PAT pasted into
        that field was handed straight to ``git clone``, and git's "repository '<the token>' does not
        exist" put the secret in the error card, the response body and the browser console. A
        validator that runs after the clone has not protected anything.

        422 rather than 400 because the field is well-formed JSON and semantically wrong — and the
        detail is the sentence itself, which the terminal's presenter shows verbatim."""
        try:
            url = repo_ref.normalize(raw)
            # …and the TRANSPORT gate, on the CANONICAL url rather than the raw one: normalize has
            # already expanded the bare `owner/repo` shorthand, which names no scheme and would
            # otherwise read as a path on this server. `ext::sh -c …` is a git URL that runs a shell
            # command and `file:///etc` is one that reads this host's disk; both are well-formed,
            # which is exactly why a shape check alone does not catch them.
            repo_ref.assert_fetchable(url)
            return url
        except repo_ref.RepoRefError as exc:
            # LOG THE KIND, NEVER THE VALUE. "someone pasted a token" is the operational signal; the
            # token is the thing we are refusing to have anywhere at all.
            logger.warning("repository field refused (kind=%s)", exc.kind)
            raise HTTPException(status_code=422, detail=exc.sentence)

    def _require_shared_write(subject: str, slug: Optional[str]) -> None:
        """A no-op for the caller's OWN workspaces; for a SHARED one, refuse anyone below contributor.
        (``_manage_dir`` resolves a workspace a viewer may READ — that is the right gate for status and
        for reading the purpose, and the wrong one for anything that rewrites the tree or the purpose.)"""
        target = (slug or "").strip()
        if not target or target == subject:
            return
        try:
            workspace_dir_for(wsr.root, subject, target)
            return                                   # one of their own slots — their own business
        except (ValueError, KeyError):
            pass
        try:
            membership_mod.require_role(wsr.root, target, subject, "contributor")
        except MembershipError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc))

    def _clone_fn(cred: "wcreds.Credential"):
        """The clone callable for one credential: the default clone, pre-bound to the deploy key's
        ``GIT_SSH_COMMAND`` when there is one. Uses ``workspace_attach``'s existing injection seam, so
        no signature anywhere else has to learn about ssh."""
        from control_plane.workspace_attach import _git_clone as _default_clone
        if cred.ssh_env:
            return functools.partial(_default_clone, ssh_env=cred.ssh_env)
        return _default_clone

    # ── THE SCAFFOLD (PRD 5.5) ──────────────────────────────────────────────────────────────────
    #
    # One record per moment a person arrives at, minted by the flow that creates the touch, read by
    # BOTH renderers: the terminal draws its header, tabs and focus from it, and the agent's first
    # turn is its opening and its refs. Before it existed, each renderer composed its own half out
    # of whatever it could find, and the two disagreed in every way the alpha ledger records.

    def _global_root() -> Path:
        """Where `_global` actually is, from agent-api's own filesystem — `system_mounts.global_root`,
        the same answer the worker mount and every writer use, so a preset the admin wrote is the
        preset this reads."""
        if settings is None:
            return wsr.root / system_mounts.GLOBAL_SLUG
        return system_mounts.global_root(settings, wsr.root)

    def _internal_caller(request: Request) -> bool:
        secret = settings.internal_api_secret.get_secret_value() if settings is not None else ""
        provided = request.headers.get("x-internal-secret", "")
        return bool(secret) and hmac.compare_digest(provided, secret)

    def _meeting_row_for_scaffold(rec: dict, subject: str) -> "dict | None":
        """The meeting ROW behind a scaffold, read as whoever can actually see it.

        The recipient FIRST — for their own meeting that is the honest reader. Then the minter
        (`provenance.minted_by`, the organiser's uid), because an attendee who has not yet redeemed
        their share cannot read the row at all, and a phase resolved from nobody is how an emailed
        link ends up telling a person their finished meeting is upcoming (ledger F4). The row is
        the meeting's own truth either way; only the reader changes."""
        mid = str(rec.get("meeting") or "")
        if not mid.isdigit():
            return None
        for reader_uid in (str(subject or ""), str((rec.get("provenance") or {}).get("minted_by") or "")):
            if not reader_uid:
                continue
            row = _meeting_owner_lookup(reader_uid, mid)
            if isinstance(row, dict):
                return row
        return None

    def _scaffold_state(rec: dict, subject: str, row: "dict | None") -> dict:
        """`refs.state`, RE-CHECKED at open. Computed at mint against what the mail was written for
        and again here against what is true when they click — days apart, and for a stranger who
        signed in meanwhile it is a different answer. A record that only carried the mint-time
        state would tell the agent to introduce itself to somebody it has been talking to."""
        desk = scaffolds_mod.desk_state(wsr.root, subject) if subject else "new"
        return {"desk": desk, "group": scaffolds_mod.group_state(wsr.root, scaffolds_mod.group_workspace_of(row))}

    def _scaffold_view(rec: dict, subject: str) -> dict:
        """The record as its reader gets it: the stored fields, the phase resolved from the meeting
        ROW, the state re-checked, the header derived, and the opening ALREADY SUBSTITUTED.

        The substitution happens here and not in the client because a client that composes text is
        a second author of the first thing the agent is told — which is the defect this whole record
        exists to remove. The terminal reads `opening_text` and writes nothing of its own.

        THE WIRE SHAPE IS THE INTERFACE, and it is pinned on the client side in exactly one function
        (`clients/terminal/src/minutes/scaffold.ts` `parseScaffold`). Field names here follow that
        function deliberately — flat `opening_preset` / `opening_text`, `refs.when` as RENDERED TEXT,
        timestamps as ISO strings — because two halves of one contract built the same afternoon is
        precisely how the `room_read` / `room_participants` mismatch 422'd every dispatch. Where the
        two must differ, BOTH shapes ship rather than one silently losing:
          · `provenance` is the record's OBJECT (flow · reaction · run · minted_by — a string cannot
            carry it); `provenance_line` is the same thing rendered for a panel to show.
          · `refs.when` is the rendered line and `refs.when_epoch` is the number the record stores.
        """
        row = _meeting_row_for_scaffold(rec, subject)
        phase = scaffolds_mod.phase_of(row)
        state = _scaffold_state(rec, subject, row)
        refs = dict(rec.get("refs") or {})
        refs["state"] = state
        row_data = (row or {}).get("data") if isinstance((row or {}).get("data"), dict) else {}
        title = refs.get("title") or (row_data or {}).get("title") or ""
        # `when` on the record is an EPOCH (the record's own shape). A caller that already rendered
        # it in the recipient's own zone (flows does, `_their_clock`) passes `when_text` and that
        # wins — the person's clock beats ours. The wire carries the TEXT under `when`, because that
        # is what a panel and a preset both need; the number stays available beside it.
        when_epoch = refs.get("when")
        when_text = refs.get("when_text") or _epoch_text(when_epoch)
        refs["when"] = when_text
        if when_epoch is not None:
            refs["when_epoch"] = when_epoch
        refs.pop("when_text", None)
        # THE NATIVE ID. `meeting:note` resolves to `kg/entities/meeting/<native>.md` while the
        # canvas binds to the ROW id — two different identifiers, and the client can only hold one
        # of them from the link. It comes off the row, never off the record: a native id remembered
        # at mint would be a second copy of a fact the meetings domain owns.
        native = str((row or {}).get("native_meeting_id") or "") or None
        fm, body = scaffolds_mod.read_preset(_global_root(), str(rec.get("opening") or ""))
        mounts = list(rec.get("workspaces") or [])
        prompt = scaffolds_mod.substitute(body, {
            "meeting": rec.get("meeting") or "the meeting in view",
            "title": title or "the meeting in view",
            "when": when_text,
            "state": scaffolds_mod.state_token(state["desk"], state["group"]),
            "ws": next((m for m in mounts if m != system_mounts.GLOBAL_SLUG), ""),
            "workspace": scaffolds_mod.WORKSPACE_WORD,
            "today": time.strftime("%Y-%m-%d"),
        })
        prov = rec.get("provenance") or {}
        view = {
            "id": rec.get("id"),
            "kind": rec.get("kind"),
            "who": rec.get("who"),
            "meeting": rec.get("meeting"),
            "native": native,
            # RESOLVED, never stored. `null` means the row could not be read — an honest "we do not
            # know", which the renderer must treat as "keep the meeting's own layout", never as post.
            "phase": phase,
            "workspaces": mounts,
            "refs": refs,
            "opening_preset": rec.get("opening"),
            "opening_label": fm.get("label") or str(rec.get("opening") or "").replace("-", " "),
            # The text the agent is given, machinery-marked. The terminal renders none of it:
            # "the human sees turns, the agent sees instructions". Filled in below, once the rest of
            # the view exists — the facts are composed FROM it.
            "opening_text": "",
            "tabs": list(rec.get("tabs") or []),
            "focus": rec.get("focus") or "",
            # DERIVED, not stored (the record says so): the phase word comes off the row we just
            # read, so a link clicked three days late cannot announce "upcoming" about a meeting
            # that has happened. No phase means the word is simply absent — never a guess.
            "header": {"title": title or (fm.get("label") or ""),
                       "flavor": ("meeting · " + _PHASE_WORD[phase]) if phase
                                 else ("meeting" if rec.get("meeting") else "chat"),
                       "when": when_text},
            "provenance": prov,
            "provenance_line": _provenance_line(prov, rec.get("minted_at")),
            "minted_at": _iso(rec.get("minted_at")),
            "redeemed_at": _iso(rec.get("redeemed_at")),
            "redeemed_by": rec.get("redeemed_by"),
            # WHETHER the transcript share was handed over, never WHAT it is (R-A08). This route is
            # what a panel polls; a capability that rode every read would be a capability in every
            # log that traffic touches — the shape the row exists to remove, one surface along.
            # `has_share` is what the client branches on to decide whether to ask for it at all.
            "has_share": bool(rec.get("share_token")),
            "share_handed_at": _iso(rec.get("share_handed_at")),
        }
        # THE FACTS RIDE WITH THE OPENING, NOT WITH THE RECORD ID (2026-09-06, live).
        #
        # They used to be added in exactly one place — `scaffolds.turn_prompt`, which runs only when
        # the client sends `scaffold_id` back on the turn — and `opening_text` was the ask alone. The
        # terminal drops the id for `hand-link` records (`MinutesShell.tsx`), the admin's setup
        # conversation is reached through precisely that kind (`/?setup=global` mints one via
        # `POST /api/scaffolds/hand`), and so the turn that most needed the person's own address was
        # the one turn composed without it: the agent opened by telling the founder that the only
        # clue it had about his organisation was the address this deployment sends mail from.
        #
        # The rule now is the record's own rule one level down: what the agent must know travels
        # with the text it travels in. A client may hand back the id or the composed opening; both
        # produce the same turn, and no client can drop the facts by omitting a field.
        # `turn_prompt` stays idempotent (it tests for the heading), so the dispatch path composes
        # exactly one block, whichever way it arrives.
        view["opening_text"] = (scaffolds_mod.OPENING_RULE + scaffolds_mod.facts_block(view)
                                + "\n\n" + prompt + scaffolds_mod.MACHINERY_NOTE)
        return view

    def _scaffold_is_for(rec: dict, request: Request, subject: str) -> bool:
        """May THIS caller read this scaffold? The recipient, the instance admin, or the service key.

        The recipient is matched on the gateway-injected address first (the cheap, exact answer) and
        on the resolved subject second, because a scaffold minted for a stranger names an ADDRESS
        and only becomes a subject when they sign in."""
        who = str(rec.get("who") or "").strip().lower()
        email = (request.headers.get("x-user-email") or "").strip().lower()
        if email and who and email == who:
            return True
        if rec.get("redeemed_by") and str(rec["redeemed_by"]) == str(subject):
            return True
        resolved = _email_subject_lookup(who) if who else None
        if resolved and str(resolved) == str(subject):
            return True
        return bool(global_layer.is_admin(settings, str(subject)))

    def _scaffold_recipient_is(rec: dict, request: Request, subject: str) -> bool:
        """Is this caller THE RECIPIENT — the three identity tests `_scaffold_is_for` runs, minus its
        admin clause and with no service-key door.

        Two predicates on purpose, because the two questions are different. Reading a scaffold is a
        support surface and an instance admin has a reason to be on it. The transcript SHARE is a
        bearer grant on somebody else's meeting: *may debug this record* is not *may watch this
        meeting*, and collapsing them would hand every admin a capability the record was minted to
        give one person (R-A08)."""
        who = str(rec.get("who") or "").strip().lower()
        email = (request.headers.get("x-user-email") or "").strip().lower()
        if email and who and email == who:
            return True
        if rec.get("redeemed_by") and str(rec["redeemed_by"]) == str(subject):
            return True
        resolved = _email_subject_lookup(who) if who else None
        return bool(resolved and str(resolved) == str(subject))

    def _compose_and_mint(*, who: str, subject: str, kind: str, opening: str, fm: dict,
                          mid: str, mounts: list, group, refs_in, tabs, focus, provenance,
                          share_token=None) -> dict:
        """Build the record and mint it. ONE composition, both mint routes.

        Factored when the hand-link route landed: two routes composing the same record from the same
        helpers is how the halves of one contract drift, and the fields that would drift here are
        the ones that decide what an agent is told about a person."""
        refs = dict(refs_in or {})
        # THE RECIPIENT'S OWN ADDRESS IS A FACT OF THE TURN, and the derived domain is the only
        # anchor a first setup conversation has. Both are computed HERE, from `who`, rather than
        # asked of the caller: the mint already knows the address (it is the record's identity), and
        # a caller that had to pass them could pass a different pair than the one the record is
        # bound to. `domain` is "" for a placeholder like `.test` — see scaffolds.company_domain —
        # which the preset reads as "no signal", so it asks cold instead of naming a fake company.
        refs.setdefault("who", who)
        domain = scaffolds_mod.company_domain(who)
        if domain:
            refs.setdefault("domain", domain)
        refs["state"] = {"desk": scaffolds_mod.desk_state(wsr.root, subject) if subject else "new",
                         "group": scaffolds_mod.group_state(wsr.root, group)}
        return scaffolds.mint({
            "who": who,
            "kind": kind,
            "meeting": mid or None,
            "workspaces": mounts,
            "refs": refs,
            "opening": opening,
            "tabs": tabs if tabs is not None else scaffolds_mod.frontmatter_list(fm, "tabs"),
            "focus": focus if focus is not None else (fm.get("focus") or ""),
            "provenance": dict(provenance or {}),
            # THE SHARE LIVES ON THE RECORD, NOT IN THE LINK (R-A08). The recipient redeems it
            # against the scaffold id over an authenticated request; nothing puts it in a URL.
            "share_token": str(share_token) if share_token else None,
        })

    # ── ROUGH EDGES (PRD decision 33) ───────────────────────────────────────────────────────────
    def _friction_subject(request: Request) -> str:
        """Who filed it, BEST-EFFORT — never a refusal.

        Every other read on this service fails closed without `X-User-Id`, and this one must not.
        The rig's `report_friction` has always been documented NO ACCOUNT NEEDED, the worker that
        auto-files may have no principal, and the single most valuable report available is the one
        from a session so broken it has no identity left. **A friction report we cannot attribute is
        worth more than one that was never filed**, and refusing it would silence exactly the class
        of failure this loop exists to catch (ledger F70).

        The exposure is a write with no caller. It is bounded by the record itself: every field is
        length-capped in `shared/friction.py`, and the dedup key folds a flood of identical reports
        into ONE row with a counter."""
        return (request.headers.get("x-user-id") or "").strip()

    def _entity_mounts(subject: str, request: Request) -> list:
        """`[{slug, path}]` for every workspace this subject has mounted — their own actives plus
        the shared ones their membership grants — that ``request`` may read under a delegated
        dispatch's ceiling (`ceiling.reads_within`; the subject's own desk is always in it). Read
        for ONE purpose: to know which OTHER workspace already holds a page for a name, so the link
        into it can be written by id.

        Fails soft to an empty list, which is the single-workspace behaviour: an entity write must
        never fail because the mount table could not be read."""
        out: list = []
        try:
            desk = Path(wsr.workspace_dir(subject)).resolve()
        except ValueError:
            return out
        try:
            mounts = active_workspaces(wsr.root, subject)
        except Exception:  # noqa: BLE001
            return out
        try:
            mounts = mounts + shared_active_mounts(wsr.root, subject, mindex.list(subject))
        except Exception:  # noqa: BLE001
            pass
        for m in mounts:
            if m.path and (Path(m.path).resolve() == desk or reads_within(request, m.slug)):
                out.append({"slug": m.slug, "path": m.path})
        return out

    # ── workspace lifecycle (SCAFFOLD / TODO(phase-6)) — init from a validated template, swap which
    # validated workspace/template the next dispatch mounts. The seams exist downstream (seeding.seed_workspace
    # for init; VEXA_WORKSPACE_REPO/REF in dispatch/spawn for swap, bridge resolves per-meeting) — Phase 6
    # surfaces them here and wires the slim-client init_workspace()/use_workspace().

    # ── workspace identity + link resolution (PRD decision 26) ──────────────────────────────────
    #
    # "Hash ID to every workspace? workspaces interconnected together. If a workspace is not
    # available, it's okay — by design." (founder, 2026-09-02). Three reads, and the third one is
    # the product: a reader hands the server the refs in front of them and gets back, per ref, what
    # it points at NOW and whether they may open it.

    def _ws_is_member(root, slug, subject):
        """The membership check the access rule injects — the authoritative git roster, never the index."""
        return membership_mod.is_member(root, slug, subject)

    def _ws_sync(slug: str, **kw):
        """Re-point the registry at a workspace that just moved. Best-effort by design: a failure
        here costs a stale row that the next startup migration repairs, and it must never fail the
        act that moved the workspace. Only for an act that created or moved a tree (or the caller's
        own desk): a slug a request names goes through `_ws_lookup`."""
        try:
            return ids_mod.sync_workspace(wsr.root, slug, registry=workspace_registry, **kw)
        except Exception as exc:  # noqa: BLE001
            logger.warning("workspace-id sync failed for %s: %s: %s", slug, type(exc).__name__, exc)
            return None

    def _ws_lookup(slug: str):
        """A slug a request names that the registry does not know: re-point the record its tree
        already carries, or None. Registers nothing (`workspace_ids.resolve_slug`)."""
        try:
            return ids_mod.resolve_slug(wsr.root, slug, registry=workspace_registry)
        except Exception as exc:  # noqa: BLE001 — a lookup that fails is a miss, never a 500
            logger.warning("workspace-id lookup failed for %s: %s", slug, type(exc).__name__)
            return None

    def _ws_here(request: Request, slug: Optional[str]):
        """The reader's CURRENT workspace record — the one an in-workspace `[[Title]]` resolves in.

        A slug the caller may not read resolves to None rather than to that workspace: the ref
        would otherwise be answered out of somebody else's tree because the READER named it. A slug
        outside a delegated dispatch's read ceiling is refused."""
        require_read_in_ceiling(request, slug)
        subject = subject_of(request)
        rec = workspace_registry.by_slug(slug) if slug else workspace_registry.by_slug(str(subject))
        if rec is None and slug:
            rec = _ws_lookup(slug)
        if rec is None and not slug:
            rec = _ws_sync(str(subject), kind="desk", owner=str(subject))
        if rec is None:
            return None
        access = ids_mod.access_for(rec, subject, root=wsr.root, is_member=_ws_is_member)
        return rec if access == ids_mod.ACCESS_READABLE else None

    # ── the additive mount set (WP-A2.1): ACTIVE-SET membership over swap's park/restore machinery ──────

    # ── workspace membership + invites + roles (Lane M) ───────────────────────────────────────────
    # The access layer for SHARED workspaces. Authoritative store = the platform's policy store at
    # <root>/.policy/<workspace_id>/ (PRD 0.13.4 D5), outside every workspace mount; the tree's
    # policy/members.json is a platform-written MIRROR (committed via membership_mod.policy_commit)
    # that nothing reads for access, and caller routes cannot reach policy/ at all. Index =
    # users.data.memberships[] over the injected port. INVITES live at <root>/.invites/<workspace_id>.json
    # (Vexa-ai/vexa#1645). is_member(workspace_id, subject) -> role|None is the seam Lane A calls.
    # Legacy in-tree rosters are adopted into the store ONCE, here at start, and the store records it:
    # no tree is read for policy after this (workspace_membership.migrate_policy_store).
    try:
        membership_mod.migrate_policy_store(wsr.root)
    except Exception as _exc:  # noqa: BLE001 — never block boot; an unadopted workspace refuses its members
        logging.getLogger(__name__).warning("policy store migration at start failed: %s", _exc)
    # A roster change reaches every running unit that mounts the workspace at once (M2-b): the
    # audience its worker's commit hold reads is re-read from the store (mount_audience). And a person
    # the workspace no longer has leaves its closed rooms (D36): their registry rows go.
    from control_plane import mount_audience as _mount_audience  # noqa: PLC0415
    from control_plane import room_membership as _rooms_follow  # noqa: PLC0415

    def _on_roster_change(_root, _ws):
        if session_store is not None and hasattr(session_store, "closed_rooms"):
            _rooms_follow.follow_workspace(session_store, _root, _ws)
        if hasattr(dispatcher, "_redis"):
            _mount_audience.refresh(dispatcher._redis(), _root, _ws)

    membership_mod.set_roster_listener(_on_roster_change)
    # M2: notification rows written before 0.13.4 hold the invite TOKEN in their link; rewrite them to
    # the invite's id once, at start (idempotent).
    if notifier is not None:
        def _token_to_ref(tok: str):
            found = membership_mod.find_invite(wsr.root, tok)
            return (found[0], found[1].get("id")) if found else None
        _scrubbed = notifier.scrub_invite_tokens(_token_to_ref)
        if _scrubbed:
            logging.getLogger(__name__).info("notifications: %d invite link(s) rewritten to invite ids", _scrubbed)
    def _pc(ws, message):
        return membership_mod.policy_commit(ws, message)

    def _member_error(exc: MembershipError):
        return HTTPException(status_code=exc.status, detail=str(exc))

    # ── LOADING AN EXISTING REPO (the "we already have a workspace on GitHub" path) ────────────────
    #
    # Two lanes, one mechanic. A person's own desk swaps through ``POST /api/workspace/swap``; a GROUP
    # workspace swaps through here. The difference that needs a route of its own is authorization: a
    # desk belongs to its subject, a group belongs to a member list, and replacing a group's tree is a
    # WRITE — so a viewer is refused, and the member list itself is carried across the swap by
    # ``attach_shared_workspace`` (it lives inside the tree being replaced).

    def _workspace_key(subject: str, slug: Optional[str]) -> str:
        """The deploy-key name for a target: a shared workspace keys by its id (the key belongs to the
        WORKSPACE, so every member's pull uses the same one), a person's desk by subject."""
        target = (slug or "").strip()
        binding = attached_workspaces(wsr.root, subject).get("slots", {}).get(target, {}).get("credential_workspace")
        if binding:
            # THE KEY MOVES WITH THE REPOSITORY (Vexa-ai/vexa#1783, founder 2026-10-15: "sync biz
            # workspace with github" failed — biz was imported with the deploy key of a shared
            # workspace that was later removed). The binding was authorized at import, by the owner
            # of the source; the key it names outlives the workspace that minted it. While the
            # source EXISTS the owner check still holds — an id now held by someone else is refused.
            # …but only for the person who STORED that key: an orphaned key is never inherited by
            # somebody else (founder rule, 2026-10-15) — they reconnect GitHub instead.
            key = deploy_keys_mod.workspace_key(workspace_id=binding)
            if (wsr.root / binding).is_dir():
                try:
                    membership_mod.require_role(wsr.root, binding, subject, "owner")
                except MembershipError as exc:
                    raise HTTPException(status_code=403, detail="Repository credential workspace is no longer accessible") from exc
            elif deploy_keys_mod.stored_by(wsr.root, key) != str(subject):
                raise HTTPException(status_code=403, detail=ORPHANED_CREDENTIAL)
            return key
        if target and target != subject and membership_mod.is_member(wsr.root, target, subject) is not None:
            return deploy_keys_mod.workspace_key(workspace_id=target)
        return deploy_keys_mod.workspace_key(subject=subject)

    def _credential_note(subject: str, slug: Optional[str]) -> Optional[dict]:
        """THE STATE BEFORE A SYNC FAILS (founder 2026-10-15): a workspace whose GitHub login came from
        a workspace that has since been deleted says so, whether or not the key still works for this
        person. None for every other workspace."""
        target = (slug or "").strip()
        binding = attached_workspaces(wsr.root, subject).get("slots", {}).get(target, {}).get("credential_workspace")
        if not binding or (wsr.root / binding).is_dir():
            return None
        usable = deploy_keys_mod.stored_by(wsr.root, deploy_keys_mod.workspace_key(workspace_id=binding)) == str(subject)
        return {"state": "inherited_from_deleted", "usable": usable,
                "note": "GitHub login inherited from a deleted workspace — reconnect"}

    def _credential_refusal(detail: str, subject: str, slug: Optional[str], repo_url: str):
        """Turn git's "I do not know you" into the ONE action that fixes it. No box asking for a secret:
        the person adds OUR public key to THEIR repo, which is the whole point of the deploy-key model."""
        if not wcreds.is_auth_failure(detail):
            return HTTPException(status_code=502, detail=detail)
        try:
            prompt = wcreds.deploy_key_prompt(wsr.root, key=_workspace_key(subject, slug), repo_url=repo_url,
                                              subject=str(subject))
        except Exception:  # noqa: BLE001 — no ssh-keygen on this host; say the plain failure instead
            return HTTPException(status_code=502, detail=detail)
        return HTTPException(status_code=502, detail=f"{detail}\n\n{wcreds.prompt_sentence(prompt)}")

    # ── the COMPANY LAYER (optional; founder ruling 2026-10-08) ─────────────────────────────────
    # `_global` may stay empty. When an admin chooses to write the thin company layer, agent-api is
    # where its acceptance belongs, because agent-api is the only service that can SEE the store.

    def _global_store() -> Path:
        """The `_global` this host commits to — `system_mounts.global_root`, the directory the worker
        mount serves, so what is committed here is what every agent reads next turn."""
        target = system_mounts.global_root(settings, wsr.root)
        if not target.is_dir():
            raise HTTPException(status_code=404, detail="the organisation tier is not present here")
        return target

    # ── Settings → Models "Test" buttons (on-demand credential tests, fail-loud surface) ────────
    # Both test the caller's EFFECTIVE config — the same user > global > env resolution the
    # dispatch overlay / bot_spawn apply — so what's tested is what a turn/bot actually gets.

    # ── THE ROUTES, BY OWNER ─────────────────────────────────────────────────────────────────
    #
    # `create_app` was 2,868 lines and 78 routes, and every lane that touched agent-api touched
    # this one file — which is also where the identity hole lived (seam backlog B3). The routes
    # now live in `control_plane/routers/`, one module per owner, and this function is what it
    # says it is: build the app, build what the routes are built out of, include them.
    #
    # WHAT `build(**_deps)` IS FOR. Each handler closed over `create_app`'s locals — `wsr`,
    # `settings`, `subject_of`, `_read_target` and twenty more. Passing them in a bag and rebinding
    # each to THE NAME IT ALREADY HAD is what let every body move byte for byte: not one
    # identifier inside a handler changed, so `git diff -M` reads as a move and a reviewer is
    # reading the same code they reviewed before. Each router declares in its own `build()` which
    # of these it takes, so "what does this router depend on" is answerable by reading one line.
    #
    # ORDER IS NOT LOAD-BEARING HERE, and that is checked rather than assumed: no two of these
    # routes can match the same concrete URL under the same method (FastAPI resolves
    # first-match-wins, so a pair that could would make the include order a behaviour). The check
    # is `tests/test_route_table.py::test_no_two_routes_can_match_the_same_url`.
    _deps = dict(
        _clone_fn=_clone_fn, _compose_and_mint=_compose_and_mint,
        _credential_refusal=_credential_refusal, _email_subject_lookup=_email_subject_lookup,
        _entity_mounts=_entity_mounts, _friction_subject=_friction_subject,
        _global_root=_global_root, _global_store=_global_store,
        _internal_caller=_internal_caller, _manage_dir=_manage_dir,
        _meeting_note_recorder=_meeting_note_recorder, _meeting_annotator=_meeting_annotator,
        _meeting_titler=_meeting_titler, _meeting_owner_lookup=_meeting_owner_lookup,
        _meeting_transcript_lookup=_meeting_transcript_lookup, _member_error=_member_error, _pc=_pc,
        _read_target=_read_target, _repo=_repo, _require_shared_write=_require_shared_write,
        _resolve_room=_resolve_room, _scaffold_is_for=_scaffold_is_for,
        _scaffold_recipient_is=_scaffold_recipient_is, _scaffold_view=_scaffold_view,
        _schedule_source=_schedule_source, _signal_grants=_signal_grants,
        _workspace_key=_workspace_key, _credential_note=_credential_note, _ws_here=_ws_here,
        _ws_is_member=_ws_is_member, _ws_sync=_ws_sync, _ws_lookup=_ws_lookup, dispatcher=dispatcher,
        invocations_url=invocations_url, live=live, mindex=mindex,
        redis_url=redis_url, scaffolds=scaffolds, scheduler=scheduler, sess=sess,
        session_store=session_store, notifier=notifier, invite_doors={}, intent_actions={}, livekit=livekit, call_share_redeemer=call_share_redeemer,
        settings=settings, stream_reader=stream_reader,
        subject_of=subject_of,
        workspace_registry=workspace_registry, workspace_touches=workspace_touches, wsr=wsr)
    for _r in (routers_health, routers_ingress, routers_chats, routers_routines, routers_admin, routers_meetings, routers_scaffolds, routers_friction, routers_proposals, routers_workspaces, routers_sharing, routers_connections, routers_clock, routers_meeting_bundle, routers_pages, routers_sessions, routers_chat_read, routers_agent_messages, routers_calls, routers_notifications, routers_forget, routers_workspace_states, routers_workspace_templates, routers_refs, routers_pins, routers_home, routers_budgets, routers_usage, routers_levels, routers_people, routers_identity_media, routers_desktop, routers_rooms, routers_room_people, routers_held, routers_asks, routers_workspace_store):
        app.include_router(_r.build(**_deps))
    # WHAT A ROOM'S AGENT SAID, ONTO THE ROOM'S STREAM (rooms, `room_echo`): context for the room's
    # sensor. Only with a store and a redis, and idle while the `rooms` feature is off.
    if session_store is not None and redis_url:
        import redis as _redis_for_echo

        from control_plane import room_echo as _room_echo, rooms as _rooms_mod

        _echo_client = _redis_for_echo.from_url(redis_url, decode_responses=True)
        _room_echo.start(lambda: _echo_client, session_store,
                         enabled=lambda: _rooms_mod.enabled_for_anyone(_global_root))
    # "CALL <PERSON>" (call-person-1018): the agent's verb that starts a Vexa call with someone.
    app.include_router(routers_person_call.build(**_deps, call_starter=call_starter))
    # A `verbs` row naming a route this app does not serve protects nothing — refuse the boot.
    route_policy.assert_served(app.routes)
    # D3: every route under the forward declares whether a shared (room) token may reach it.
    route_policy.assert_shared_declared(app.routes)
    features_mod.assert_served(app.routes)
    admin_account_scope.assert_served(app.routes)

    return app


# ── ASGI entrypoint (PEP 562) — `uvicorn control_plane.api:app` resolves this lazily ──────────────────
def _build_production_app() -> FastAPI:
    from shared.adapters import AdminApiMembershipIndex, AdminApiModelConfig, LocalIdentityMinter, RedisStreamReader, RuntimeHttpClient, SchedulerHttpClient
    from shared.config import load_settings
    from control_plane.config_preflight import preflight
    from control_plane.routine_flows import start_migration as start_routine_migration

    # ONE NAME for the internal tier (F95). The canonical key is INTERNAL_API_SECRET — the same
    # name compose, helm, admin-api, gateway and meeting-api use. VEXA_INTERNAL_API_SECRET still
    # resolves through the settings alias so an operator mid-upgrade is WARNED rather than silently
    # dropped into an unauthenticated internal tier; it is removed next release.
    if not (os.environ.get("INTERNAL_API_SECRET") or "").strip() and \
            (os.environ.get("VEXA_INTERNAL_API_SECRET") or "").strip():
        logger.warning(
            "VEXA_INTERNAL_API_SECRET is DEPRECATED — rename it to INTERNAL_API_SECRET, the one "
            "name the whole internal tier uses (compose/helm secret key, admin-api, gateway, "
            "meeting-api). The prefixed spelling is honoured this release and removed in the next."
        )

    # RETIRED, AND SAID SO (founder ruling 2026-10-11). `_global` is written by the deployment's
    # admin account and nobody else, and identity decides who that is (admin-api
    # `VEXA_ADMIN_ACCOUNT`). A user-id list here used to grant the write too; it is ignored now, so a
    # deployment that still sets it is told where the door moved rather than finding `_global`
    # read-only for the people it named.
    if (os.environ.get("VEXA_GLOBAL_ADMIN_SUBJECTS") or "").strip():
        logger.warning(
            "VEXA_GLOBAL_ADMIN_SUBJECTS is RETIRED and ignored: nobody it names writes _global. The "
            "company layer is written only by the deployment's admin account — set VEXA_ADMIN_ACCOUNT "
            "on admin-api to a fresh address and sign in as it (docs: Workspaces → The admin account)."
        )

    # config.v1 boot preflight (ADR-0026): INTERNAL_API_SECRET is required-explicit and must not
    # hold a published placeholder, so an internal tier that was never configured refuses to boot
    # rather than believing a secret printed in this repository (F95). The run also logs the
    # capability tri-states (bot_gateway · model_inference) — a deploy that cannot add bots from URL
    # or whose workers will have NO model credentials says so in the boot log and on /health,
    # instead of failing at first chat with 'Model inference failed: Not logged in'.
    preflight()
    # The internal git allowance is parsed once here so a malformed value refuses the boot, naming
    # the entry, instead of refusing every internal mirror at the first clone (shared/git_egress.py).
    from shared import ssrf as _ssrf  # noqa: PLC0415
    from shared.git_egress import ALLOWED_INTERNAL_HOSTS_ENV as _git_allow_env  # noqa: PLC0415
    try:
        _ssrf.parse_allowance(os.environ.get(_git_allow_env, ""), what=_git_allow_env)
    except ValueError as e:
        from control_plane.config_preflight import ConfigError  # noqa: PLC0415
        raise ConfigError(f"agent-api refuses to boot: {e}") from None

    settings = load_settings()
    runtime_token = settings.runtime_api_token.get_secret_value()
    runtime = RuntimeHttpClient(settings.runtime_api_url, token=runtime_token)
    scheduler = SchedulerHttpClient(settings.runtime_api_url, token=runtime_token)
    identity = LocalIdentityMinter(settings.dispatch_signing_key.get_secret_value())
    invocations_url = settings.agent_api_self_url.rstrip("/") + "/invocations"
    # Lane M: the membership index mirror (users.data.memberships[]) over the admin-api internal edge.
    # Empty admin_api_url → the in-memory index (git files stay authoritative; only "shared with me"
    # listing is degraded, per Q6). create_app defaults to InMemoryMembershipIndex when None is passed.
    membership_index = None
    model_config = None
    if settings.admin_api_url:
        membership_index = AdminApiMembershipIndex(
            settings.admin_api_url, settings.internal_api_secret.get_secret_value(),
        )
        # THE WORKSPACE REGISTRY (PRD 0.13.4 D5): the roster, visibility, connections and invites
        # are rows in identity's database, admin-api their one writer. Without admin-api the file
        # backend outside every workspace mount answers (workspace_membership.FilePolicyStore).
        from control_plane import workspace_membership as _wm  # noqa: PLC0415
        from shared.adapters import AdminApiPolicyStore  # noqa: PLC0415
        _wm.set_policy_store(AdminApiPolicyStore(
            settings.admin_api_url, settings.internal_api_secret.get_secret_value()))
        # Settings → Models: per-subject effective model config (user pref > platform setting)
        # over the same internal edge; None (no admin-api) → deployment env defaults only.
        model_config = AdminApiModelConfig(
            settings.admin_api_url, settings.internal_api_secret.get_secret_value(),
        )
    # THE SHARED WORKSPACE LOCK (PRD 0.13.4 M6): an invite redeem, a sign-in claim and every roster
    # write serialise on a Redis key as well as the process-local lock, so a second replica cannot
    # spend a once-only link twice. No Redis → the process-local lock alone, as before.
    if settings.redis_url:
        try:
            import redis as _redis_lock_mod  # noqa: PLC0415
            from control_plane import workspace_membership as _wm_lock  # noqa: PLC0415
            _lock_client = _redis_lock_mod.from_url(
                settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5)
            _wm_lock.set_distributed_lock(lambda ws: _wm_lock.RedisWorkspaceLock(_lock_client, ws))
        except Exception as _exc:  # noqa: BLE001 — never block boot
            logging.getLogger(__name__).warning("shared workspace lock not installed: %s", _exc)
    # Each worker connects to Redis as its unit's own user (control_plane.workload_redis) unless
    # the deployment chose REDIS_WORKLOAD_ACL=shared. Stale users are swept against the runtime's
    # live workloads.
    workload_redis_client = None
    if settings.redis_workload_acl == "per-workload":
        import redis as _redis

        from control_plane import workload_redis

        workload_redis_client = _redis.from_url(
            settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5)
        workload_redis.start_sweeper(client_factory=lambda: workload_redis_client,
                                     live_units=runtime.live_workloads,
                                     secret=settings.internal_api_secret.get_secret_value())
    else:
        logger.warning("REDIS_WORKLOAD_ACL=shared — every agent worker connects to Redis with the "
                       "service credential and can read and write every unit's streams and every "
                       "service key, the delegation records and revocations among them; delegation "
                       "tokens are therefore never published to Redis, and a unit's token is not "
                       "refreshed (its tools end at the token's exp)")
    # A worker's delegation token is recorded against its unit and REVOKED when the unit ends, in the
    # store identity reads for every vxd_ bearer (control_plane.delegation_revocation). Wired only
    # when a toolbelt is configured: with no delegation key or no MCP endpoint nothing is minted.
    delegation_store = None
    if settings.mcp_url and settings.mcp_delegation_secret.get_secret_value():
        import redis as _redis

        from control_plane import delegation_revocation

        delegation_store = _redis.from_url(
            settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5)
        from control_plane import delegation_refresh

        # The same sweep replaces a live unit's token before it expires (delegation_refresh), so a
        # warm unit keeps its vexa MCP past one token's life; an ended unit is never refreshed.
        delegation_revocation.start_reaper(
            client_factory=lambda: delegation_store, live_units=runtime.live_workloads,
            refresher=delegation_refresh.Refresher(settings.mcp_delegation_secret.get_secret_value(),
                                                   settings.delegation_ttl_sec))
    # Lane A: the Dispatcher takes the SAME index so shared workspaces the subject is a member of enter
    # the dispatch mount set (read-only for Slice 1), not just the /active listing.
    # The operator's model catalog (VEXA_MODEL_CATALOG): parsed and refused WHOLE here, at boot,
    # naming every problem (P14) — a catalog that is half-right fails a person's turn an hour later.
    from control_plane import model_providers

    catalog = model_providers.parse(settings.model_catalog)
    # what is ALLOWED and the DEFAULTS come from the company's policy, read live (#1783, `budgets`)
    try:
        from control_plane import budgets as _budgets_mod  # noqa: PLC0415
        catalog.policy = lambda: _budgets_mod.read(system_mounts.global_root(settings))
    except Exception:  # noqa: BLE001
        pass
    if not catalog.empty:
        logger.info("model catalog: %d model(s) — %s", len(catalog.ids), ", ".join(catalog.ids))
    # THE WORKSPACE STORE (WS-S3): with VEXA_WORKSPACE_BACKEND=s3 the repositories live in a bucket
    # and VEXA_WORKSPACES_DIR is a cache. Self-tested and hydrated HERE, before anything reads the
    # tree; a bucket that cannot be written stops the boot with a sentence (P18).
    from control_plane import workspace_store_service

    workspace_store_service.start(settings.workspaces_dir, settings.redis_url)
    dispatcher = Dispatcher(settings, runtime, identity, membership_index=membership_index,
                            model_config=model_config, workload_redis=workload_redis_client,
                            delegation_store=delegation_store, catalog=catalog)
    app = create_app(
        dispatcher,
        stream_reader=RedisStreamReader(settings.redis_url),
        reader=WorkspaceReader(settings.workspaces_dir),
        scheduler=scheduler,
        invocations_url=invocations_url,
        redis_url=settings.redis_url,
        membership_index=membership_index,
    )
    # …and no response says a write happened before the bucket has it.
    workspace_store_service.install(app, redis_url=settings.redis_url,
                                    workspaces_dir=settings.workspaces_dir)
    # ROUTINES ARE FLOWS (ADR-0046): what the old mechanism left — routine files and scheduler
    # jobs — moves into the person's own flows ONCE; the pass retries until it completes, then stops.
    app.state.routine_migration = start_routine_migration(
        scheduler=scheduler,
        workspaces_dir=settings.workspaces_dir,
        interval_sec=settings.routine_reconcile_interval_sec,
        store=getattr(app.state, "session_store", None),
    )

    @app.on_event("shutdown")
    def _stop_routine_migration() -> None:
        handle = getattr(app.state, "routine_migration", None)
        if handle is not None:
            handle.stop()

    # The in-process meetings Integration (replaces the standalone bridge container): a daemon thread
    # tails transcription_segments → registers the live meeting on activity.
    # NOTE: no `subject=` → the watcher uses its PRE-M2 `u_live` placeholder; live-meeting dispatch (M2)
    # must pass the real meeting owner here (see transcription_watcher.start).
    from control_plane import transcription_watcher
    transcription_watcher.start(settings.redis_url, dispatcher, app.state.live_meetings)

    # `_global` EXISTS FROM THE FIRST BOOT, EMPTY IF NOTHING ELSE (founder ruling 2026-10-08: "let it
    # be empty with no data - it's fine"). With no out-of-store path configured, the organisation
    # tier lives in this service's own store and is created here, so a fresh stack dispatches chat
    # with no configuration at all. An operator's out-of-store path is theirs: it is never created,
    # and the boot writes below go to it rather than growing a second `_global` in the store.
    _gdir = system_mounts.global_root(settings)
    if _gdir == Path(settings.workspaces_dir) / system_mounts.GLOBAL_SLUG:
        try:
            system_mounts.ensure_global_dir(settings.workspaces_dir)
        except Exception as exc:  # noqa: BLE001
            print(f"organisation tier: could not create {_gdir}: {exc}", flush=True)

    # Git credentials agent-api kept itself before the broker held them: counted, never read out.
    # Each moves into the broker on its owner's next Git operation (git_secret_store).
    try:
        git_secret_store.report_legacy(settings.workspaces_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"git credentials: could not count the retired local store: {exc}", flush=True)

    # THE PRESET LIBRARY IS TOPPED UP BEFORE THE REPO IS INITIALISED, so a fresh instance's very
    # first commit carries the presets this build ships rather than acquiring them as an untracked
    # afterthought. Additive: a file already in `_global/asks/` is the admin's and is never touched.
    # Best-effort for the same reason `ensure_repo` below is — a read-only `_global` is a real
    # deployment shape, and `read_preset`'s fallback to the image is what holds when the write
    # cannot happen.
    from control_plane import global_seed, preset_library
    try:
        # PRINTED, not logged — see `preset_library.summary`: this service configures no root
        # logger, so every `agent_api.*` INFO record is dropped, and this one runs before uvicorn
        # configures logging at all. The top-up changed what every agent here reads; `docker logs`
        # has to show it.
        print(preset_library.summary(
            preset_library.top_up(_gdir)),
            flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"preset library: could not be topped up here: {exc}", flush=True)
    # THE REST OF THE ORGANISATION TIER, on the same terms and for the same reason: the layer files
    # with their unwritten regions, `POLICIES.md`, the generated flow pages, and the mail templates.
    # Additive — a file already on the store is the admin's and is never touched — and best-effort,
    # because a read-only `_global` is a legitimate deployment shape. It runs BEFORE `ensure_repo`
    # below so a fresh instance's very first commit carries the scaffold rather than acquiring it as
    # an untracked afterthought.
    try:
        print(global_seed.summary(
            global_seed.top_up(_gdir)),
            flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"organisation tier: could not be seeded here: {exc}", flush=True)

    # `_global` gets its history BEFORE its first writer, never after. It shipped as a bare
    # directory that was mounted into every worker and read on every turn, with nothing recording
    # who changed it or what it said yesterday — and one admin edit changes how every agent in the
    # deployment behaves. Best-effort: a store that is read-only here (the host-path mirror) is a
    # legitimate deployment shape, and it must not stop the service from booting.
    try:
        global_layer.ensure_repo(_gdir)
    except Exception as exc:  # noqa: BLE001
        logger.info("the organisation tier is not a git repo here and could not be made one: %s", exc)

    # A FLOW THE ADMIN WROTE FROM THE CHAT GETS ITS PAGE (Vexa-ai/vexa#1639). flows-api renders one
    # per runtime-authored version and has no `_global` to put it in; this service has the writable
    # organisation tier and is already its writer, three lines up. AFTER `ensure_repo` so the first
    # page lands in a repository rather than beside one, and best-effort like everything else that
    # touches `_global` here.
    from control_plane import flow_pages_watch
    try:
        app.state.flow_pages_watch = flow_pages_watch.start(
            _gdir, workspaces_dir=settings.workspaces_dir)
    except Exception as exc:  # noqa: BLE001
        app.state.flow_pages_watch = None
        logger.info("flow pages are not being watched here: %s", exc)

    # ADR-0047 d5: each workspace's links to CRM records, one fact per commit. Off unless the
    # deployment runs the CRM (VEXA_CRM_REFERENCES_POLL_S); best-effort like the watcher above.
    from control_plane import crm_references
    try:
        app.state.crm_references = crm_references.start(settings.workspaces_dir)
    except Exception as exc:  # noqa: BLE001
        app.state.crm_references = None
        logger.info("crm references are not being published here: %s", exc)

    @app.on_event("shutdown")
    def _stop_flow_pages_watch() -> None:
        handle = getattr(app.state, "flow_pages_watch", None)
        if handle is not None:
            handle.stop()

    return app


def __getattr__(name: str):
    if name == "app":
        return _build_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
