"""The lifecycle HTTP mount on the unified meeting-api app.

Owns the two callback routes a meeting's lifecycle arrives on, and the one in-process entry both of
them drive:

  * ``POST /bots/internal/callback/lifecycle`` — the bot's own ``lifecycle.v1`` events;
  * ``POST /runtime/callback`` — the runtime kernel's workload events, whose confirmed terminal
    states drive a synthetic terminal through the same entry;
  * ``app.state.apply_lifecycle_event`` — advance the FSM for one event and run every side effect
    (persist, finalize, webhooks, flows publish, ws publish, copilot reap).

``app.create_app`` calls :func:`mount_lifecycle`; nothing else mounts these routes.
"""
from __future__ import annotations

from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

import asyncio
from collections import deque
from typing import TYPE_CHECKING, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.events import bus as _flows_events
from vexa_meeting_api.doors.inbound import meeting_token
from vexa_meeting_api.bots.spawn.ports import START_FAILED, START_HEARD, WORKLOAD_LEFT
from vexa_meeting_api.bots.lifecycle.machine import LifecycleSink
from vexa_meeting_api.meeting.record.retained_context import with_sanitized_context

if TYPE_CHECKING:
    from vexa_meeting_api.bots.spawn import MeetingRepo

#: In-process capture of the last N emitted webhook envelopes — an eval/introspection seam, never a
#: durable store (the DB meeting row is the durable record; the WebhookSink is the delivery path).
#: BOUNDED because it lives on the production app and every bot lifecycle callback appends one
#: envelope that embeds the meeting's ``data`` projection; an unbounded list grew RSS monotonically
#: under production callback traffic while idle staging (no callbacks) stayed flat (#803). A ring
#: buffer keeps the recent-envelope semantics every reader relies on (``[-1]``, ``len``, iteration)
#: while capping retention.
_ENVELOPE_LOG_CAP = 256


def _webhook_target_host(url: str) -> str:
    """Host of a webhook URL, for the delivery log. Never the full URL: a subscriber's endpoint can
    carry a token in its path or query, and an operator reading delivery outcomes does not need it."""
    from urllib.parse import urlsplit

    try:
        return urlsplit(url).hostname or "?"
    except Exception:  # noqa: BLE001 — a log field must never break delivery
        return "?"


