"""The user-stop HTTP route — ``DELETE /bots/{platform}/{native_meeting_id}`` (api.v1).

The stop *logic* lives in ``stop.py`` (``request_stop`` → publish a ``leave`` command + mark
``stop_requested``); this is its HTTP wrapper, a mountable ``APIRouter`` (the modular-monolith
composition, P2), behaviour-matched to the parent ``meetings.stop_bot``:

  1. Resolve the caller (``x-user-id`` the gateway injects after it validates ``x-api-key``).
  2. ``find_active_rows`` — EVERY non-terminal meeting the user has for ``(platform, native_id)``,
     none → the latest row answers `already_stopped`/`already_stopping` (idempotent), and only a
     room the user never had is a 404. Not one row: *"explicit stop must be stop, evict"* (2026-08-17).
     The user pressed stop once and means the MEETING, so a sibling row still waiting in the lobby
     is taken down with it. Stopping only the newest let that sibling walk in after the user said no.
  2b. Split the rows by whether a bot EXISTS for them. A PLANNED row (``scheduled``/``idle``) has no
     bot, no workload and no session — a stop on it is a CANCELLATION, and it is terminalized right
     here (``failed``/``stopped``) rather than flagged and left ``scheduled``. Leaving it flagged was
     F1: the auto-join sweep's due-filter is a RATE rule and ``lifecycle.occurrence``'s eligibility
     rule only classifies TERMINAL rows, so a flagged-but-scheduled row fell between the two and was
     dispatched anyway (row 90006 — stop accepted, pod spawned 02:52:16, bot joined).
  3. For the rows that DO have a bot: mark them ``stopping`` + ``stop_requested`` (so each exit is
     later attributed to a user stop, never a silent failure — and so ``lifecycle.occurrence`` never
     lets the calendar re-dispatch the occurrence), then PUBLISH ``bot_commands:meeting:{id}``
     ``{"action":"leave"}`` per row.
  4. The bot honours the command, leaves, and emits its terminal ``lifecycle.v1`` event — which the
     existing ``/bots/internal/callback/lifecycle`` handler classifies (→ ``completed``/``failed``,
     ``meeting.status_change`` webhook fires). This route TRIGGERS the stop; it never jumps the FSM itself.

The redis side is a port (``CommandPublisher``) so tests drive it with an in-memory capture and prod
injects the real ``redis_client.publish``.
"""
from __future__ import annotations

from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Optional, Protocol, runtime_checkable

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException

from vexa_meeting_api.bots.spawn.ports import STOP_REQUESTED_AT, WORKLOAD_LEFT, MeetingRepo, WorkloadUnknown, quiet_since
from vexa_meeting_api.doors.inbound.regime import live_bot_guard
from vexa_meeting_api.doors.outbound.runtime_fault import for_log
from vexa_meeting_api.meeting.tables import REQUESTED_STALE_S
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES
from vexa_meeting_api.bots.lifecycle.stop.user_stop import leave_command_channel, leave_command_payload


@runtime_checkable
class CommandPublisher(Protocol):
    """The redis pub/sub side of the stop path — ``redis_client.publish(channel, message)``.

    ``redis.asyncio``'s client satisfies this directly; an in-memory capture satisfies it in tests."""

    async def publish(self, channel: str, message: str) -> Any:
        ...


class InMemoryCommandPublisher:
    """Default capture publisher (the app-factory fake / tests)."""

    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel: str, message: str) -> Any:
        self.published.append((channel, message))
        return 0


def _resolve_user_id(x_user_id: Optional[str]) -> int:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


# PRE_ACTIVE_STATUSES: the bot has NOT reached the meeting. A stop keeps these as they are instead of writing `stopping` (see `_mark_stop_requested`), and
# it ALSO tears the workload down directly: a booting bot may not have subscribed to its command channel
# yet, so the fire-and-forget leave below can be LOST (the POST→immediate-DELETE orphan), and a bot that
# never got in has no recording to finish. An `active` bot IS listening → trust the graceful leave (so it
# finalizes its recording cleanly); the reconcile loop is the backstop if it never completes.
#
# PLANNED statuses: a row that has a TIME but no bot — no workload, no session, nothing listening on
# a command channel. A stop here is a CANCELLATION, and it must land the row on a terminal state
# immediately rather than leaving a `scheduled` row wearing a `stop_requested` flag: the auto-join
# sweep's due-filter is a rate rule, `lifecycle.occurrence`'s eligibility rule only classifies
# TERMINAL rows, and between the two a flagged-but-scheduled row was due exactly as before. That
# zombie is F1 (row 90006: stop accepted 200, pod spawned 02:52:16, bot joined).
_PLANNED_STATUSES = {"scheduled", "idle", "queued"}

