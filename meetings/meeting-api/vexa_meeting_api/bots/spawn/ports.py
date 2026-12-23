"""Ports (Protocols) for the bot-spawn flow — the seams that let the SAME ``build_router`` /
``request_bot`` run with real adapters (SQLAlchemy + the runtime.v1 HTTP kernel) in production
and in-process fakes in tests.

``POST /bots`` talks to two collaborators (the parent ``meetings.request_bot``):

  * **the meeting store** — insert the ``Meeting`` row (status ``requested``), eager-create the
    ``MeetingSession`` keyed by the bot's ``connectionId``, and write the resolved ``bot_container_id``
    back once the kernel reports the workload name.
  * **the runtime kernel** — spawn the platform's bot workload over ``runtime.v1`` (``POST /workloads``
    with a ``WorkloadSpec``; its profile is the platform's in ``invocation.PLATFORM_PROFILES``,
    else ``invocation.bot_profile``), returning the workload id / name. Quota-exceeded
    surfaces 429.

Each is a ``typing.Protocol`` so the app depends on BEHAVIOR, not a concrete client. ``adapters.py``
supplies the production implementations; the module's tests supply in-process fakes.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, Protocol, runtime_checkable

from vexa_meeting_api.doors.outbound import runtime_fault
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES


@runtime_checkable
class MeetingRepo(Protocol):
    """The DB side of ``POST /bots``: dedup, insert, eager session, container write-back.

    Mirrors the SQL the parent ``meetings.request_bot`` runs against ``meetings`` /
    ``meeting_sessions`` (recordings/notes live in ``meetings.data`` JSONB — no separate table).
    """

    async def find_active(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        """The user's already-active/-requested meeting for ``(platform, native_id)`` (dedup
        boundary — a non-None result means ``POST /bots`` returns 409), or ``None``.

        ACTIVE = status in ``{requested, joining, awaiting_admission, active}`` (parent's non-terminal
        set; ``stopping`` is in-flight too — see ``_ACTIVE_STATUSES``)."""
        ...

    async def find_active_rows(
        self, user_id: int, platform: str, native_meeting_id: str
    ) -> list[dict]:
        """EVERY non-terminal row the user has for ``(platform, native_id)``, newest first.

        ``find_active`` answers "is this room taken?" and returns one row, which is all the POST
        dedup needs. The user STOP needs all of them: a stop means the MEETING, not one container.
        A second row on the same link is not hypothetical — it is the shape the auto-join sweep's
        duplicate guard exists for (a manual "Send bot now" plus a calendar import that failed to
        adopt it, live 2026-08-17) — and stopping only the newest left the sibling waiting in the
        lobby to walk in after the user had said no.

        ACTIVE here includes ``stopping``: a row already on its way out is still non-terminal, and
        the caller de-duplicates on the ``stop_requested`` flag rather than on status."""
        ...

    async def find_active_rows_bound(
        self, platform: str, native_meeting_id: str, workspace_ids: list[str]
    ) -> list[dict]:
        """Every non-terminal row for ``(platform, native_id)`` bound (``data.workspace_id``) to one
        of ``workspace_ids``, whoever owns it, newest first. The live language change reads it to
        find a meeting a workspace editor may change; the caller checks the role, this only scopes
        the rows to workspaces the caller is a member of."""
        ...

    async def find_active_by_userdata(self, userdata_s3_path: str) -> Optional[dict]:
        """Any user's ACTIVE meeting whose spawn carried this ``userdata_s3_path``
        (``meeting.data.auth_userdata_path``), or ``None``. The per-identity serialization
        boundary for the deployment-wide ``BOT_AUTHENTICATED`` profile: a second concurrent spawn on
        it is refused (→ HTTP 409, ``AuthSessionBusy``). Bot accounts (``bot-account:<id>``) are NOT
        serialized: they are capped by ``count_active_by_userdata``.
        Cross-user by design: the identity is deployment-scoped, not per-user. A row with a
        ``WORKLOAD_LEFT`` still holds the profile, whatever its status: that workload may run."""
        ...

    async def count_active_by_userdata(self, userdata_s3_path: str,
                                       exclude_meeting_id: Optional[int] = None) -> int:
        """How many live meetings (any user) carry this ``auth_userdata_path`` — the load on one bot
        account, for the per-account cap. A row with a ``WORKLOAD_LEFT`` is one of them."""
        ...

    async def bot_hot_launches(self, fingerprint: str, *, content: Optional[str] = None, limit: int,
                               since: Optional[datetime] = None, until: Optional[datetime] = None) -> list:
        """Any user's launches that were given the hot run ``fingerprint`` (``data.bot_hot.fingerprint``), or, with ``content``,
        any run of that content under any name (``data.bot_hot.content``), newest first, also
        those of a meeting that was continued since: ``{launched_at, user_id, platform, native_meeting_id, status, active,
        stop_requested, reason, chosen, ran}``, what bot_hot's automatic stop counts. ``ran`` is None for a bot that reported
        nothing; ``active``: some run of the row was in the meeting. ``since`` is never earlier than HOT_LAUNCHES_WINDOW ago."""
        ...

    async def latest_bot_hot_rollout(self) -> Optional[tuple]:
        """``(rev, sha256)`` of the newest rollout a launch was made by (``data.bot_hot_used``), or None: an older signed rollout, and
        another one under its revision, are refused. The sha256 is None where no launch recorded one."""
        ...

    async def latest_auth_session(self, userdata_s3_path: str) -> Optional[dict]:
        """The NEWEST bot session (by session start) of any meeting whose spawn carried this
        ``userdata_s3_path``, any status, as ``{meeting_id, session_uid, status, end_time,
        updated_at}`` — or ``None``. The session write-back's binding: only this session may
        replace the stored browser session, so a bot whose run was superseded by a later
        authenticated spawn can no longer write. Cross-user, like ``find_active_by_userdata``."""
        ...

    async def find_latest(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        """The user's MOST-RECENT meeting for ``(platform, native_id)`` regardless of status, or
        ``None``. ``continue_meeting`` reuses this row when it is TERMINAL (completed/failed)."""
        ...

    async def create_meeting(
        self, *, user_id: int, platform: str, native_meeting_id: str, data: dict
    ) -> dict:
        """Insert a ``Meeting`` row (status ``requested``) and return it as a dict (``id``,
        ``status``, ``created_at`` …) — the row the response is built from."""
        ...

    async def create_meeting_guarded(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
        max_concurrent: Optional[int] = None,
        exclude_meeting_id: Optional[int] = None,
        session_uid: Optional[str] = None,
        claimed_at: Optional[str] = None,
        preserve_planned_schedule_until: Optional[str] = None,
    ) -> dict:
        """ATOMIC dedup + cap-check + insert — the TOCTOU-safe spawn primitive (ROB1/ROB2).

        ``session_uid`` is the run's ``MeetingSession``, written with the row: a start that dies after
        this leaves a row the sweeps can see and end.

        A ``max_concurrent <= 0`` means the user's quota is DEPLETED (0 = no bots, never
        "unlimited"): raise ``MaxBotsExceeded`` immediately, before any of the steps below.
        Only ``max_concurrent=None`` (no cap provided) skips the cap gate.

        Performs, in a SINGLE transaction with NO yield point between the checks and the insert:
          1. dedup — if the user already has an ACTIVE row for ``(platform, native_meeting_id)``,
             raise ``DuplicateMeeting`` (→ HTTP 409);
          2. cap — if ``max_concurrent`` is set and the user already has ``>= max_concurrent`` ACTIVE
             bots (``browser_session`` excluded; ``exclude_meeting_id`` not counted), raise
             ``MaxBotsExceeded`` (→ HTTP 429);
          3. claim the user's planned row for the room, or insert a ``requested`` row, and return it.
             With ``claimed_at``, a calendar occurrence later than ``preserve_planned_schedule_until``
             gives up its time to this run (planned_claim.py), so the calendar can still serve it.

        The real (SQLAlchemy) adapter serializes concurrent spawns for the SAME user with a per-user
        ``pg_advisory_xact_lock`` and backstops dedup with a unique partial index on active rows; the
        in-memory fake performs the check+insert with no ``await`` between them so the race closes
        offline too.

        The account's ``stale_requested`` rows for the room block nothing: they are ended in the same
        transaction (``ENDED_BY_START``), so a start that is refused ends none. The answer carries
        them as ``ended_stale``, a list of rows; the caller deletes their workloads (``WORKLOAD_LEFT``).

        Replaces the old separate ``find_active`` + ``count_active_bots`` +
        ``create_meeting`` pre-check sequence on the fresh-insert path."""
        ...

    async def reopen_meeting(
        self, *, meeting_id: int, user_id: int, max_concurrent: Optional[int] = None,
        data_patch: Optional[dict] = None, session_uid: Optional[str] = None,
    ) -> dict:
        """Reset a TERMINAL meeting row back to ``requested`` for a continued run (``continue_meeting``):
        clear the prior terminal attribution, keep the row id (so transcripts/recordings keyed by it
        survive), and freeze the new session's service-selection facts. Returns the updated row.

        A continued run is a start: ``max_concurrent`` is counted in the same transaction, under the
        per-user lock ``create_meeting_guarded`` takes, and a full account gets ``MaxBotsExceeded``.
        ``session_uid`` is the run's session, written with it. The account's other rows for the room are
        treated, and answered as ``ended_stale``, as in ``create_meeting_guarded``."""
        ...

    async def create_session(self, *, meeting_id: int, session_uid: str) -> None:
        """Eager-create the ``MeetingSession`` keyed by ``session_uid`` (== the bot's
        ``connectionId``), so a recording upload resolves its meeting before the bot reports
        ``active`` (parent ``meetings.py`` MeetingSession insert). N sessions accumulate per
        meeting (one per bot connection / continued run)."""
        ...

    async def list_sessions(self, *, meeting_id: int) -> list:
        """All ``session_uid``s for a meeting, oldest-first — the sessions the response lists."""
        ...

    async def set_bot_container(self, *, meeting_id: int, bot_container_id: str) -> dict:
        """Record the kernel-assigned workload id/name on the meeting and return the updated row."""
        ...

    async def note_start(self, *, bot_container_id: str, heard: str) -> Optional[dict]:
        """Keep on the row that names this workload what its start ``heard`` (``START_HEARD``), under the
        row's lock: ``{"meeting_id", "session_uid", "both"}``, ``both`` once ``NO_ANSWER`` and
        ``START_FAILED`` are known of this same workload; then the workload is also a ``WORKLOAD_LEFT``,
        which the caller deletes. None, and nothing is written, when its bot has
        reported (``meet_respawn.bot_not_heard``) or no row names it any more."""
        ...

    async def fail_meeting(
        self,
        *,
        meeting_id: int,
        reason: str,
        failure_stage: Optional[str] = "requested",
        completion_reason: str = "start_failed",
        data: Optional[dict] = None,
        only_if: Optional[Callable[[str, Optional[dict]], bool]] = None,
        unstarted_only: bool = False,
        workload: Optional[str] = None,
    ) -> Optional[dict]:
        """Mark a meeting ``failed`` BY ID (no session_uid), stamping ``reason``/``failure_stage`` into
        ``meeting.data`` — the spawn-time failure path (#718). A workload dead on arrival is refused
        BEFORE the ``MeetingSession`` exists, so the session-keyed ``update_meeting_status`` cannot
        reach the row; this fails it directly so no ``requested`` row lingers for the reaper to flip
        reason-less. Returns the updated row (or ``None`` for an unknown id). ``only_if`` and
        ``unstarted_only`` (still ``requested``, no session, naming ``workload`` and no
        other; with one, unchanged for ``REQUESTED_STALE_S``) are checked under the row lock; a row that fails them is left alone (``None``).

        ``completion_reason`` defaults to the spawn path's ``start_failed``. The USER-STOP terminals
        pass ``stopped`` — and whatever the caller passes, ``stop_requested`` on the row (or in
        ``data``) DOMINATES it (``lifecycle.machine.dominant_completion_reason``), so this writer
        cannot record a fault over a stop either.

        ``failure_stage=None`` writes NO stage: a PLANNED row that is cancelled before any bot
        existed has no stage to attribute, and inventing one ("requested") would claim a spawn that
        never happened. ``data`` merges extra keys (the stop path's ``stop_requested``).

        ``only_if(status, data)`` is asked under the row lock; when it says no, nothing is written and
        the answer is ``None``. A caller that decided on an earlier read passes it."""
        ...

    async def get_meeting(self, meeting_id: int) -> Optional[dict]:
        """Read ONE meeting row by id — the spawn fence's fresh read of ``data.stop_requested``
        (and the stop route's fresh read of ``bot_container_id``). Deliberately not served from any
        snapshot the caller already holds: both readers exist precisely because the row may have
        changed under them."""
        ...

    async def count_active_bots(self, *, user_id: int, exclude_meeting_id: Optional[int] = None) -> int:
        """Count the user's ACTIVE (non-terminal) bots for the max-bots quota (P3e).

        EXCLUDES infra ``browser_session`` workloads (parent ``meetings.py:1091``
        ``Meeting.platform != "browser_session"``). The active set is
        ``{requested, joining, awaiting_admission, active}``. ``exclude_meeting_id`` lets a
        ``continue_meeting`` reopen not double-count the row it is about to reuse."""
        ...

    async def list_service_authority_sessions(self) -> list[dict]:
        """Active admitted rows carrying a frozen service-authority identity."""
        ...

    async def record_service_authority_decision(
        self,
        *,
        meeting_id: int,
        request: Any,
        decision: Any,
    ) -> bool:
        """Append the next monotonic boundary decision; return whether it was new.

        A decision for a boundary held in ``debt_boundaries`` settles that entry: the entry
        leaves the list (``[]`` once empty), ``debt_settled_count`` is incremented and
        ``debt_open`` turns false once no entry remains. An enforced deny moves only a live
        (``active``/``needs_help``) row to ``stopping``; on any other row it is recorded with
        ``teardown_skipped=meeting_not_live`` and nothing is torn down."""
        ...

    async def list_service_authority_debt_sessions(self) -> list[dict]:
        """Rows in ANY status whose ``service_authority.debt_open`` is true, so the debt of a
        meeting stopped by a catch-up deny, or ended during an outage, is still replayed."""
        ...

    async def record_service_authority_debt(
        self,
        *,
        meeting_id: int,
        request: Any,
    ) -> bool:
        """Book one fail-open minute (authority unavailable) as debt WITHOUT advancing
        ``last_boundary_at``; idempotent per boundary. Return whether the entry is new."""
        ...

    async def list_service_authority_teardowns(self) -> list[dict]:
        """Denied stop intents whose runtime teardown is not yet confirmed."""
        ...

    async def claim_service_authority_teardown(
        self,
        *,
        meeting_id: int,
        claim_id: str,
        claimed_at: Any,
        lease_seconds: float,
    ) -> Optional[dict]:
        """Lease one pending teardown under storage serialization."""
        ...

    async def confirm_service_authority_teardown(
        self,
        *,
        meeting_id: int,
        decision_id: str,
        claim_id: str,
    ) -> bool:
        """Mark one matching stop intent confirmed; replay returns false."""
        ...

    async def get_status_by_session(self, *, session_uid: str) -> Optional[str]:
        """Resolve ``session_uid`` (== the bot's ``connectionId``) → the meeting's CURRENT persisted
        status string, or ``None`` for an unknown session. Used to REHYDRATE the in-memory lifecycle
        FSM after a meeting-api restart (LIFECYCLE-409): the in-memory store is non-durable, so the
        callback reconciles a fresh/empty record against the DB's real status BEFORE applying the
        bot's event (else a terminal event on an empty store creates a status=None record and 409s)."""
        ...

    async def get_lifecycle_state_by_session(self, *, session_uid: str) -> Optional[dict]:
        """Return the persisted lifecycle state needed to restore the FSM after restart.

        Shape: ``{"status": str, "data": dict, "user_id": int}``. The transition trail is part of the durable
        lifecycle fact: restoring only the current status would erase the producer-observed
        admission time when the terminal callback arrives after a process restart.
        """
        ...

    async def is_newest_session(self, *, session_uid: str) -> Optional[bool]:
        """Whether ``session_uid`` is its meeting's newest session (every launch, respawn and continued run makes one);
        ``None`` for a session no meeting has. A report of an older one is not the meeting's any more."""
        ...

    async def update_meeting_status(
        self,
        *,
        session_uid: str,
        status: str,
        completion_reason: Optional[str] = None,
        failure_stage: Optional[str] = None,
        data: Optional[dict] = None,
        only_from: Optional[str] = None,
    ) -> Optional[dict]:
        """Persist a bot ``lifecycle.v1`` advance to the DB meeting row + RETURN the updated row dict
        (incl. ``data`` — so the lifecycle callback can deliver the per-user webhook from
        ``meeting.data`` without a second read), or ``None`` for an unknown session. Set
        ``status`` and merge ``completion_reason`` / ``failure_stage`` + the receiver's forensics into
        ``meeting.data`` JSONB. Maps ``session_uid`` (== the bot's ``connectionId``) → meeting via
        ``meeting_sessions``; a no-op for an unknown session (e.g. a self-host bot). So the live FSM is
        DURABLE + QUERYABLE (``GET /meetings`` reflects it, survives a restart) — not only the
        in-process ``MeetingStore``. ``only_from``: write nothing, and return ``None``, unless the row
        still has that status, under its lock."""
        ...


@runtime_checkable
class RuntimeClient(Protocol):
    """The runtime.v1 spawn hop. ``create_workload`` POSTs a ``WorkloadSpec`` to the kernel's
    ``POST /workloads`` and returns ``{"workloadId": ..., "state": ...}`` (the parent's
    ``_spawn_via_runtime_api`` over ``POST /containers``). Raises ``QuotaExceeded`` on 429."""

    async def create_workload(self, spec: dict) -> dict:
        ...

    async def delete_workload(self, workload_id: str) -> None:
        """Tear down a previously-spawned workload (``DELETE /workloads/{id}`` on the kernel).

        The COMPENSATION for a partial spawn (ROB3) and the reconcile sweeps' orphan-kill. A clean
        return means the kernel CONFIRMED the teardown (workload destroyed). Raises
        ``WorkloadUnknown`` on a 404 — the kernel does not know the workload, so termination is
        UNCONFIRMED: a container may still be live (a recreated runtime that lost its registry).
        Callers must treat that as failure-to-confirm and fail loud, never as "already gone"."""
        ...

    async def get_workload(self, workload_id: str) -> Optional[dict]:
        """The bot LIVENESS probe (``GET /workloads/{id}`` on the kernel). Returns the workload status
        ``{"workloadId": ..., "state": ...}`` while the kernel still tracks it, or ``None`` when the
        workload is GONE (404 — destroyed and reaped from the store). The reconcile sweep keys the
        active-reap on this, NOT on transcript-segment staleness: a quiet-but-live bot keeps a
        ``running`` workload, so it is never reaped on silence alone."""
        ...


class QuotaExceeded(Exception):
    """The runtime kernel rejected the spawn for owner quota (429) — surfaced as HTTP 429.

    The defense-in-depth BACKSTOP for the per-user concurrency cap: meeting-api pre-checks the cap
    (``MaxBotsExceeded``), and the kernel re-checks it via its ``owner_quota`` (this)."""


class MaxBotsExceeded(Exception):
    """meeting-api's OWN per-user concurrency pre-check rejected the spawn (P3e) — HTTP 429.

    Raised BEFORE the runtime call when the user already has ``max_concurrent`` ACTIVE bots
    (excluding infra ``browser_session``). Distinct from ``QuotaExceeded`` (the kernel's backstop),
    but both map to 429 at the route."""

    def __init__(self, user_id: int, cap: int):
        self.user_id = user_id
        self.cap = cap
        super().__init__(f"User has reached the maximum concurrent bot limit ({cap}).")


#: What a caller is told of it. The exception's own text names the settings, for the operator's log and boot.
AUTH_SESSION_SENTENCE = ("Signed-in bots are not set up correctly on this server. Whoever runs this server has to "
                         "fix it.")


class AuthSessionNotConfigured(Exception):
    """``BOT_AUTHENTICATED=true`` without a complete userdata store config — HTTP 503.

    Authenticated mode is a deployment property: the knob demands ``BOT_USERDATA_S3_PATH`` +
    ``BOT_S3_ENDPOINT`` + ``BOT_S3_BUCKET`` (scoped credentials via ``BOT_S3_ACCESS_KEY`` /
    ``BOT_S3_SECRET_KEY``). A spawn is refused loud BEFORE any DB write — never a bot that
    silently joins anonymous when the operator configured signed-in."""


class AuthSessionBusy(Exception):
    """A second concurrent authenticated spawn against the SAME stored session — HTTP 409.

    Names the conflicting meeting so the operator can wait for or stop it. One identity,
    one writer: serializing spawns per ``userdata_s3_path`` protects both the account's
    risk posture (one cookie jar live from one place) and write-back integrity."""

    def __init__(self, conflicting_meeting_id: int, userdata_s3_path: str):
        self.conflicting_meeting_id = conflicting_meeting_id
        self.userdata_s3_path = userdata_s3_path
        super().__init__(
            f"authenticated session '{userdata_s3_path}' is in use by active meeting "
            f"{conflicting_meeting_id} — one stored session runs one bot at a time"
        )


class SpawnFailed(Exception):
    """The runtime kernel could not start the workload (non-201, non-429) — meeting → failed.

    ALSO raised (ROB3) when a post-spawn DB write fails AFTER the workload was created: the orphaned
    workload is torn down (``RuntimeClient.delete_workload``) and the spawn is re-raised as this, so
    the route maps it to 502 and no inconsistent half-spawned state is left behind.

    ``str()`` is always the fixed sentence of its ``kind`` (``runtime_fault``), safe on a row, in an
    answer or in a webhook. The HTTP ``status`` and the ``text_length`` of the runtime's answer are for the
    log (``runtime_fault.for_log``)."""

    def __init__(self, *, kind: str = runtime_fault.NOT_STARTED, reference: str = "",
                 status: Optional[int] = None, text_length: Optional[int] = None) -> None:
        super().__init__(runtime_fault.sentence(kind, reference))
        self.kind = kind
        self.reference = reference
        self.status = status
        self.text_length = text_length


class WorkloadUnknown(Exception):
    """The runtime answered 404 for a workload id — it does NOT know the workload.

    NOT evidence the container is gone: a runtime whose registry was lost (recreate) 404s over a
    STILL-RUNNING bot (the orphaned-live-bot incident). A delete/stop that gets this must report
    termination as UNCONFIRMED (fail loud), and the lifecycle FSM must never advance a meeting to
    a terminal state on it — only positive evidence (a tracked terminal workload state, or the
    bot's own lifecycle callback) advances the FSM."""

    def __init__(self, workload_id: str):
        self.workload_id = workload_id
        super().__init__(f"runtime does not know workload {workload_id!r} (termination unconfirmed)")


#: Why a bot that should transcribe was not started, as its caller is told. What is wrong with a configured
#: backend (its kind and status) is the operator's: the log has it, the answer does not.
_NOT_STARTED = "The bot was not started: {} on this server. Whoever runs this server has to fix it."
TRANSCRIPTION_NOT_SET_UP = _NOT_STARTED.format("transcription is not set up")
TRANSCRIPTION_NOT_WORKING = _NOT_STARTED.format("transcription is not working")


class TranscriptionNotConfigured(Exception):
    """``transcribe_enabled`` and no working transcription backend — HTTP 503 with a fixed sentence."""

    def __init__(self, kind: str = "not_configured"):
        self.kind = kind
        super().__init__(TRANSCRIPTION_NOT_SET_UP if kind == "not_configured" else TRANSCRIPTION_NOT_WORKING)


class SavedTranscriptionNotWorking(TranscriptionNotConfigured):
    """The transcription endpoint the person saved in Settings failed its test. It is theirs to fix, so the
    sentence says what is wrong; never the URL or the token."""

    def __init__(self, reason: str, status: Optional[int] = None):
        self.kind = "saved_endpoint"
        code = f" (HTTP {status})" if status else ""
        Exception.__init__(self, f"The bot was not started: your saved transcription endpoint is not "
                                 f"working: {reason}{code}. Fix it in Settings (PUT /user/transcription).")


# ── shared row-shaping helpers (here, not in adapters, so the in-memory fakes reuse the
#    EXACT same code without importing the SQLAlchemy adapters module) ─────────────────

def _stopped_reopen_detail(meeting_id) -> str:
    """The 409 a ``continue_meeting`` against a USER-STOPPED row answers with.

    Outward-facing, so it names the working path and nothing else: a stopped meeting is finished,
    and a new run is a new ``POST /bots``."""
    return (
        f"meeting {meeting_id} was stopped by the user and cannot be continued — "
        f"POST /bots again (without continue_meeting) to start a new bot"
    )


def merge_data(data: dict, patch: Optional[dict]) -> dict:
    """``patch`` over a meeting's ``data``, in place; None removes the key. ``bot_hot_used`` only rises. Every repo method that
    writes a launch to an existing row merges with this, SQL and fake; the SQL ones call it on the row they hold locked."""
    patch = {**(patch or {}), **newest_used(data, patch)}
    for key, value in patch.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    return data


def newest_used(data: dict, patch: Optional[dict]) -> dict:
    """The ``bot_hot_used`` a row with ``data`` has after ``patch``, as a patch; empty when ``patch`` brings none."""
    from vexa_meeting_api.bots.hot import newer_used

    given = (patch or {}).get("bot_hot_used")
    return {"bot_hot_used": newer_used(data.get("bot_hot_used"), given)} if given else {}


_HOT_BEFORE_CAP = 20
HOT_LAUNCHES_WINDOW = timedelta(days=30)      # how far back the automatic stop reads


def _archive_hot_launch(data: dict, status: str) -> dict:
    """Keep the hot launch that ends here in ``data.bot_hot_before``, in the keys the row itself has it in. Called by both
    ``reopen_meeting`` implementations: the automatic stop counts launches, and the next one takes this one's place on the row."""
    chosen, ran = data.get("bot_hot"), data.get("bot_hot_ran")
    if not isinstance(chosen, dict) or (not ran and _was_active(data)):
        return data
    kept = {
        "bot_hot": {k: chosen[k] for k in ("variant", "reason", "rollout_rev", "fingerprint", "launched", "join", "capture", "stopped")
                    if k in chosen},
        **({"bot_hot_ran": {k: ran[k] for k in ("join", "capture", "joined", "confirm", "audio_ms", "no_audio_ms") if k in ran}}
           if ran else {}),
        "status": status, "completion_reason": data.get("completion_reason"),
    }
    data["bot_hot_before"] = [*(data.get("bot_hot_before") or []), kept][-_HOT_BEFORE_CAP:]
    return data


def _claim_earlier_run(data: dict) -> dict:
    """A plan (``idle``/``scheduled``) a launch claims can hold a run that ended before PUT …/intent made it a plan again.
    Called by both ``create_meeting_guarded`` claims: that run is kept as ``reopen_meeting`` keeps it, and the launch that
    claims the row starts without its choice, its report or its ending, so what the bot reports next is of this launch."""
    _archive_hot_launch(data, _run_status(data, "idle"))
    data.pop("bot_hot", None)
    data.pop("bot_hot_ran", None)
    _archive_completion(data)
    return data


def _run_status(data: dict, status: str) -> str:
    """The status of the run on a row: a plan's (``idle``/``scheduled``) is how its run ended, if it ran."""
    if status not in ("idle", "scheduled"):
        return status
    last = (data.get("status_transition") or [None])[-1]
    return last["to"] if isinstance(last, dict) and last.get("to") in ("completed", "failed") else status


def _mark_trail(data: dict) -> dict:
    """A launch on a reused row (reopened or claimed) notes in its ``bot_hot`` where its own part of the row's
    ``status_transition`` begins: the trail of the runs before stays on the row, and is not this launch's."""
    chosen = data.get("bot_hot")
    if isinstance(chosen, dict):
        data["bot_hot"] = {**chosen, "trail_from": len(data.get("status_transition") or [])}
    return data


def _was_active(data: dict) -> bool:
    """Whether the launch on the row was in the meeting, by its own part of ``status_transition``."""
    chosen = data.get("bot_hot") if isinstance(data.get("bot_hot"), dict) else {}
    start = chosen.get("trail_from", 0) if isinstance(chosen.get("trail_from", 0), int) else 0
    return any(isinstance(t, dict) and t.get("to") == "active" for t in (data.get("status_transition") or [])[start:])


def _joined_at(data: dict) -> Optional[datetime]:
    """When the launch on the row first reached ``active``, by its own part of ``status_transition``, as naive UTC; None
    when it did not, or the time does not read."""
    chosen = data.get("bot_hot") if isinstance(data.get("bot_hot"), dict) else {}
    start = chosen.get("trail_from", 0) if isinstance(chosen.get("trail_from", 0), int) else 0
    for t in (data.get("status_transition") or [])[start:]:
        if isinstance(t, dict) and t.get("to") == "active" and isinstance(t.get("timestamp"), str):
            try:
                at = datetime.fromisoformat(t["timestamp"].replace("Z", "+00:00"))
            except ValueError:
                return None
            return (at.astimezone(timezone.utc) if at.tzinfo else at).replace(tzinfo=None)
    return None


HOT_LAUNCH_AHEAD = timedelta(seconds=60)      # how far ahead of this process's clock a launch's own time may be


def hot_launches(rows: list, fingerprint: str, *, content: Optional[str] = None, limit: int, since: Optional[datetime] = None,
                 until: Optional[datetime] = None, now: Optional[datetime] = None) -> list:
    """``bot_hot_launches``' answer from meeting rows that hold such a launch, now or in ``bot_hot_before``. A launch is
    dated by the clock of the process that made it: one dated more than HOT_LAUNCH_AHEAD after now is left out, or it
    would stay the newest, and a join there would hold off the automatic stop until its time came."""
    latest = (now or datetime.now(timezone.utc).replace(tzinfo=None)) + HOT_LAUNCH_AHEAD
    out, ahead = [], []
    for m in rows:
        d = m["data"]
        now = {"status": _run_status(d, m["status"]), "active": _was_active(d), "joined_at": _joined_at(d), **{
            k: d.get(k) for k in ("bot_hot", "bot_hot_ran", "completion_reason", "stop_requested")}}
        for one in (now, *(d.get("bot_hot_before") or [])):
            chosen = one.get("bot_hot") or {}
            if chosen.get("fingerprint") != fingerprint and (content is None or chosen.get("content") != content):
                continue
            at = datetime.fromtimestamp(chosen.get("launched") or 0, timezone.utc).replace(tzinfo=None)
            if at > latest:
                ahead.append(at)
                continue
            if (since is None or at >= since) and (until is None or at <= until):
                out.append({"launched_at": at, "user_id": m["user_id"], "platform": m["platform"],
                            "native_meeting_id": m["native_meeting_id"], "status": one["status"], "active": one.get("active", False),
                            "stop_requested": one.get("stop_requested"), "reason": one.get("completion_reason"),
                            "chosen": chosen, "ran": one.get("bot_hot_ran"), "joined_at": one.get("joined_at")})
    if ahead:
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event("bot_hot_launch_ahead_of_clock", audience="ops", level="warning", span="bots.hot",
                  fields={"fingerprint": fingerprint, "left_out": len(ahead),
                          "ahead_s": int((max(ahead) - latest + HOT_LAUNCH_AHEAD).total_seconds())})
    return sorted(out, key=lambda r: r["launched_at"], reverse=True)[:limit]


# The terminal attribution ``reopen_meeting`` used to DELETE. A continued run is a second run on one
# row, so the first run's ending is history, not noise: erasing it left no record that the row had
# ever completed, which is how a resurrected row (row 90008) read as if it had never ended.
_COMPLETION_HISTORY_KEY = "completion_history"
_ARCHIVED_KEYS = ("completion_reason", "failure_stage", "failure_reason")
_COMPLETION_HISTORY_CAP = 20


def _archive_completion(data: dict) -> dict:
    """Move a row's terminal attribution into ``data.completion_history`` instead of erasing it.

    Called by both ``reopen_meeting`` implementations (SQL + fake) so the two cannot drift. Capped
    like every other ring-buffer this codebase persists into ``meeting.data``; a row reopened
    hundreds of times must not grow its JSONB without bound."""
    archived = {key: data.pop(key) for key in _ARCHIVED_KEYS if data.get(key) is not None}
    if not archived:
        return data
    archived["reopened_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    history = data.get(_COMPLETION_HISTORY_KEY)
    history = list(history) if isinstance(history, list) else []
    history.append(archived)
    data[_COMPLETION_HISTORY_KEY] = history[-_COMPLETION_HISTORY_CAP:]
    return data

class MeetingStopped(Exception):
    """The user's STOP applies to this meeting, so no bot may be started on it → HTTP 409.

    Two spawn paths raise it, both from the same rule (an explicit stop is final: it stops the bot
    and no new bot is started on the meeting):

      * **the spawn fence** — a DELETE landed while this very spawn was in flight
        (row 90008): DELETE 0.4s after POST answered 200 and flagged the row, then the workload was
        created and the bot joined, because the stop's direct teardown targeted a workload that did
        not exist yet and the leave command was published before the bot could subscribe.
      * **``continue_meeting``** — reopening a row the user STOPPED would resurrect exactly the run
        they ended (a continue resurrected 90008 to ``requested`` with ``stop_requested`` still true).

    A stopped meeting is not a broken one: a fresh ``POST /bots`` (without ``continue_meeting``)
    starts a new run on a new row, and that is the documented path. The detail string says so."""


class StartsBusy(Exception):
    """The account's starts could not be counted in time: another one holds the lock → HTTP 503, retry."""


class DuplicateMeeting(Exception):
    """The user already has an active/requested meeting for (platform, native_id) → HTTP 409.

    Raised by ``MeetingRepo.create_meeting_guarded`` (the atomic dedup) — either because the in-txn
    dedup query found an active row, or because the unique partial index on active rows rejected the
    concurrent insert (the DB-level backstop). Re-exported from ``service`` for the router's mapping."""


#: ``data`` key: when the user's stop was recorded, beside ``stop_requested``.
STOP_REQUESTED_AT = "stop_requested_at"


#: ``data`` key: when the stopping bot last wrote to its row itself (a recording chunk).
BOT_WROTE_AT = "bot_wrote_at"

#: ``data`` key: a workload that nothing may run as any more, until the runtime deleted it or does not know
#: it: the one named by a row that a new start ended (``ENDED_BY_START``), and one that the runtime reported
#: or refused as not started (its own call to the substrate may only have had no answer). Whoever writes it
#: deletes it after the commit, and the reconcile sweep goes on with what is left.
WORKLOAD_LEFT = "workload_left"

#: ``data`` key: what a start heard of the workload it asked for, ``{"workload", "heard"}``. ``NO_ANSWER``:
#: its create call got no answer. ``START_FAILED``: the runtime reported that it did not start. Whoever
#: writes the second of the two ends the row. It stays on the ended row: a bot that reports from this
#: workload all the same is stopped (``lifecycle/callbacks/bot_events.py``).
START_HEARD = "start_heard"
NO_ANSWER, START_FAILED = "no_answer", "start_failed"


def both_heard(data: dict, workload: str, heard: str) -> bool:
    """Add ``heard`` of ``workload`` to a row's ``data``; True, with ``WORKLOAD_LEFT``, once both are
    there. What was heard of an earlier workload of the row goes."""
    was = data.get(START_HEARD)
    known = set(was.get("heard") or ()) if isinstance(was, dict) and was.get("workload") == workload else set()
    known.add(heard)
    data[START_HEARD] = {"workload": workload, "heard": sorted(known)}
    both = known >= {NO_ANSWER, START_FAILED}
    if both:
        data[WORKLOAD_LEFT] = workload
    return both


def not_started(workload: str) -> dict:
    """The marks of a row whose start the runtime refused."""
    return {START_HEARD: {"workload": workload, "heard": [START_FAILED]}, WORKLOAD_LEFT: workload}


#: The ``failure_reason`` of an account's own ``stale_requested`` rows that its new start in the room ends,
#: as its owner's stop would.
ENDED_BY_START = "ended by a new start in the same room; no bot had joined"

#: However long a stopping bot keeps writing, its row is reconciled this many seconds after the stop
#: (``STOP_RECONCILE_MAX_S`` sets another number). The default is the longest a healthy stop takes by
#: the bot's own bounds: 25 s for the last transcription (STOP_TRANSCRIBE_BUDGET_MS) + 8 s to leave
#: the room + 91.5 s for one recording chunk (three tries of 30 s and their backoff). A longer STOP_RECONCILE_GRACE_S wins.
DEFAULT_STOP_MAX_S = 125.0


def stop_max_s() -> float:
    try:
        value = float(os.getenv("STOP_RECONCILE_MAX_S") or DEFAULT_STOP_MAX_S)
    except ValueError:
        return DEFAULT_STOP_MAX_S
    return value if value > 0 else DEFAULT_STOP_MAX_S


def _instant(value: Any) -> Optional[datetime]:
    try:
        at = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def is_leaving(status: Optional[str], stop_requested: Any) -> bool:
    """A bot asked to leave, whose row is held to the short stop window. A stop of a bot that waits for
    help keeps ``needs_help``, so that the row still says it never got in."""
    return status == "stopping" or (status == "needs_help" and bool(stop_requested))


def quiet_since(status: Optional[str], updated_at: Any, data: Any, grace: float) -> Optional[datetime]:
    """When a row's ``grace`` started. A leaving row's (``is_leaving``) is its stop, or its bot's own last write after
    it, so that the row is due at most ``stop_max_s()`` after the stop. A stop recorded before the time was
    kept has only ``updated_at``, as has every other status."""
    data = data if isinstance(data, dict) else {}
    leaving = is_leaving(status, data.get("stop_requested"))
    stopped = _instant(data.get(STOP_REQUESTED_AT)) if leaving else None
    if stopped is None:
        return _instant(updated_at)
    wrote = _instant(data.get(BOT_WROTE_AT))
    if wrote is None or wrote <= stopped:
        return stopped
    return min(wrote, stopped + timedelta(seconds=max(0.0, stop_max_s() - grace)))


def reconcile_grace_for_status(
    status: Optional[str],
    stop_grace: float,
    active_grace: float,
    preactive_grace: Optional[float] = None,
    *,
    stop_requested: Any = False,
) -> float:
    """The reconcile window a stale row is measured against — the ONE definition both the SQL adapter
    and the in-memory fake read, so the two listings can never drift.

      * LEAVING        → ``stop_grace``      (``is_leaving``: a stop was requested, clear it fast)
      * PRE-ACTIVE     → ``preactive_grace`` (must OUTLAST the lobby budget we issued — #862)
      * everything else→ ``active_grace``    (a bot-present row: a longer idle before we look)
    """
    if is_leaving(status, stop_requested):
        return stop_grace
    # Their row goes quiet by DESIGN: a bot parked in a waiting room reports `awaiting_admission` once and
    # then polls silently for its whole lobby budget, so they carry their OWN (longer) window.
    if status in PRE_ACTIVE_STATUSES:
        return active_grace if preactive_grace is None else preactive_grace
    return active_grace