def mount_lifecycle(
    app: FastAPI,
    sink: LifecycleSink,
    meeting_repo: "MeetingRepo",
    webhook_sink: "object" = None,
    system_webhook_sink: "object" = None,
    redis: "object" = None,
    transcript_finalizer: "object" = None,
    delivery_ledger: "object" = None,
    *,
    callback_secret: Optional[str] = None,
    internal_secret: Optional[str] = None,
    bot_redis: Optional["object"] = None,
    runtime_callback_token: Optional[str] = None,
    open_callbacks: bool = False,
    voice_note_drop: Optional["object"] = None,
    bot_account_terminal: "object" = None,
    meeting_ended: "object" = None,
    call_ended: "object" = None,
    runtime: "object" = None,
) -> None:
    """Register the lifecycle.v1 callback route on the unified app (the lifecycle receiver's
    ``/bots/internal/callback/lifecycle`` handler, sharing the app's TraceMiddleware).

    A bot's callback is authenticated by the MeetingToken minted for ITS session: the token must be
    signed with the MeetingToken key derived from ``callback_secret`` (``MEETING_TOKEN_SECRET``) and bound to the
    event's ``connection_id`` (``meeting_token.admit_session``). The internal tier
    (``x-internal-secret``) is also accepted. A runtime callback must carry the runtime's signature,
    keyed from ``runtime_callback_token``. A door whose key is not wired refuses every callback (401,
    logged) unless ``open_callbacks`` is set — the in-process harness's explicit opt-in to drive the
    routes without credentials. The production entrypoint wires both keys and never sets it.

    P3a — each FSM advance emits the sealed ``meeting.status_change`` webhook.v1 envelope and
    records the full diagnostics (``status_transition[]`` + forensics in ``rec.data``). The
    receiver is a bot callback → ``transition_source=bot_callback``. Each advance is ALSO persisted
    to the DB meeting row via ``meeting_repo`` (durable + queryable status, not only the in-process
    store). Also mounts ``POST /runtime/callback`` so the runtime kernel's workload callbacks ACK
    (no 404-retry).

    Before applying an event the callback REHYDRATES the in-memory FSM record from the DB meeting
    status, so the FSM survives a process restart (the in-process store starts empty) and a terminal
    callback reconciles against the durable status. After a persisted advance it PUBLISHES a ws.v1
    ``BotStatus`` frame to ``bm:meeting:{id}:status`` for the gateway ``/ws`` to forward to clients.
    """
    import jsonschema

    from vexa_meeting_api.bots.lifecycle.machine import IllegalTransition, TransitionSource
    from vexa_meeting_api.bots.lifecycle.provenance import build_service_provenance, partial_outcome_enabled
    from vexa_meeting_api.bots.lifecycle.receiver import conforms
    from vexa_meeting_api.bots.lifecycle.status_webhook import build_status_change_envelope, build_typed_envelope
    from vexa_meeting_api.machinery.infra.logs import log_event
    from vexa_meeting_api.events.webhooks import clean_meeting_data

    def _iso(v):
        return v.isoformat() if hasattr(v, "isoformat") else v

    def _meeting_projection_from_row(row: dict) -> dict:
        """The parent's `_build_meeting_event_data` shape (webhooks.py) from a meeting row dict —
        the meeting block the typed webhooks carry (golden Envelope.meeting-completed.json).
        completion_reason/failure_stage are hoisted to top level; internal data keys stripped."""
        data = row.get("data") if isinstance(row.get("data"), dict) else {}
        return {
            "id": row.get("id"),
            "user_id": row.get("user_id"),
            "platform": row.get("platform"),
            "native_meeting_id": row.get("native_meeting_id"),
            "constructed_meeting_url": row.get("constructed_meeting_url"),
            "status": row.get("status"),
            "completion_reason": data.get("completion_reason"),
            "failure_stage": data.get("failure_stage"),
            "service_provenance": data.get("service_provenance"),
            "start_time": _iso(row.get("start_time")),
            "end_time": _iso(row.get("end_time")),
            "data": clean_meeting_data(data),
            "created_at": _iso(row.get("created_at")),
            "updated_at": _iso(row.get("updated_at")),
        }

    app.state.status_change_webhooks = deque(maxlen=_ENVELOPE_LOG_CAP)
    app.state.typed_webhooks = deque(maxlen=_ENVELOPE_LOG_CAP)
    # meeting.started sends to named system targets that are still in flight. Held here only so
    # the tasks are not collected before they finish; nothing waits on them.
    app.state.system_started_sends = set()

    async def _apply_lifecycle_event(
        body: dict,
        *,
        transition_source: "TransitionSource" = TransitionSource.BOT_CALLBACK,
        force_terminal_on_destroy: bool = False,
    ) -> tuple[int, dict]:
        """Apply ONE lifecycle.v1 event to the FSM + run every side effect (persist, finalize,
        webhook deliver, ws publish, copilot reap), returning ``(status_code, content)``.

        This is the SINGLE in-process entry the FSM advance flows through — the HTTP endpoint
        ``POST /bots/internal/callback/lifecycle`` (the bot's own callback) is a thin wrapper around
        it, and the runtime-callback synthetic-terminal path calls it DIRECTLY (no HTTP self-POST).
        The prior implementation POSTed to ``http://127.0.0.1:PORT/…`` to re-enter this logic; that
        loopback round-trip was fragile (a rehydration race made the synthetic terminal 409, and
        under any harness that cannot reach the loopback it silently dropped) — the direct in-process
        call removes the network hop entirely, so the synthetic terminal advances the SAME FSM
        instance deterministically. ``force_terminal_on_destroy`` rides through to the sink so a
        runtime-confirmed destroy can force the terminal edge from a stale non-terminal state."""
        body = with_sanitized_context(body)
        try:
            conforms(body, "LifecycleEvent")
        except jsonschema.ValidationError as e:
            log_event(
                "lifecycle_event_rejected", audience="system", level="warning",
                span="lifecycle.callback",
                fields={"reason": "schema_violation", "detail": e.message},
            )
            return (
                422,
                {"status": "error", "detail": f"lifecycle.v1 schema violation: {e.message}"},
            )
        # LIFECYCLE-409 fix: rehydrate the in-memory FSM record from the DB's CURRENT status before
        # applying the event. The in-memory MeetingStore is non-durable — after a meeting-api restart
        # it is empty, so a bot's terminal `completed` event would land on a fresh status=None record
        # → can_transition(None, COMPLETED) is False → IllegalTransition → 409, the bot retries 3x,
        # all 409, and the meeting stays stuck `active`. Seeding the record from the persisted status
        # first makes active/stopping → completed a legal transition again. Best-effort: a DB hiccup
        # must never fail the callback (we fall back to the in-process record as-is).
        connection_id = body.get("connection_id")
        # A meeting follows its newest bot only. The run before a continued, claimed or respawned one can still report
        # late; applied, its `active` would be the new launch's (bot_hot_ran.joined) and its terminal would end the
        # new run. Acknowledged, so the bot stops retrying, and not applied. A failed read applies as before.
        newest = getattr(meeting_repo, "is_newest_session", None)
        if connection_id and newest is not None:
            try:
                is_newest = await newest(session_uid=connection_id)
            except Exception as e:  # noqa: BLE001 — the check is best-effort, like the rehydration below
                is_newest = None
                log_event("lifecycle_newest_check_failed", audience="system", level="warning",
                          span="lifecycle.callback", fields={"error": str(e)})
            if is_newest is False:
                log_event("lifecycle_event_superseded", audience="system", span="lifecycle.callback",
                          fields={"status": body.get("status")})
                return (200, {"status": "ignored", "detail": "a newer bot runs this meeting"})
        if connection_id:
            existing = sink.store.get(connection_id)
            # A TERMINAL event also re-reads the row, even for a record this process already
            # advanced. The user-stop flag is written to the DB by the stop path and NEVER through
            # this FSM, so an in-process record that has seen `joining` has no way to know a DELETE
            # landed — and it is exactly at the terminal edge that the difference is written down
            # (F3, row 90008: terminal recorded `join_failure` with
            # `stop_requested=true` on the row). One extra read per meeting, at its last event.
            terminal_event = body.get("status") in ("completed", "failed")
            if (
                existing is None
                or existing.status is None
                or (terminal_event and not existing.stop_requested)
            ):
                try:
                    persisted = await meeting_repo.get_lifecycle_state_by_session(
                        session_uid=connection_id
                    )
                except Exception as e:  # noqa: BLE001 — rehydration is best-effort
                    persisted = None
                    log_event("lifecycle_rehydrate_failed", audience="system", level="warning",
                              span="lifecycle.callback", fields={"error": str(e)})
                if persisted:
                    sink.store.rehydrate(
                        connection_id,
                        persisted.get("status"),
                        persisted.get("data"),
                    )
        change = None
        try:
            change = sink.apply_change(
                body,
                transition_source=transition_source,
                force_terminal_on_destroy=force_terminal_on_destroy,
            )
        except IllegalTransition as first_error:
            # Multiple API replicas each hold an independent, non-durable FSM. A replica that saw
            # `joining` can receive `completed` after another replica persisted `active`/`stopping`.
            # Refresh only after the local edge is illegal: this lets durable state repair a stale
            # replica without letting a lagging DB read regress a live in-process record.
            persisted = None
            if connection_id:
                try:
                    persisted = await meeting_repo.get_lifecycle_state_by_session(
                        session_uid=connection_id
                    )
                except Exception as refresh_error:  # noqa: BLE001 — preserve truthful 409 below
                    log_event("lifecycle_refresh_failed", audience="system", level="warning",
                              span="lifecycle.callback", fields={"error": str(refresh_error)})
            if persisted:
                sink.store.rehydrate(
                    connection_id,
                    persisted.get("status"),
                    persisted.get("data"),
                    replace_stale=True,
                )
                try:
                    change = sink.apply_change(
                        body,
                        transition_source=transition_source,
                        force_terminal_on_destroy=force_terminal_on_destroy,
                    )
                except IllegalTransition as refreshed_error:
                    first_error = refreshed_error
            if change is None:
                e = first_error
                return (
                    409,
                    {
                        "status": "error", "detail": str(e),
                        "connection_id": e.connection_id,
                        "from": e.frm.value if e.frm is not None else None,
                        "to": e.to.value,
                    },
                )
        rec = change.record
        # Build + record the status_change envelope only on a REAL advance — an idempotent replay
        # (change.no_op, e.g. the bot's 3x terminal retry) must NOT double-count it. The persist, the
        # webhook deliver, and the ws publish below are already no_op-gated (they hang off meeting_row,
        # set only on a real persist), so end-user delivery is exactly-once; this keeps the in-process
        # envelope log honest too.
        envelope = None
        if not change.no_op:
            envelope = build_status_change_envelope(change)
            app.state.status_change_webhooks.append(envelope)
        # Persist the FSM advance to the DB meeting row → durable + queryable (GET /meetings reflects
        # it, survives a restart), not only the in-process MeetingStore. Best-effort: a DB hiccup must
        # never fail the bot's lifecycle callback (the in-process FSM + webhook already advanced).
        # On an idempotent replay (change.no_op) the FSM did not actually advance — skip the
        # re-persist + re-deliver so a redelivered terminal does not fire a duplicate webhook /
        # publish. We still return 200 (handled below) — the redelivery is acknowledged as a no-op.
        meeting_row = None
        if rec.status is not None and not change.no_op:
            try:
                meeting_row = await meeting_repo.update_meeting_status(
                    session_uid=rec.connection_id,
                    status=rec.status.value,
                    completion_reason=rec.completion_reason.value if rec.completion_reason else None,
                    failure_stage=rec.failure_stage.value if rec.failure_stage else None,
                    data=rec.data if isinstance(rec.data, dict) else None,
                )
            except Exception as e:  # noqa: BLE001 — persistence is best-effort
                log_event("lifecycle_persist_failed", audience="system", level="warning",
                          span="lifecycle.callback", fields={"error": str(e)})
        if isinstance(meeting_row, dict):
            from vexa_meeting_api.machinery.infra import metrics as _metrics
            _metrics.bot_status_changed(meeting_row.get("platform"), change.old_status, rec.status,
                                        meeting_row.get("created_at"), rec.failure_stage)
        # The first audio of a hot launch (bot_hot/autostop.py), on a repeated `active`: only its report is written, and
        # only while the row is still `active`. Off unless VEXA_BOT_HOT_AUDIO_WITHIN_S is set: then the redelivery
        # stays the no-op it always was.
        if change.no_op and change.hot_report and rec.bot_hot_ran is not None:
            from vexa_meeting_api.bots.hot import autostop as _autostop

            if _autostop.AUDIO_LIVE_MS is not None:
                try:
                    await meeting_repo.update_meeting_status(
                        session_uid=rec.connection_id,
                        status="active",
                        data={"bot_hot_ran": {**rec.bot_hot_ran, "joined": True}},
                        only_from="active",
                    )
                except Exception as e:  # noqa: BLE001 — a report, best-effort like the persist above
                    log_event("bot_hot_audio_persist_failed", audience="system", level="warning",
                              span="lifecycle.callback", fields={"error": str(e)})
        # COMPLETION FINALIZATION — the moment the FSM lands on a terminal status, flush the
        # meeting's remaining live redis segments to the durable store (threshold 0: the mutable
        # tail included, no more updates are coming) and persist the processed doc into
        # meeting.data, via the injected finalizer (prod: collector/db_writer.finalize_meeting).
        # This guarantees a completed meeting's transcript is durable even if the periodic
        # db-writer never gets another tick (crash/restart right after completion). Best-effort:
        # the periodic loop retries anything this misses; never fail the bot's callback.
        terminal_advanced = (
            not change.no_op
            and rec.status is not None
            and rec.status.value in ("completed", "failed")
            and isinstance(meeting_row, dict)
            and meeting_row.get("id") is not None
        )
        if (
            transcript_finalizer is not None
            and terminal_advanced
        ):
            terminal_meeting_id = meeting_row["id"]
            try:
                finalized_segments = await transcript_finalizer(terminal_meeting_id)
                if isinstance(finalized_segments, int) and finalized_segments >= 0:
                    rec_data = rec.data
                    rec_data["segments_captured"] = finalized_segments
                    # A finalize that succeeds settles an earlier failure on this row (a continued
                    # meeting's previous run): the repo MERGES data keys, so the stale flag is
                    # written false rather than dropped — a true one would make a delivered
                    # transcript read "partial".
                    prior_data = meeting_row.get("data") if isinstance(meeting_row.get("data"), dict) else {}
                    if prior_data.get("transcript_finalize_failed") and partial_outcome_enabled():
                        rec_data["transcript_finalize_failed"] = False
                    updated_row = await meeting_repo.update_meeting_status(
                        session_uid=rec.connection_id,
                        status=rec.status.value,
                        completion_reason=(
                            rec.completion_reason.value if rec.completion_reason else None
                        ),
                        failure_stage=rec.failure_stage.value if rec.failure_stage else None,
                        data=rec_data,
                    )
                    if isinstance(updated_row, dict):
                        meeting_row = updated_row
            except Exception as e:  # noqa: BLE001 — the db-writer loop is the retry path
                rec_data = rec.data
                rec_data["transcript_finalize_failed"] = True
                try:
                    updated_row = await meeting_repo.update_meeting_status(
                        session_uid=rec.connection_id,
                        status=rec.status.value,
                        completion_reason=(
                            rec.completion_reason.value if rec.completion_reason else None
                        ),
                        failure_stage=rec.failure_stage.value if rec.failure_stage else None,
                        data=rec_data,
                    )
                    if isinstance(updated_row, dict):
                        meeting_row = updated_row
                except Exception:  # noqa: BLE001 — original finalization failure is the signal
                    pass
                log_event("transcript_finalize_failed", audience="system", level="warning",
                          span="lifecycle.callback",
                          fields={"meeting_id": terminal_meeting_id, "error": str(e)})
        if (terminal_advanced and voice_note_drop is not None
                and meeting_row.get("platform") == "voice_note"):
            # A voice note's audio stream has been read by now: it goes with the note (best-effort —
            # the stream also expires on its own minutes after its last write).
            try:
                await voice_note_drop(meeting_row["id"])
            except Exception as e:  # noqa: BLE001
                log_event("voice_note_stream_drop_failed", audience="system", level="warning",
                          span="lifecycle.callback", fields={"error": type(e).__name__})
        if (terminal_advanced and call_ended is not None
                and meeting_row.get("platform") == "vexa_call"):
            # A CALL'S MEETING ENDED: its room is marked ended (and removed if empty), so the next
            # start in the same chat makes a fresh meeting instead of rejoining a room with no
            # listener (calls/spawn.py end_call_room). Best-effort.
            try:
                await call_ended(meeting_row)
            except Exception as e:  # noqa: BLE001
                log_event("call_room_end_failed", audience="system", level="warning",
                          span="lifecycle.callback", fields={"error": type(e).__name__})
        if terminal_advanced and bot_redis is not None and not (meeting_row.get("data") or {}).get(WORKLOAD_LEFT):
            # The session is over: its bot's Redis user goes with it (best-effort — the grant path
            # also removes any user older than its MeetingToken). Where a workload may still run, its
            # user goes when that is destroyed: a running bot does not leave because its user is gone.
            try:
                await bot_redis.revoke(rec.connection_id)
            except Exception as e:  # noqa: BLE001
                log_event("bot_redis_revoke_failed", audience="system", level="warning",
                          span="lifecycle.callback", fields={"error": type(e).__name__})
        if terminal_advanced and isinstance(meeting_row, dict):
            data = dict(meeting_row.get("data") or {})
            provenance = build_service_provenance({**meeting_row, "data": data})
            if provenance is not None:
                data["service_provenance"] = provenance
                # The event projection can truthfully carry the producer facts even if this
                # best-effort persistence attempt fails, matching the callback's established
                # availability contract. The next reconciliation pass owns that exception.
                projection_row = {**meeting_row, "data": data}
                try:
                    updated_row = await meeting_repo.update_meeting_status(
                        session_uid=rec.connection_id,
                        status=rec.status.value,
                        completion_reason=(
                            rec.completion_reason.value if rec.completion_reason else None
                        ),
                        failure_stage=rec.failure_stage.value if rec.failure_stage else None,
                        data=data,
                    )
                    meeting_row = (
                        updated_row if isinstance(updated_row, dict) else projection_row
                    )
                except Exception as e:  # noqa: BLE001 — callback availability is pre-existing
                    meeting_row = projection_row
                    log_event(
                        "service_provenance_persist_failed",
                        audience="system",
                        level="warning",
                        span="lifecycle.callback",
                        fields={"meeting_id": meeting_row.get("id"), "error": str(e)},
                    )
        # A BOT ACCOUNT THAT SIGNED OUT (ADR-0049). A bot that joined as a saved bot account and
        # ended `auth_session_missing` found that account signed out: the hook marks it so in the
        # store and answers the `bot_account` block the meeting then shows (get-status,
        # list_meetings), which names the remedy. Best-effort, like every write on this path.
        if terminal_advanced and isinstance(meeting_row, dict) and bot_account_terminal is not None:
            try:
                patch = await bot_account_terminal(
                    meeting_row, rec.completion_reason.value if rec.completion_reason else None)
                if patch:
                    data = {**(meeting_row.get("data") or {}), **patch}
                    updated_row = await meeting_repo.update_meeting_status(
                        session_uid=rec.connection_id,
                        status=rec.status.value,
                        completion_reason=(
                            rec.completion_reason.value if rec.completion_reason else None
                        ),
                        failure_stage=rec.failure_stage.value if rec.failure_stage else None,
                        data=data,
                    )
                    meeting_row = updated_row if isinstance(updated_row, dict) else {**meeting_row, "data": data}
            except Exception as e:  # noqa: BLE001 — callback availability is pre-existing
                log_event("bot_account_terminal_failed", audience="system", level="warning",
                          span="lifecycle.callback",
                          fields={"meeting_id": meeting_row.get("id"), "error": type(e).__name__})
        # A DELETE THAT WAITED FOR THE END. The person deleted this meeting while its bot was still
        # running; the hook finishes that deletion now (and does nothing for any other meeting).
        # LAST of the writes above: each of them merges the row it read, and running after them
        # keeps a stale copy of the transcript or recordings from being written back. Best-effort:
        # a failure is logged, and deleting again from the client completes it.
        if terminal_advanced and isinstance(meeting_row, dict) and meeting_ended is not None:
            try:
                await meeting_ended(meeting_row.get("user_id"), meeting_row["id"])
            except Exception as e:  # noqa: BLE001 — callback availability is pre-existing
                log_event("meeting_delete_on_end_failed", audience="system", level="warning",
                          span="lifecycle.callback",
                          fields={"meeting_id": meeting_row.get("id"), "error": type(e).__name__})
        # Build the TYPED event the transition maps to (meeting.started on active,
        # meeting.completed with the post-meeting envelope on completion, bot.failed on terminal
        # failure) — additive alongside meeting.status_change, never instead of it. Built AFTER the
        # persist so the meeting block is the durable row projection (the parent's
        # _build_meeting_event_data shape) when the row is known; the FSM-record fallback otherwise.
        typed_envelope = None
        if not change.no_op:
            typed_envelope = build_typed_envelope(
                change,
                meeting=_meeting_projection_from_row(meeting_row)
                if isinstance(meeting_row, dict) else None,
            )
            if typed_envelope is not None:
                app.state.typed_webhooks.append(typed_envelope)
        # THE MEETINGS→FLOWS PUBLISH EDGE (ADR-0037). An ad hoc
        # bot — started via the MCP `request_meeting_bot`, never through a calendar invite — has no
        # `invite_intake` reaction running for it, and that flow is the only thing that has ever
        # told flows a meeting started or finished (`emit_started` / `emit_completed`).
        # meeting-api's only outbound door used to be the operator webhook just above, which
        # flows does not read. So this fires on exactly the two typed transitions that door already
        # watches — one new domain telling flows a fact only meeting-api can know, alongside (never
        # instead of) the webhook.
        #
        # THE SOURCE_EVENT_ID DELIBERATELY MATCHES flows' OWN SCHEME (`live-<id>` / `done-<id>`,
        # `lifecycle/webhook.py` / `flows_defs/production.py`), not a meeting-api-flavoured one.
        # Admission dedups on `(source_event_id, flow)` (flows/admission.py), so for a
        # calendar-intake meeting — where `invite_intake` ALSO emits the same two facts from
        # inside itself — whichever producer's HTTP call lands first admits and the other is a
        # free no-op, rather than a second reaction (a second `post_meeting` run is a duplicate
        # email, not a no-op). A different id here would double-fire every calendar meeting.
        # See `events.py` for the ref-richness trade this same choice carries: meeting-api holds
        # no invite (no `participants`/`group`), so on `meeting.completed` for a calendar meeting
        # meeting-api's own publish typically WINS the race (it fires the instant the DB row goes
        # `completed`; flows' own `emit_completed` only fires after its next poll tick), and
        # `process_meeting`'s room-read degrades to empty rather than to invite order — see the
        # filed issue for this deployment's disposition of that trade-off.
        if typed_envelope is not None and isinstance(meeting_row, dict):
            _meeting_block = (typed_envelope.get("data") or {}).get("meeting")
            if isinstance(_meeting_block, dict):
                _et = typed_envelope.get("event_type")
                _uid = _meeting_block.get("user_id")
                if _uid is not None and _et == "meeting.started":
                    try:
                        await _flows_events.publish_meeting_started(
                            _meeting_block.get("id"),
                            _meeting_block.get("native_meeting_id"),
                            _meeting_block.get("platform"),
                            _uid,
                        )
                    except Exception:  # noqa: BLE001 — a publish edge is not a dependency
                        pass
                elif _uid is not None and _et == "meeting.completed":
                    try:
                        await _flows_events.publish_meeting_completed(
                            _meeting_block.get("id"),
                            _meeting_block.get("native_meeting_id"),
                            _meeting_block.get("platform"),
                            _uid,
                            _meeting_block.get("completion_reason"),
                        )
                    except Exception:  # noqa: BLE001 — a publish edge is not a dependency
                        pass
        # The operator callback is a separate trust boundary from a customer's
        # webhook. It receives terminal service facts (and, for a named target, the start),
        # through a destination frozen by deployment config. A transient failure is retained by the
        # sink's dedicated retry queue; it never falls back to a user URL.
        # Sent CONCURRENTLY with the customer webhook below and awaited after it: a slow or dead
        # operator target never delays the customer's delivery, and the callback still answers
        # only once every system target has delivered or queued the event (no fire-and-forget,
        # so a crash cannot lose a terminal fact the bot will not resend).
        async def _deliver_system() -> None:
            if (
                system_webhook_sink is not None
                and typed_envelope is not None
                # Each target names the events it takes: terminal facts for every target, plus
                # meeting.started for a named target (which only ever gets the allow-listed body).
                and typed_envelope.get("event_type") in getattr(
                    system_webhook_sink,
                    "event_types",
                    ("meeting.completed", "bot.failed"),
                )
            ):
                try:
                    outcome = await system_webhook_sink.deliver(
                        typed_envelope,
                        label=f"meeting:{meeting_row.get('id')}"
                        if isinstance(meeting_row, dict)
                        else f"session:{rec.connection_id}",
                    )
                    # A fanout answers one (target, result) pair per target; a
                    # single sink answers its one result.
                    target_results = (
                        outcome
                        if isinstance(outcome, list)
                        else [(getattr(system_webhook_sink, "name", "default"), outcome)]
                    )
                    for target_name, result in target_results:
                        if result is None or result.status == "suppressed":
                            # A target that does not take this event (the legacy target on
                            # meeting.started) was sent nothing; there is no delivery to log.
                            continue
                        log_event(
                            "system_webhook_delivery",
                            audience="system",
                            level=(
                                "info"
                                if result.status == "delivered"
                                else "warning"
                            ),
                            span="lifecycle.callback",
                            meeting_id=(
                                meeting_row.get("id")
                                if isinstance(meeting_row, dict)
                                else None
                            ),
                            fields={
                                "outcome": result.status,
                                "event_type": typed_envelope.get("event_type"),
                                "status_code": result.status_code,
                                "target": target_name,
                            },
                        )
                except Exception as e:  # noqa: BLE001 — terminal fact stays in meeting storage
                    log_event(
                        "system_webhook_delivery_failed",
                        audience="system",
                        level="warning",
                        span="lifecycle.callback",
                        meeting_id=(
                            meeting_row.get("id")
                            if isinstance(meeting_row, dict)
                            else None
                        ),
                        fields={"error_type": type(e).__name__},
                    )
            return None

        system_task = asyncio.ensure_future(_deliver_system())
        # EVERY STATUS FOR THE OPERATOR'S NAMED TARGETS. Each real
        # advance (joining, awaiting_admission, active, needs_help, completed, failed) goes to a named
        # system target as meeting.status_change, alongside the typed event where there is one, carrying the persisted row's
        # meeting block (id, user_id, platform, native id, status, created_at), so a ledger knows
        # the meeting before it starts. A SEPARATE envelope from the customer's status_change
        # (which keeps the FSM-record block it always had, byte for byte), with the same event_id.
        # Like meeting.started it runs on its own: neither the bot's answer nor the live status
        # below waits on it, and a fault stays inside deliver_pre_active.
        if (
            system_webhook_sink is not None
            and not change.no_op
            and isinstance(meeting_row, dict)
            and rec.status is not None
            and hasattr(system_webhook_sink, "takes")
        ):
            try:
                pre_active = build_status_change_envelope(
                    change, meeting=_meeting_projection_from_row(meeting_row),
                )
                if system_webhook_sink.takes(pre_active):
                    from vexa_meeting_api.events.webhooks import deliver_pre_active

                    pre_task = asyncio.ensure_future(deliver_pre_active(
                        system_webhook_sink, pre_active,
                        label=f"meeting:{meeting_row.get('id')}",
                        meeting_id=meeting_row.get("id"),
                        span="lifecycle.callback",
                    ))
                    app.state.system_started_sends.add(pre_task)
                    pre_task.add_done_callback(app.state.system_started_sends.discard)
                    from vexa_meeting_api.events.webhooks import track_send as _track_send
                    _track_send(pre_task)
            except Exception as e:  # noqa: BLE001 — never fail the bot's lifecycle callback
                log_event("system_webhook_delivery_failed", audience="system", level="warning",
                          span="lifecycle.callback", meeting_id=meeting_row.get("id"),
                          fields={"error_type": type(e).__name__})
        # Deliver the sealed webhook.v1 envelopes (meeting.status_change + the typed event, if any)
        # to the user's configured endpoint (per-user config rides on meeting.data — set at spawn
        # from identity via the gateway; NO users-table read). The sink's per-user event filter
        # (webhooks/delivery.py) suppresses unsubscribed event types before any HTTP.
        # Best-effort: a delivery hiccup must never fail the bot's lifecycle callback (P3a).
        if webhook_sink is not None and isinstance(meeting_row, dict):
            data = meeting_row.get("data") if isinstance(meeting_row.get("data"), dict) else {}
            url = data.get("webhook_url")
            if url:
                for env in (envelope, typed_envelope):
                    if env is None:
                        continue
                    try:
                        result = await webhook_sink.deliver(
                            url, env, data.get("webhook_secret"),
                            events_config=data.get("webhook_events"),
                            label=f"meeting:{meeting_row.get('id')}",
                        )
                        # EVERY outcome is reported (#815). `deliver` never raises — it returns
                        # delivered | suppressed | blocked | failed | queued — and the outcome used
                        # to be discarded, so a webhook the subscriber never received (unsubscribed
                        # event type, SSRF-blocked target, 4xx endpoint) was indistinguishable from
                        # one that arrived: "my webhooks stopped" was undiagnosable in production.
                        # The target is reported as host only — a webhook URL can carry a secret in
                        # its path or query, and logs are not a place to put one.
                        log_event(
                            "webhook_delivery",
                            audience="system",
                            level="info" if result.status == "delivered" else "warning",
                            span="lifecycle.callback",
                            meeting_id=meeting_row.get("id"),
                            fields={
                                "outcome": result.status,
                                "event_type": env.get("event_type"),
                                "target_host": _webhook_target_host(url),
                                "status_code": result.status_code,
                                "error": result.error,
                            },
                        )
                        # #841: ALSO record the outcome in the per-user delivery ledger — the
                        # queryable surface GET /webhooks/deliveries serves. Logs (above) rotate and
                        # are operator-facing; the ledger is the user's Delivery History. Host only,
                        # never the URL/secret (P14). Best-effort — a ledger hiccup never fails the
                        # callback, and a suppressed event is still worth recording (the user asked
                        # "why didn't my webhook fire?" — "suppressed: unsubscribed" is the answer).
                        if delivery_ledger is not None:
                            from vexa_meeting_api.events.webhooks import build_delivery_record

                            try:
                                await delivery_ledger.record(
                                    meeting_row.get("user_id"),
                                    build_delivery_record(
                                        event_type=env.get("event_type"),
                                        event_id=env.get("event_id"),
                                        target_host=_webhook_target_host(url),
                                        outcome=result.status,
                                        status_code=result.status_code,
                                        meeting_id=meeting_row.get("id"),
                                    ),
                                )
                            except Exception as le:  # noqa: BLE001 — ledger is best-effort
                                log_event("webhook_ledger_failed", audience="system",
                                          level="warning", span="lifecycle.callback",
                                          fields={"error": str(le)})
                    except Exception as e:  # noqa: BLE001 — delivery is best-effort
                        log_event("webhook_deliver_failed", audience="system", level="warning",
                                  span="lifecycle.callback", fields={"error": str(e)})
        if typed_envelope is not None and typed_envelope.get("event_type") == "meeting.started":
            # The start is not a terminal fact: the live status below and the bot's answer never
            # wait on an operator target. The send runs on its own; its outcome is logged and its
            # failure contained inside _deliver_system, and a send the target refuses is retried
            # from that target's own queue. Terminal events keep waiting, as before.
            app.state.system_started_sends.add(system_task)
            system_task.add_done_callback(app.state.system_started_sends.discard)
            from vexa_meeting_api.events.webhooks import track_send as _track_send
            _track_send(system_task)
        else:
            await system_task
        # Publish each persisted FSM advance to bm:meeting:{id}:status in the canonical 0.10.6 WS
        # contract shape (the source of truth; api-gateway forwards the redis payload verbatim):
        #   {type:"meeting.status", meeting:{id,platform,native_id}, payload:{status}, user_id, ts}
        # `status` is the raw BotStatus value (e.g. 'needs_help'); clients translate to their own
        # vocabulary on THEIR side (the core emits the contract, never a client's naming). Skipped on
        # a no-op advance (idempotent replay) / unknown session. Best-effort: never fail the callback.
        if redis is not None and not change.no_op and isinstance(meeting_row, dict) and rec.status is not None:
            meeting_id = meeting_row.get("id")
            if meeting_id is not None:
                import json as _json
                from datetime import datetime, timezone

                frame = {
                    "type": "meeting.status",
                    "meeting": {
                        "id": meeting_id,
                        "platform": meeting_row.get("platform"),
                        "native_id": meeting_row.get("native_meeting_id"),
                    },
                    "payload": {"status": rec.status.value},
                    "user_id": meeting_row.get("user_id"),
                    "ts": datetime.now(timezone.utc).isoformat(),
                }
                try:
                    await redis.publish(f"bm:meeting:{meeting_id}:status", _json.dumps(frame))
                except Exception as e:  # noqa: BLE001 — publish is best-effort
                    log_event("ws_status_publish_failed", audience="system", level="warning",
                              span="lifecycle.callback", fields={"error": str(e)})
                # ALSO publish the FLAT frame to the USER-scoped channel u:{user_id}:meetings so the
                # terminal's list surface gets every bot-FSM transition over WS (superset of bm:; it
                # also carries the pre-FSM idle/scheduled states). KEEP bm: above for the open-meeting
                # tab. Best-effort: never fail the lifecycle callback.
                #
                # A meeting BOUND TO A WORKSPACE also goes to `w:{workspace_id}:meetings`, the channel
                # every member's socket joins at connect. This is the transition members actually need
                # — requested → joining → active is the bot arriving in THEIR call — and publishing it
                # only to the owner is why a member's terminal showed nothing happening while the
                # meeting ran.
                user_id = meeting_row.get("user_id")
                if user_id is not None:
                    user_frame = {
                        "type": "meeting.status",
                        "meeting_id": meeting_id,
                        "native": meeting_row.get("native_meeting_id"),
                        "status": rec.status.value,
                        "when": frame["ts"],
                    }
                    workspace_id = (meeting_row.get("data") or {}).get("workspace_id")
                    channels = [f"u:{user_id}:meetings"]
                    if workspace_id:
                        channels.append(f"w:{workspace_id}:meetings")
                    for channel in channels:
                        try:
                            await redis.publish(channel, _json.dumps(user_frame))
                        except Exception as e:  # noqa: BLE001 — publish is best-effort
                            log_event("user_meeting_status_publish_failed", audience="system",
                                      level="warning", span="lifecycle.callback",
                                      fields={"error": str(e), "channel": channel})
        # COPILOT REAP (Bug 3): the moment a meeting lands TERMINAL, emit the `session_end` marker onto
        # the meeting copilot transcript feed — the EXACT stream the meeting copilot worker
        # (agent worker/meeting.py, via VEXA_TRANSCRIPT_STREAM) blocks on. The worker reaps immediately
        # on that marker (exit 0 → container reaped), instead of sitting idle for its
        # VEXA_IDLE_TIMEOUT_SEC (default 4h) when the bot never emitted its own `session_end` — e.g. it
        # was SIGKILLed, or stopped in the waiting room (Bug 2) before it could. Idempotent: a redundant
        # session_end (the bot already sent one via the collector) just reasserts the reap. Best-effort;
        # never fails the lifecycle callback.
        #
        # KEYING (P0 fix/transcript-cross-tenant-leak, now merged): the carrier is ROW-scoped
        # `tc:meeting:{meeting_row_id}` — the numeric meetings-domain ROW id, NOT the native id (which
        # collides across tenants/rows and is never a data key post-P0). The collector
        # (collector/ingest.py `_transcript_stream`) writes its session_end on the same row key and the
        # worker tails the row key (agent dispatch.py sets VEXA_TRANSCRIPT_STREAM=tc:meeting:{row_id}),
        # so this lifecycle reap must key by the row id to land on the live stream the worker blocks on.
        if (
            redis is not None
            and not change.no_op
            and rec.status is not None
            and rec.status.value in ("completed", "failed")
            and isinstance(meeting_row, dict)
            and hasattr(redis, "xadd")
        ):
            meeting_row_id = meeting_row.get("id")
            native = meeting_row.get("native_meeting_id") or rec.connection_id
            if meeting_row_id is not None:
                try:
                    await redis.xadd(
                        f"tc:meeting:{meeting_row_id}",
                        {"type": "session_end", "session_uid": str(native or meeting_row_id)},
                    )
                    log_event(
                        "meeting_copilot_reap_signalled", audience="system", span="lifecycle.callback",
                        meeting_id=rec.connection_id,
                        fields={"meeting_row_id": meeting_row_id, "native": native,
                                "meeting_status": rec.status.value},
                    )
                except Exception as e:  # noqa: BLE001 — the worker's idle timeout is the backstop
                    log_event("meeting_copilot_reap_failed", audience="system", level="warning",
                              span="lifecycle.callback",
                              fields={"meeting_row_id": meeting_row_id, "error": str(e)})
        # NEW-SESSION MARKER (mirror of the reap above): when a meeting goes ACTIVE, write a
        # `session_start` marker onto the same ROW-scoped stream. tc:meeting:{row_id} is SHARED across a
        # meeting's sessions — a re-sent bot REUSES a terminal row — so a prior session's `session_end`
        # lingers in the terminal SSE's replay tail and shows "Meeting ended" over the new live meeting.
        # This marker lets the SSE reset that stale end (agent api.py's seed treats any non-session_end
        # entry as "still live"), so even a SILENT new session clears the banner. Best-effort.
        if (
            redis is not None
            and not change.no_op
            and rec.status is not None
            and rec.status.value == "active"
            and isinstance(meeting_row, dict)
            and hasattr(redis, "xadd")
        ):
            meeting_row_id = meeting_row.get("id")
            native = meeting_row.get("native_meeting_id") or rec.connection_id
            if meeting_row_id is not None:
                try:
                    await redis.xadd(
                        f"tc:meeting:{meeting_row_id}",
                        {"type": "session_start", "session_uid": str(native or meeting_row_id)},
                    )
                except Exception as e:  # noqa: BLE001 — best-effort; the seed also resets on new segments
                    log_event("meeting_session_start_marker_failed", audience="system", level="warning",
                              span="lifecycle.callback",
                              fields={"meeting_row_id": meeting_row_id, "error": str(e)})
        log_event(
            "meeting_lifecycle_advanced", audience="user", span="lifecycle.callback",
            meeting_id=rec.connection_id,
            fields={"meeting_status": rec.status.value if rec.status else None},
        )
        return (
            200,
            {
                "status": "accepted",
                "connection_id": rec.connection_id,
                "meeting_status": rec.status.value if rec.status else None,
                "completion_reason": rec.completion_reason.value if rec.completion_reason else None,
                "failure_stage": rec.failure_stage.value if rec.failure_stage else None,
                "transition_source": change.transition_source.value,
                "status_transition": rec.status_transition,
                "data": rec.data,
            },
        )

    # Expose the in-process entry so the runtime-callback synthetic-terminal path can advance the FSM
    # DIRECTLY (no HTTP self-POST to 127.0.0.1:PORT). Same instance, same store, same side effects.
    app.state.apply_lifecycle_event = _apply_lifecycle_event

    def _bot_callback_refusal(request: Request, body: object) -> Optional[str]:
        """None when the event's own session's MeetingToken or the internal tier is presented;
        otherwise the reason it is refused."""
        import hmac

        presented = request.headers.get("x-internal-secret") or ""
        if internal_secret and presented and hmac.compare_digest(presented.encode(), internal_secret.encode()):
            return None
        if not callback_secret:
            return None if open_callbacks else "no_credential_configured"
        scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
        connection_id = body.get("connection_id") if isinstance(body, dict) else None
        if scheme.lower() != "bearer" or not token.strip():
            return "unauthenticated"
        try:
            meeting_token.admit_session(token.strip(), session_uid=connection_id, secret=callback_secret)
        except meeting_token.InvalidMeetingToken:
            return "unauthenticated"
        return None

    @app.post("/bots/internal/callback/lifecycle")
    async def lifecycle_callback(request: Request) -> JSONResponse:
        body = await request.json()
        refusal = _bot_callback_refusal(request, body)
        if refusal is not None:
            log_event("lifecycle_event_rejected", audience="system", level="warning",
                      span="lifecycle.callback", fields={"reason": refusal})
            return JSONResponse(status_code=401,
                                content={"status": "error", "detail": "bot session credential required"})
        # A GOOGLE MEET BOT THAT FAILED BEFORE THE LOBBY (refused, or any other dead end) and the meeting
        # has a next pod (lifecycle/meet_respawn.py): the meeting stays `joining` and the next bot is due.
        # The terminal is acknowledged, not applied. Every other terminal closes the meeting's block.
        if isinstance(body, dict) and body.get("status") in ("failed", "completed"):
            scheduled = None
            if meeting_repo is not None:
                try:
                    conforms(body, "LifecycleEvent")
                    scheduled = await meet_respawn.on_bot_terminal(meeting_repo, body)
                except jsonschema.ValidationError:
                    scheduled = None   # the normal path answers the schema violation
            if scheduled is not None:
                return JSONResponse(status_code=200, content={
                    "status": "accepted", "respawn": "scheduled",
                    "next_at": scheduled.get("next_at"),
                })
            # The last pod, or a meeting with none left: a refusal is the meeting's terminal, typed.
            if meet_respawn.is_meet_refusal(body):
                body = meet_respawn.as_final_refusal(body)
        status_code, content = await _apply_lifecycle_event(
            body, transition_source=TransitionSource.BOT_CALLBACK
        )
        if status_code == 409 and body.get("status") not in ("failed", "completed"):
            await _stop_a_bot_that_came_after_its_end(body)
        return JSONResponse(status_code=status_code, content=content)

    @app.post("/bots/internal/hot/launch")
    async def hot_launch(request: Request) -> JSONResponse:
        """What a starting bot runs now (bot_hot): the run recorded at its spawn, as the rollout in force resolves it,
        with fresh bundle links. Asked with the same credential as the bot's lifecycle events, for its own session.
        Answers ``{"launch": <bot-hot.v1 Launch>, "same": <it is the run recorded>}``; a session that is not its
        meeting's newest, or hot bots that are off, answer the image."""
        from vexa_meeting_api.bots.hot import default_hot_bots

        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 — not JSON
            body = None
        refusal = _bot_callback_refusal(request, body)
        if refusal is not None:
            log_event("bot_hot_confirm_rejected", audience="system", level="warning",
                      span="bots.hot", fields={"reason": refusal})
            return JSONResponse(status_code=401,
                                content={"status": "error", "detail": "bot session credential required"})
        connection_id = body.get("connection_id") if isinstance(body, dict) else None
        image = {"launch": {"schema": "bot-hot.v1"}, "same": False}
        hot_bots = default_hot_bots()
        if not connection_id or meeting_repo is None or hot_bots is None:
            return JSONResponse(status_code=200, content=image)
        try:
            if await meeting_repo.is_newest_session(session_uid=connection_id) is False:
                return JSONResponse(status_code=200, content=image)
            state = await meeting_repo.get_lifecycle_state_by_session(session_uid=connection_id)
        except Exception as e:  # noqa: BLE001 — the bot runs its image
            log_event("bot_hot_confirm_failed", audience="ops", level="error", span="bots.hot",
                      fields={"error": f"{type(e).__name__}: {e}"[:300]})
            return JSONResponse(status_code=200, content=image)
        if not state:
            return JSONResponse(status_code=200, content=image)
        launch, same = await hot_bots.confirm(
            meeting_repo, (state.get("data") or {}).get("bot_hot"), user_id=state.get("user_id"))
        return JSONResponse(status_code=200, content={"launch": launch, "same": same})

    async def _stop_a_bot_that_came_after_its_end(body: dict) -> None:
        """The runtime said that this bot's workload did not start, its row ended, and the bot reports all
        the same: its workload is deleted. The row stays ended. Never raises."""
        from vexa_meeting_api.bots.lifecycle.stop.router import spawn_delete_left

        try:
            row = await meeting_repo.get_meeting_by_session(session_uid=body["connection_id"])
            data, workload = (row or {}).get("data") or {}, (row or {}).get("bot_container_id")
            heard = data.get(START_HEARD) or {}
            if (runtime is None or not workload or row["status"] != "failed" or data.get(WORKLOAD_LEFT)
                    or heard.get("workload") != workload or START_FAILED not in heard.get("heard", ())
                    or row.get("latest_session_uid") != body["connection_id"]):
                return
            await meeting_repo.merge_meeting_data(row["id"], {WORKLOAD_LEFT: workload}, quiet=True)
            spawn_delete_left(meeting_repo, runtime, {row["id"]: workload})
            log_event("bot_after_its_end_deleted", audience="system", level="warning", span="lifecycle.callback",
                      meeting_id=str(row["id"]), fields={"workload_id": workload, "reported": body.get("status")})
        except Exception as e:  # noqa: BLE001 — the bot reports again
            log_event("bot_after_its_end_not_deleted", audience="system", level="error",
                      span="lifecycle.callback", fields={"error": type(e).__name__})

    @app.post("/runtime/callback")
    async def runtime_callback(request: Request) -> JSONResponse:
        """ACK the runtime kernel's workload-level callback (state/terminal events). The bot's own
        ``lifecycle.v1`` callback is the meeting-status source of truth for a STARTED bot; this route
        ALSO consumes a runtime-confirmed TERMINAL workload state as evidence the run is over, driving a
        synthetic terminal through the SAME in-process lifecycle logic (no HTTP self-POST):

          * PRE-ACTIVE meeting → ``failed`` (CC5): the bot never started/reported and never will, so the
            meeting would otherwise hang ``requested``/``joining`` forever.
          * WAS-ACTIVE meeting (``stopping``/``active``) → ``completed``: the bot reached
            the meeting but its workload is now runtime-confirmed gone WITHOUT its own terminal callback
            (e.g. SIGKILLed at teardown before it could POST ``completed``, or killed in the waiting room
            on a stop). Without this the meeting stays ``stopping`` and the stop-reconcile sweep re-DELETEs
            (now 404) every 15s FOREVER — the reaper loop. The confirmed destroy IS the terminal evidence
            (#50's principle: real evidence, not a bare 404) → complete it and stop the loop.

        THE FIX (live 409): the synthetic terminal is applied by calling the in-process lifecycle entry
        (``app.state.apply_lifecycle_event``) DIRECTLY with ``transition_source=RUNTIME_DESTROY`` and
        ``force_terminal_on_destroy=True`` — NOT an httpx POST to ``127.0.0.1:PORT``. The old self-POST
        409'd whenever the in-process FSM record was a stale non-terminal state the DB had already moved
        past (e.g. store still ``joining`` while the DB user-stop set ``stopping`` — ``joining →
        completed`` is illegal for a bot-driven edge). The direct in-process call advances the SAME FSM
        instance, and the runtime-destroy source forces the terminal edge on real teardown evidence, so
        the meeting reaches terminal, the reaper stops, and the copilot ``session_end`` reap fires."""
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        refusal = None
        if runtime_callback_token:
            from vexa_meeting_api.doors.inbound import replay_guard as runtime_signature

            # Valid for the URL this door was reached on, signed within the skew window, and not
            # accepted before (one guard per app; Redis-backed when the app has its client).
            signature = request.headers.get(runtime_signature.HEADER) or ""
            refusal = runtime_signature.check(runtime_callback_token, body, signature, str(request.url))
            if refusal is None:
                guard = getattr(request.app.state, "runtime_replay_guard", None)
                if guard is None:
                    guard = runtime_signature.ReplayGuard(getattr(request.app.state, "pipeline_redis", None))
                    request.app.state.runtime_replay_guard = guard
                if not await guard.first(signature.strip()):
                    refusal = "replayed"
        elif not open_callbacks:
            refusal = "no_credential_configured"
        if refusal is not None:
            log_event("runtime_callback_rejected", audience="system", level="warning",
                      span="runtime.callback", fields={"reason": refusal})
            return JSONResponse(status_code=401, content={"status": "error",
                                                          "detail": "runtime signature required"})
        workload_id = body.get("workloadId") or body.get("workload_id")
        state = body.get("state")
        log_event(
            "runtime_callback", audience="system", span="runtime.callback",
            fields={"workload_id": workload_id, "state": state},
        )
        # Consume a runtime-confirmed TERMINAL workload as evidence (pre-active → failed / was-active →
        # completed). Drive it through the SAME in-process lifecycle logic (FSM/persist/webhook/ws/reap
        # all fire identically) — best-effort; a non-terminal state or an already-terminal meeting is a
        # no-op. Imported lazily to keep the prod import path lean.
        try:
            import logging as _logging

            from vexa_meeting_api.bots.lifecycle.machine import TransitionSource as _TS
            from vexa_meeting_api.bots.lifecycle.reconcile import synthesize_terminal_for_dead_workload
            from vexa_meeting_api.bots.lifecycle.stop.router import spawn_delete_left

            async def _drive_terminal(event: dict):
                # A Meet bot whose pod died before the lobby without its own report (a crash, an OOM)
                # is a pre-lobby failure like any other: the next pod may follow (meet_respawn.py).
                try:
                    if await meet_respawn.on_bot_terminal(meeting_repo, event) is not None:
                        return 200
                except Exception:  # noqa: BLE001 — the terminal applies as before
                    pass
                # In-process — no network hop. The runtime-destroy source forces the terminal edge past
                # a stale non-terminal FSM record; returns the HTTP-equivalent status code for the log.
                status_code, _content = await _apply_lifecycle_event(
                    event,
                    transition_source=_TS.RUNTIME_DESTROY,
                    force_terminal_on_destroy=True,
                )
                return status_code

            # `start_failed` is also the answer to the create call, which may still be open: the start that
            # made it ends its own row, with the runtime's reason, unless that call got no answer.
            heard = None
            if body.get("stopReason") == START_FAILED:
                heard = await meeting_repo.note_start(bot_container_id=workload_id, heard=START_FAILED)
            if body.get("stopReason") != START_FAILED or (heard and heard["both"]):
                await synthesize_terminal_for_dead_workload(
                    meeting_repo, workload_id, state, _drive_terminal,
                    event_at=body.get("at"),
                    log=_logging.getLogger("meeting_api.runtime.callback"),
                )
                if heard:
                    spawn_delete_left(meeting_repo, runtime, {heard["meeting_id"]: workload_id})
            if state == "destroyed" and bot_redis is not None:
                # Its bot is gone, and so is the bot's Redis user, where the row ended without it.
                info = await meeting_repo.find_by_container(bot_container_id=workload_id)
                session_uid = (info or {}).get("session_uid")
                if session_uid and info["status"] in ("failed", "completed") and workload_id.endswith(session_uid[:8]):
                    await bot_redis.revoke(session_uid)
        except Exception as e:  # noqa: BLE001 — the runtime ACK must never fail on the terminal backstop
            log_event("runtime_callback_terminal_error", audience="system", level="warning",
                      span="runtime.callback", fields={"error": str(e)})
        return JSONResponse(status_code=200, content={"status": "accepted"})