# Where a stopped meeting ends (``machine._TERMINAL``): a stop that finds the room here has nothing
# left to do and answers ``already_stopped``.
_TERMINAL_STATUSES = frozenset({"completed", "failed"})

# The terminal a cancelled plan lands on. `failed`, never `completed`: the FSM admits COMPLETED only
# from ACTIVE (``machine.LEGAL_TRANSITIONS``), and every reader treats a `completed` row as positive
# evidence the bot reached the room (``occurrence`` rule 2) — writing it for a bot that never existed
# is the #807 laundering, one stage earlier. `failed`/`stopped` is what a pre-active user stop
# already resolves to (``stop.classify_user_stop``), so this introduces no new vocabulary: no
# "cancelled" status, which would need an api.v1 bump plus every reader that switches on status.
# ``occurrence.disposition`` rule 1 catches it as USER_STOPPED before any failure classification
# runs, so the calendar never re-arms the occurrence.
_CANCELLED_REASON = "stopped"

# The sealed api.v1 `Platform` enum — the DELETE path param is typed as this enum in the contract, so an
# unsupported platform is a VALIDATION error (422), not a missing-resource (404). Mirrors the POST /bots
# platform guard (A1/A3): reject a non-enum platform up front, BEFORE the find_active lookup (which would
# otherwise miss and 404 — drifting from the contract a client must code against).
_SUPPORTED_PLATFORMS = frozenset(
    {"google_meet", "zoom", "teams", "jitsi", "browser_session", "voice_note", "vexa_call", "discord",
     "nextcloud_talk", "telemost"}
)


#: Teardowns started outside a request's BackgroundTasks, held until done (a bare task can be collected).
_spawned: set = set()


def build_stop_router(repo: MeetingRepo, publisher: CommandPublisher, runtime=None,
                      system_webhook_sink=None) -> APIRouter:
    """The user-stop route over the injected ``MeetingRepo`` + ``CommandPublisher`` (+ optional runtime
    ``RuntimeClient`` for the direct-teardown guarantee) ports."""
    router = APIRouter()

    @router.delete("/bots/{platform}/{native_meeting_id}",
                   dependencies=[Depends(live_bot_guard("DELETE", "/bots/{platform}/{native_meeting_id}"))])
    async def stop_bot(
        platform: str,
        native_meeting_id: str,
        background: BackgroundTasks,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            return await stop_meeting(user_id, platform, native_meeting_id, background)
        except HTTPException as e:
            if e.status_code != 404:
                raise
            # IDEMPOTENT. "No active meeting" used to be the whole answer, so
            # an agent stopping a bot that had already left — the meeting ended, the person pressed
            # Stop first, a retry after a timeout — read a 404 as "this meeting does not exist".
            # A meeting this caller HAS is answered as a success with the state it is in; only a
            # room they never had stays a 404. Nothing is published or written on this path.
            done = await _already_stopped(repo, user_id, platform, native_meeting_id)
            if done is None:
                raise
            return done

    async def stop_meeting(user_id: int, platform: str, native_meeting_id: str,
                           background: Optional[BackgroundTasks] = None) -> dict:
        """The stop itself, for the route above and for a meeting delete that must end the bot first."""
        # A3: the sealed path param is the `Platform` enum → an unsupported platform is a 422
        # (validation error), not a 404. Reject it BEFORE find_active (which would miss → 404),
        # mirroring the POST /bots platform guard. Valid platforms keep idempotent-delete
        # semantics (a nonexistent meeting on a valid platform still → 404 below).
        if platform not in _SUPPORTED_PLATFORMS:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"unsupported platform '{platform}' — "
                    f"must be one of: {', '.join(sorted(_SUPPORTED_PLATFORMS))}"
                ),
            )
        # EVERY non-terminal row for this room, not just the newest. The user pressed stop once
        # and means the meeting, not one container. `find_active`
        # returns one row — enough for the POST dedup, wrong here: a sibling row still waiting in
        # the lobby survived the stop and walked in afterwards. The shapes that produce a sibling
        # are known and live (a manual "Send bot now" plus a calendar import that failed to adopt
        # it — rows 90001 + 90002 on one native id, 2026-08-17).
        rows = await _active_rows(repo, user_id, platform, native_meeting_id)
        if not rows:
            raise HTTPException(status_code=404, detail="No active meeting for this bot")
        # The stop trigger is ONE-SHOT. Redelivering DELETE must not re-publish a leave command or
        # re-tear-down a workload, so the guard is the user-intent flag itself rather than a status
        # side-effect: `stop_requested` is set by the first stop and is true regardless of which
        # status the meeting was stopped at. (Reading it off the status cannot work — the SQL
        # adapter's active set contains `stopping`, so a second DELETE still FINDS the row.)
        #
        # Applied PER ROW, not to the response as a whole: a second DELETE that finds every row
        # already stop-requested is the redelivery this guards (404), but one that finds a NEW
        # sibling — spawned after the first stop — must still take it down.
        pending = [row for row in rows if not (row.get("data") or {}).get("stop_requested")]
        if not pending:
            # A row an earlier stop only flagged, and that has no session, is ended by this one.
            for row in rows:
                if row.get("status") == "requested":
                    await _end_unstarted(repo, row)
            _spawn_teardown(repo, runtime, [], _named_by_stale(rows))
            raise HTTPException(status_code=404, detail="No active meeting for this bot")
        meeting = pending[0]
        meeting_id = meeting["id"]

        # A PLANNED row has no bot to ask, so it is CANCELLED here and now — terminal, attributed,
        # done — instead of being flagged and left `scheduled` for a sweep that reads a different
        # rule (F1). Split out first so the live path below never has to special-case it.
        planned = [row for row in pending if row.get("status") in _PLANNED_STATUSES]
        live = [row for row in pending if row.get("status") not in _PLANNED_STATUSES]
        # Reported separately from `cancelled`: `also_stopped` means "another RUNNING bot was taken
        # down too", which is the operational surprise worth surfacing. A cancelled plan is not one.
        taken = []
        for row in planned:
            if not await _cancel_planned(repo, row):
                # A start took the plan between our read and the write: there is a bot to stop.
                taken.append(row)
                fresh = await _reread(repo, row)
                if fresh.get("status") not in _PLANNED_STATUSES | _TERMINAL_STATUSES:
                    live.append(fresh)
        planned = [row for row in planned if row not in taken]
        live_ids = {row["id"] for row in live}
        siblings = [row for row in pending[1:] if row["id"] in live_ids]

        # Mark EVERY pending LIVE row stop-requested BEFORE publishing anything, and before reading
        # anything back. The flag is the durable record of user intent: the exit classifier reads it
        # to attribute the terminal to a user stop, and `lifecycle.occurrence` reads it to keep the
        # calendar from ever re-dispatching this occurrence. Persisting all of them first means a
        # Redis outage below (503) still leaves every row correctly attributed for the reconcile
        # sweep to converge — AND it is the write half of the spawn interlock (see the re-read below
        # and ``bot_spawn.service``'s post-spawn check).
        live = [row for row in [await _mark_stop_requested(repo, r, system_webhook_sink) for r in live]
                if row.get("status") not in _TERMINAL_STATUSES]
        # A `requested` row with neither session nor workload has no bot to ask: it ends here. One that
        # names a workload ends in the teardown below, once that workload is known to be gone.
        for row in live:
            if row.get("status") == "requested":
                await _end_unstarted(repo, row)
        stale = _named_by_stale(row for row in rows if row["id"] in {r["id"] for r in live})

        # Publish the leave command — an ACTIVE (listening) bot honours it, leaves, emits its terminal
        # event. One command per row: each bot listens on its OWN meeting-scoped channel, so evicting a
        # sibling means addressing it by its own id, never the primary's.
        # #809: this is a GENUINELY Redis-dependent path (pub/sub is the only delivery). During a Redis
        # outage it must fail NARROWLY per-request (503, retryable) — not as an opaque 500 stack trace,
        # and never process-wide. The `stopping` marks above are already persisted to Postgres, so the
        # stop-reconcile sweep still converges the meetings when Redis returns; a 503 tells the caller to
        # retry the leave once the cache is back.
        try:
            for row in live:
                await publisher.publish(
                    leave_command_channel(row["id"]),
                    json.dumps(leave_command_payload(row["id"])),
                )
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001 — Redis unreachable → narrow, retryable failure
            # An error answer runs no BackgroundTasks.
            _spawn_teardown(repo, runtime, live, stale)
            raise HTTPException(
                status_code=503,
                detail="stop command bus (redis) unavailable; the stop is recorded and will "
                       "reconcile when redis returns — retry to re-issue the leave",
            ) from e

        # GUARANTEE no orphan: a stop must not rely solely on a fire-and-forget command the bot may never
        # receive. A bot that has not reached the meeting (PRE_ACTIVE_STATUSES) may not have subscribed
        # yet → directly tear its workload down (it has nothing to finalize). Best-effort: logged, never fails the stop.
        # A waiting SIBLING is almost always in exactly that state, which is why it outlived the stop.
        #
        # RE-READ the row before deciding. `rows` above is a snapshot taken BEFORE this request
        # wrote anything, and a spawn racing this stop writes `bot_container_id` after it — so the
        # snapshot's `bot_container_id=None` is exactly what let rev 193's pod survive (F2). Reading
        # it fresh, AFTER the `stop_requested` write is committed, is the read half of the interlock:
        #
        #     stop:   write stop_requested → read bot_container_id   (here)
        #     spawn:  write bot_container_id → read stop_requested   (bot_spawn.service)
        #
        # Each side publishes before it reads, so no interleaving lets both miss.
        #
        # AFTER THE ANSWER, never before it. The teardown waits out the runtime's SIGTERM grace
        # (RUNTIME_STOP_GRACE_SEC + 5 s), which is longer than the callers in front of this route
        # wait (the MCP edge gives up at 10 s): held here, a stop that had already worked answered
        # 504. It never decided the answer anyway — best-effort, logged, reconcile backstops — and
        # the interlock above only needs the read to come after OUR write, which it still does.
        if background is not None:
            background.add_task(_teardown_stopped, repo, runtime, list(live), stale)
        else:   # a meeting delete stopping the bot: after this call, in the same loop
            _spawn_teardown(repo, runtime, live, stale)

        if siblings:
            _log_stop_evicted(meeting_id, [row["id"] for row in siblings], native_meeting_id)
        return {
            "status": "stopping",
            "meeting_id": meeting_id,
            "native_meeting_id": native_meeting_id,
            # Named so the caller can see the stop took the ROOM, not one container. Present
            # always (empty in the ordinary one-row case) — an optional key would make "no
            # siblings" and "an older build" indistinguishable.
            "also_stopped": [row["id"] for row in siblings],
            # Rows CANCELLED outright rather than asked to leave: planned occurrences whose bot had
            # not been dispatched. Same always-present rule as `also_stopped`. `status` stays
            # "stopping" whatever the mix — it describes the request, and the api.v1 client codes
            # against it; the truthful per-row fate is on the rows themselves.
            "cancelled": [row["id"] for row in planned],
        }

    router.stop_meeting = stop_meeting   # type: ignore[attr-defined] — read by the meeting delete
    return router


async def _already_stopped(repo, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
    """The answer to a stop with nothing left to stop: this user's latest row for the room, as
    ``already_stopped`` (terminal) or ``already_stopping`` (a stop is under way), or ``None`` when
    the user never had the room. Owner-scoped by ``find_latest``'s own ``user_id`` filter."""
    finder = getattr(repo, "find_latest", None)
    if finder is None:
        return None
    try:
        row = await finder(user_id, platform, native_meeting_id)
    except Exception:  # noqa: BLE001 — a failed read keeps the plain 404, never invents a state
        return None
    if not row:
        return None
    status = str(row.get("status") or "")
    return {
        "status": "already_stopped" if status in _TERMINAL_STATUSES else "already_stopping",
        "meeting_status": status,
        "meeting_id": row.get("id"),
        "native_meeting_id": native_meeting_id,
        "also_stopped": [],
        "cancelled": [],
    }


async def _active_rows(repo, user_id: int, platform: str, native_meeting_id: str) -> list:
    """Every non-terminal row for the room, newest first — via ``find_active_rows`` when the repo
    offers it, else the single-row ``find_active`` it supersedes.

    The fallback is not decoration: ``MeetingRepo`` is a Protocol with several implementations, and
    a stop that raised AttributeError against an older one would be a worse failure than a stop that
    covers one row. Where the port is present the eviction is complete."""
    lister = getattr(repo, "find_active_rows", None)
    if lister is not None:
        return list(await lister(user_id, platform, native_meeting_id) or ())
    single = await repo.find_active(user_id, platform, native_meeting_id)
    return [single] if single else []


#: Between tries to delete a workload whose row ends once it is gone.
_TEARDOWN_RETRY_S = (1.0, 5.0, 15.0)


def _named_by_stale(rows) -> dict:
    """``{meeting id: workload}`` of the ``requested`` rows with no change for ``REQUESTED_STALE_S``
    before this stop that name a workload. Whether one has a session is asked under the row lock."""
    now = datetime.now(timezone.utc)
    return {row["id"]: row["bot_container_id"] for row in rows
            if row.get("status") == "requested" and row.get("bot_container_id")
            and (since := quiet_since("requested", row.get("updated_at"), None, 0)) is not None
            and (now - since).total_seconds() > REQUESTED_STALE_S}


async def _teardown_stopped(repo, runtime, live: list, stale: dict) -> None:
    """Delete the workload of every stopped row whose bot has not reached the meeting — re-read fresh (the stop
    interlock's read half). A row that has no bot of its own to report its end is ended here, after the
    delete: a Meet meeting between two bot pods (lifecycle/meet_respawn.py), and a ``stale`` one
    (``_named_by_stale``). While the runtime does not answer, the row keeps its status and its workload,
    and the reconcile sweep or the next stop goes on. Runs after the stop has answered; never raises."""
    for row in live:
        fresh = await _reread(repo, row)
        data, container = fresh.get("data"), fresh.get("bot_container_id")
        between = meet_respawn.waiting_on_respawn(data)
        if fresh.get("status") not in PRE_ACTIVE_STATUSES or row["id"] in stale:
            continue
        if between and not meet_respawn.next_is_due(data) and (
                not container or meet_respawn.retired_workload(data, container)):
            continue      # the next pod is starting and not named yet: that start reads the stop and ends the row
        gone = await _delete(runtime, row["id"], container, retry=between)
        if between and (gone == _DELETED or (gone == _UNKNOWN and meet_respawn.next_is_due(data))):
            await _end_between_pods(repo, fresh)
    for meeting_id, container in stale.items():
        fresh = await _reread(repo, {"id": meeting_id, "status": "requested"})
        if fresh.get("status") == "requested" and await _delete(runtime, meeting_id, container, retry=True):
            await _end_unstarted(repo, {"id": meeting_id}, workload=container)


_DELETED, _UNKNOWN = "deleted", "unknown"


async def _delete(runtime, meeting_id, container, *, retry: bool) -> Optional[str]:
    """``_DELETED`` (nothing to delete counts), ``_UNKNOWN`` to the runtime, or ``None``: no answer, after
    ``_TEARDOWN_RETRY_S`` where ``retry`` is asked for."""
    if not container or runtime is None:
        return _DELETED
    for wait in (*(_TEARDOWN_RETRY_S if retry else ()), None):
        try:
            await runtime.delete_workload(container)
            return _DELETED
        except Exception as e:  # noqa: BLE001 — best-effort; reconcile backstops
            if isinstance(e, WorkloadUnknown) and retry:
                return _UNKNOWN
            if wait is None:
                _log_stop_teardown_failed(meeting_id, container, e)
            else:
                await asyncio.sleep(wait)
    return None


def _spawn_teardown(repo, runtime, live: list, stale: dict) -> None:
    if live or stale:
        _spawned.add(t := asyncio.get_running_loop().create_task(
            _teardown_stopped(repo, runtime, list(live), stale)))
        t.add_done_callback(_spawned.discard)


async def _delete_left(repo, runtime, left: dict) -> None:
    """Delete the workloads named by rows a new start has ended. What does not work here is on the row
    (``WORKLOAD_LEFT``), and the reconcile sweep goes on with it. Never raises."""
    for meeting_id, workload in left.items():
        if runtime is not None and await _delete(runtime, meeting_id, workload, retry=True):
            try:
                await repo.merge_meeting_data(meeting_id, {WORKLOAD_LEFT: None}, quiet=True)
            except Exception as e:  # noqa: BLE001 — the sweep asks the runtime once more
                _log_stop_teardown_failed(meeting_id, workload, e)


def spawn_delete_left(repo, runtime, left: dict) -> None:
    """``_delete_left`` on a task of its own: a start does not wait for it."""
    if left:
        _spawned.add(t := asyncio.get_running_loop().create_task(_delete_left(repo, runtime, left)))
        t.add_done_callback(_spawned.discard)


async def _reread(repo, row: dict) -> dict:
    """This row as the store has it NOW — never the request's opening snapshot.

    Falls back to the snapshot against a repo without ``get_meeting`` (``MeetingRepo`` has several
    implementations): degrading to the previous, narrower behaviour beats raising AttributeError
    through a user's stop."""
    getter = getattr(repo, "get_meeting", None)
    if getter is None:
        return row
    try:
        fresh = await getter(row["id"])
    except Exception:  # noqa: BLE001 — a read failure must not fail the stop
        return row
    return fresh if isinstance(fresh, dict) else row


async def _cancel_planned(repo, row: dict) -> bool:
    """Terminalize a PLANNED occurrence the user stopped — ``failed`` / ``stopped``, immediately.

    There is no bot: nothing to publish a leave to, no workload to tear down, no session to key a
    status write by. The only correct act is to record that this occurrence is over and WHY, so that
    every downstream rule that asks "may this be dispatched?" gets its answer from a terminal row
    (``lifecycle.occurrence``) instead of from a rate rule that has no way to say never.

    See ``_CANCELLED_REASON`` above for why the terminal is ``failed`` and not a new ``cancelled``
    state. ``failure_stage`` is deliberately absent: no bot ever ran, so there is no stage to
    attribute, and stamping ``requested`` would claim a spawn that never happened.

    False when the row is no longer a plan."""
    ended = await repo.fail_meeting(
        meeting_id=row["id"],
        reason="cancelled by the user before the bot was dispatched",
        failure_stage=None,
        completion_reason=_CANCELLED_REASON,
        # A queued request's stored start (it carries the meeting passcode) goes in the same write,
        # whatever status the row was read with: it may have been queued since that read.
        data={"stop_requested": True, "queued_request": None},
        only_if=lambda status, data: status in _PLANNED_STATUSES,
    )
    if ended is None:
        return False
    try:
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event(
            "stop_cancelled_planned", audience="user", span="bots.stop",
            user_id=row.get("user_id"), meeting_id=str(row["id"]),
            fields={"was_status": row.get("status"),
                    "native_meeting_id": row.get("native_meeting_id")},
        )
    except Exception:  # noqa: BLE001 — logging never fails a stop
        pass
    return True


async def _end_unstarted(repo, row: dict, workload: Optional[str] = None) -> None:
    """End a stopped ``requested`` row that has no session and names ``workload`` (``None``: none),
    checked under the row lock."""
    await repo.fail_meeting(
        meeting_id=row["id"],
        reason="stopped by the user before any bot started",
        failure_stage="requested",
        completion_reason="stopped",
        data={"stop_requested": True},
        unstarted_only=True,
        workload=workload,
    )


async def _end_between_pods(repo, row: dict) -> None:
    """Terminalize a Meet meeting stopped while it waited for its next bot pod: ``failed`` /
    ``stopped`` at ``joining`` (no bot was ever admitted), its respawn block ``cancelled``. Asked again
    under the row lock: a meeting whose next bot has reported since is stopped like any live one."""
    block = dict(((row.get("data") or {}).get(meet_respawn.KEY)) or {})
    block["state"] = meet_respawn.CANCELLED
    block.pop("next_at", None)
    await repo.fail_meeting(
        meeting_id=row["id"],
        reason="stopped by the user while the next bot was due (Google Meet refused the last one)",
        failure_stage="joining",
        completion_reason="stopped",
        data={"stop_requested": True, meet_respawn.KEY: block},
        only_if=lambda status, data: (status in PRE_ACTIVE_STATUSES
                                      and meet_respawn.waiting_on_respawn(data)
                                      and meet_respawn.next_is_due(data) == meet_respawn.next_is_due(
                                          row.get("data"))),
    )


_STOPPING_SENDS: set = set()


def _announce_stopping(sink, row: dict, session_uid, old_status) -> None:
    """meeting.status_change -> stopping to the named system targets, on its own task (every status
    is announced). The stop never waits for it; any fault is contained here."""
    if sink is None or not hasattr(sink, "takes"):
        return
    try:
        import asyncio
        from datetime import datetime

        from vexa_meeting_api.events.webhooks import deliver_pre_active
        from vexa_meeting_api.bots.lifecycle.status_webhook import build_system_status_envelope

        def iso(v):
            return v.isoformat().replace("+00:00", "Z") if isinstance(v, datetime) else v

        meeting = {k: iso(row.get(k)) for k in (
            "id", "user_id", "platform", "native_meeting_id", "start_time", "end_time", "created_at")}
        meeting["data"] = row.get("data") if isinstance(row.get("data"), dict) else {}
        envelope = build_system_status_envelope(
            meeting, connection_id=session_uid, new_status="stopping", old_status=old_status,
            transition_source="user_stop")
        if not sink.takes(envelope):
            return
        task = asyncio.ensure_future(deliver_pre_active(
            sink, envelope, label=f"meeting:{row.get('id')}", meeting_id=row.get("id"), span="bots.stop"))
        _STOPPING_SENDS.add(task)
        task.add_done_callback(_STOPPING_SENDS.discard)
        from vexa_meeting_api.events.webhooks import track_send
        track_send(task)
    except Exception:  # noqa: BLE001 — the stop already happened; announcing it is best-effort
        pass


async def _mark_stop_requested(repo, row: dict, system_webhook_sink=None) -> dict:
    """Persist the user-stop intent on one row, keyed by its latest session, and return the row as the
    write met it. The write holds only over the status it was decided on, checked under the row lock: one
    that moved since is read again, and one that has ended is left as it ended.

    `stopping` is written ONLY over a status where the bot actually reached the meeting. It means
    "a live bot is being asked to leave", and the whole terminal chain reads it that way:
    `reconcile._WAS_ACTIVE_STATUSES` completes it, and `machine._PERSISTED_STATUS_TO_BOTSTATUS`
    rehydrates it as ACTIVE. Writing it over a PRE-ACTIVE status (a bot still in the waiting room)
    destroyed the only record of the stage the bot died in, and every downstream reader then
    concluded the bot had been live — so a bot that was never admitted was persisted as
    `completed` with zero transcript, via an `awaiting_admission → completed` edge the state
    machine does not even consider legal (#807). A pre-active bot has nothing to leave: its
    workload is torn down directly by the caller, and the terminal is attributed to the stage it
    really reached.

    A row with NO session yet (spawned so recently that the session write has not landed) still has
    to carry the flag — it is the only durable evidence the user said no, and without it the
    calendar would recreate this occurrence and send another bot. Fall back to a direct data merge.
    """
    stopped = {"stop_requested": True, STOP_REQUESTED_AT: datetime.now(timezone.utc).isoformat()}
    sessions = await repo.list_sessions(meeting_id=row["id"])
    while sessions:
        status = row.get("status")
        new_status = status if status in PRE_ACTIVE_STATUSES else "stopping"
        written = await repo.update_meeting_status(
            session_uid=sessions[-1],
            status=new_status,
            data=stopped,
            only_from=status,
        )
        if written is None:
            fresh = await _reread(repo, row)
            if fresh.get("status") == status:
                break   # not a move: the row or its session is gone
            row = fresh
            if row.get("status") in _TERMINAL_STATUSES:
                return row
            continue
        if new_status == "stopping" and status != "stopping":
            _announce_stopping(system_webhook_sink, row, sessions[-1], status)
        return row
    merge = getattr(repo, "merge_meeting_data", None)
    if merge is not None:
        await merge(row["id"], stopped, quiet=True)
    return row


def _log_stop_evicted(meeting_id, sibling_ids, native_meeting_id) -> None:
    """A stop that took down MORE than the row the caller named is a fact worth a line: it means a
    duplicate bot existed for that room, and the count is the only cheap signal of how often."""
    try:
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event(
            "stop_evicted_siblings", audience="operator", level="warning", span="bots.stop",
            fields={"meeting_id": meeting_id, "evicted": sibling_ids,
                    "native_meeting_id": native_meeting_id},
        )
    except Exception:
        pass


def _log_stop_teardown_failed(meeting_id, workload_id, err) -> None:
    # A runtime 404 (WorkloadUnknown) means termination is UNCONFIRMED — a container may still be
    # live. That is a louder failure (error) than a transient delete error (warning): the meeting
    # stays `stopping` until the reconcile sweep gets a CONFIRMED teardown, never silently "done".
    unconfirmed = isinstance(err, WorkloadUnknown)
    try:
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event(
            "stop_workload_teardown_unconfirmed" if unconfirmed else "stop_workload_teardown_failed",
            audience="system",
            level="error" if unconfirmed else "warning",
            span="bots.stop",
            fields={"meeting_id": meeting_id, "workload_id": workload_id, **for_log(err)},
        )
    except Exception:
        pass
