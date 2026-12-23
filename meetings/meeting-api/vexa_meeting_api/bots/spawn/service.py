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
  5. spawn the platform's bot workload over ``runtime.v1`` (``RuntimeClient.create_workload`` —
     profile ``meeting-bot`` or ``discord-bot``, resolved from ``platform``),
  6. eager-create the ``MeetingSession`` keyed by the bot's ``connectionId`` (== session_uid),
  7. write the kernel workload id back as ``bot_container_id``,
  8. return the ``api.v1`` ``MeetingResponse`` (now listing its ``sessions``).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from vexa_meeting_api.doors.outbound import runtime_fault
from vexa_meeting_api.machinery.infra.declared_settings import START_REFUSING_KINDS, cached_probe_verdict
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.authority import (
    AllowAllServiceAuthority,
    ServiceAuthorityDenied,
    ServiceAuthorityRequest,
    ServiceAuthorityUnavailable,
)
from vexa_meeting_api.bots.spawn.auth_session import auth_session_config
from vexa_meeting_api.bots.spawn.invocation import (
    NO_BROWSER_PLATFORMS,
    NO_MEETING_URL_PLATFORMS,
    PLATFORM_PROFILES,
    build_invocation,
    build_workload_spec,
    mint_meeting_token,
)
from vexa_meeting_api.bots.spawn.shared_login import SharedLoginRefused, may_use
from vexa_meeting_api.bots.spawn.meeting_host import TEAMS_HOST_SUFFIXES, allowance_entries, check_meeting_url_async
from vexa_meeting_api.bots import transcription_language as tlang
from vexa_meeting_api.bots.spawn import saved_stt_probe
from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream
from vexa_meeting_api.bots.spawn import admission
from vexa_meeting_api.bots.spawn import admission_queue
from vexa_meeting_api.bots.spawn.planned_claim import claim_window
from vexa_meeting_api.bots.spawn.ports import (
    AuthSessionBusy,
    DuplicateMeeting,
    MaxBotsExceeded,
    MeetingRepo,
    MeetingStopped,
    QuotaExceeded,
    RuntimeClient,
    SpawnFailed,
    StartsBusy,
    WorkloadUnknown,
    SavedTranscriptionNotWorking,
    TranscriptionNotConfigured,
    NO_ANSWER,
    WORKLOAD_LEFT,
    not_started,
    _stopped_reopen_detail,
)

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
    "NO_MEETING_URL_PLATFORMS",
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

# Non-terminal statuses (parent's active set) — a prior meeting in one of these blocks a new spawn.
_ACTIVE_STATUSES = ("requested", "joining", "awaiting_admission", "active", "stopping")
_TERMINAL_STATUSES = ("completed", "failed")

# How stale an `stt` probe verdict may be and still refuse a spawn (#511 C3). Matches the probe's
# declared ttl_s: past it the cache holds no actionable opinion, so a spawn proceeds rather than
# blocking on a verdict that predates the operator's fix.
_STT_VERDICT_MAX_AGE_S = 60.0

# Construct-URL templates per platform (the parent's ``Platform.construct_meeting_url``, core set).
# NO jitsi template: a jitsi room name is scoped to a DEPLOYMENT (meet.jit.si is only the public
# one), so constructing a URL from the bare id would silently join the public room of that name —
# the wrong meeting, on someone else's deployment. jitsi callers pass an explicit ``meeting_url``
# (same passthrough zoom uses); the UI, MCP, and calendar paths all carry it.
#
# Teams is NOT one template: see ``_teams_url`` — its two id shapes join over two different paths.
_URL_TEMPLATES = {
    "google_meet": "https://meet.google.com/{native_meeting_id}",
    "telemost": "https://telemost.yandex.ru/j/{native_meeting_id}",
}
#: The id of a telemost.yandex.ru/j/<id> link; anything else builds no URL.
_TELEMOST_ID = re.compile(r"[0-9]{1,32}")

# The two Teams meeting-id shapes, and why one template cannot serve both.
#
#   * THREAD id — ``19:meeting_…@thread.v2``, the id inside a classic ``/l/meetup-join/`` deep
#     link. It joins at ``/l/meetup-join/<thread>`` and carries no separate passcode: the deep
#     link's own query string is the credential, so a caller holding this id holds the whole URL.
#   * SHORT id — the 10–16 digit meeting id Teams prints next to "Meeting ID / Passcode" and
#     hands out as ``…/meet/<id>?p=<passcode>``. It joins at ``/meet/<id>``, and the passcode is
#     a SEPARATE value by construction — this is the ONLY shape for which a bare id plus its own
#     ``passcode`` field is a complete address.
#
# Only the SHORT shape is matched: it is the one that needs a different path from the one every
# Teams id used to get, and its 10–17 digit range mirrors the SSOT parsers that produce these ids
# (``collector.meeting_link``, the MCP ``link_parser``). Everything else — thread ids included —
# stays on ``/l/meetup-join/``. Interpolating a SHORT id into that path builds
# ``/l/meetup-join/123456789012345``: the wrong path for that id, and with nowhere for the
# passcode to go (#892). Teams answers that path with its sign-in page, never a pre-join:
# bare 16- and 17-digit ids built onto it end in `teams_auth_redirect`, while 17-digit ids handed
# out as ``/meet/<id>`` join. Hence 17, not 16.
_TEAMS_SHORT_ID = re.compile(r"^\d{10,17}$")

# A THREAD id is not a whole address on its own. Teams' deep link is
# ``/l/meetup-join/<thread>/0?context={"Tid":…,"Oid":…}``: the ``context`` names the organizer's
# tenant, and without it Teams cannot place an anonymous guest, so it sends the browser to the
# Microsoft sign-in page and no host is ever asked to admit the bot. On prod, 7 days to 28 Oct
# 2026, 9 of 9 bare thread ids ended ``teams_auth_redirect``; the same shape with its ``context``
# never did. Reproduced on our own Graph-created meeting the same day (bare → sign-in page, with
# context → pre-join). A bare thread id cannot be joined, so the door refuses it.
_TEAMS_THREAD_ID = re.compile(r"^19:[^@\s]+@thread\.[a-z0-9]+$", re.IGNORECASE)


def teams_id_needs_meeting_url(native_meeting_id: str) -> bool:
    """True when a Teams id cannot be joined without the caller's full meeting link.

    That is a THREAD id (see ``_TEAMS_THREAD_ID``): the tenant that makes it joinable lives in the
    link's ``context``, which the id does not carry and nothing here can reconstruct.
    """
    return bool(_TEAMS_THREAD_ID.match(native_meeting_id or ""))

#: Teams web-client host SUFFIXES a constructed URL may be built on — the same set the join
#: layer recognizes as "this page IS Teams" (``join/src/msteams/auth-redirect.ts``
#: ``TEAMS_HOST_SUFFIXES``): world-wide, personal, the GCC-High/DoD clouds, and the
#: cloud.microsoft rename. A host is accepted when it equals a suffix or is a subdomain of one.
#:
#: The caller names the host through the api.v1 ``teams_base_host`` field (the MCP link parser
#: fills it from the link it parsed) and the bot's browser then navigates it — so this is an
#: ALLOWLIST, not a passthrough. An arbitrary host here is the same SSRF surface
#: ``_validate_meeting_url`` guards on the URL path, and it would also aim an anonymous join at a
#: look-alike page. ``teams.microsoft.com`` is the default when the caller names nothing.
_TEAMS_HOST_SUFFIXES = TEAMS_HOST_SUFFIXES
_TEAMS_DEFAULT_HOST = "teams.microsoft.com"


def resolve_teams_base_host(teams_base_host: Optional[str]) -> Optional[str]:
    """The Teams host to build a constructed URL on, or ``None`` when the caller named a host
    that is not a Teams web client (the caller's error — the router turns it into a 422).

    Absent/blank resolves to the world-wide default, so every existing caller keeps today's host.
    """
    host = (teams_base_host or "").strip().lower().rstrip("/")
    if not host:
        return _TEAMS_DEFAULT_HOST
    if any(host == suffix or host.endswith(f".{suffix}") for suffix in _TEAMS_HOST_SUFFIXES):
        return host
    return None


def _teams_url(native_meeting_id: str, teams_base_host: Optional[str]) -> str:
    """The join URL for a Teams id, chosen by the id's SHAPE (see ``_TEAMS_SHORT_ID`` above).

    An id matching neither shape keeps the classic ``/l/meetup-join/`` path: that is what every
    such id resolved to before this rule existed, and shape does not predict joinability here
    (a bare-numeric id outside the 10–16 range has transcribed real meetings), so an unrecognized
    id is left on its established path rather than rerouted on a guess.
    """
    host = resolve_teams_base_host(teams_base_host) or _TEAMS_DEFAULT_HOST
    if _TEAMS_SHORT_ID.match(native_meeting_id):
        return f"https://{host}/meet/{native_meeting_id}"
    return f"https://{host}/l/meetup-join/{native_meeting_id}"


async def _fetch_bot_context(user_id: int) -> dict:
    """The whole per-user spawn context from admin-api (``/internal/users/{id}/bot-context``).

    Best-effort BY CONTRACT — identity unreachable / non-200 / unset ADMIN_API_URL returns ``{}``
    and every caller below degrades to its own default. A lookup failure must NEVER block a spawn;
    that property is why this is one call whose result is read by two resolvers rather than two
    calls that can each fail differently.
    """
    admin_api_url = (os.getenv("ADMIN_API_URL") or "").rstrip("/")
    internal_secret = os.getenv("INTERNAL_API_SECRET") or ""
    if not (admin_api_url and internal_secret):
        return {}
    try:
        import httpx

        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(
                f"{admin_api_url}/internal/users/{user_id}/bot-context",
                headers={"X-Internal-Secret": internal_secret},
            )
        if r.status_code != 200:
            return {}
        body = r.json()
        return body if isinstance(body, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _transcription_from_context(ctx: dict) -> dict:
    """The Settings-configured transcription backend out of a bot-context body: admin-api resolves
    user pref > platform setting into ``{"transcription": {url, token, provider}}``. Absent →
    ``{}``, and the spawn keeps the process env (the pre-Settings behaviour). The token crosses ONLY
    that internal hop."""
    transcription = ctx.get("transcription")
    return transcription if isinstance(transcription, dict) else {}


def _capture_signal_from_context(ctx: dict) -> bool:
    """Whether this spawn tapes its raw captured-signal stream.

    admin-api resolves user > platform_settings > the deployment default and ALWAYS states the key
    as a real boolean, so that answer is final. Anything else means we could not read a decision:
    unreachable identity, an older admin-api that predates the field, or an unset ADMIN_API_URL.
    Those fall to the DEPLOYMENT's default (``VEXA_CAPTURE_SIGNAL_DEFAULT``): ON where it is unset,
    as on compose and Lite, because there prod meetings are the fixture source and an identity blip
    must not silently turn collection off; OFF where the operator set it so, as the Helm chart does,
    because there a blip must not silently turn it ON. A string is not an answer (contract drift).
    """
    from vexa_meeting_api.bots.spawn.env_flags import capture_signal_default

    answer = ctx.get("capture_signal")
    if isinstance(answer, bool):
        return answer
    return capture_signal_default()


def _bot_name_from_context(ctx: dict) -> Optional[str]:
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


def construct_meeting_url(
    platform: str,
    native_meeting_id: str,
    *,
    teams_base_host: Optional[str] = None,
) -> Optional[str]:
    """Best-effort meeting URL for ``(platform, native_id)`` (zoom needs more than the id →
    None; the caller may pass an explicit ``meeting_url`` instead).

    PASSCODE-FREE by contract. This is the URL that gets PERSISTED as
    ``data.constructed_meeting_url`` and read back on every ``MeetingResponse``, so a credential
    must never reach it. The passcode is applied separately, to the invocation URL alone
    (``apply_join_passcode``) — the split is what lets the bot receive a joinable address while
    ordinary meeting readback stays clean (#892 A4).
    """
    if platform == "teams":
        return _teams_url(native_meeting_id, teams_base_host)
    if platform == "telemost" and not _TELEMOST_ID.fullmatch(native_meeting_id):
        return None
    tmpl = _URL_TEMPLATES.get(platform)
    return tmpl.format(native_meeting_id=native_meeting_id) if tmpl else None


def apply_join_passcode(platform: str, url: Optional[str], passcode: Optional[str]) -> Optional[str]:
    """The URL the BOT navigates: ``url`` with the caller's separate ``passcode`` carried on it.

    Only Teams short links (``…/meet/<id>``) take a passcode through the URL — that is where Teams
    itself puts it (``?p=``), and a bare short id plus a separate passcode is otherwise not a
    complete address. Every other platform reaches its passcode a different way and is returned
    unchanged: zoom and jitsi type theirs into a page (``join/src/zoom/join.ts``,
    ``join/src/jitsi/password.ts``) off the invocation's own ``passcode`` field, and a Teams thread
    id's ``/l/meetup-join/`` deep link carries its credential in the URL the caller already holds.

    A ``p`` the URL already carries WINS — a caller who pasted a full link is holding the
    authoritative one, and a stale separate ``passcode`` must not overwrite it.
    """
    if platform != "teams" or not url or not passcode:
        return url
    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    if not re.match(r"^/meet/[^/]+/?$", parsed.path or ""):
        return url
    query = parse_qsl(parsed.query or "", keep_blank_values=True)
    if any(k == "p" and v for k, v in query):
        return url
    query.append(("p", passcode))
    return urlunparse(parsed._replace(query=urlencode(query)))


def _meeting_response(row: dict, *, sessions: Optional[list] = None) -> dict:
    """Shape a meeting row into an ``api.v1`` MeetingResponse-conforming dict (required:
    id, user_id, status, bot_container_id, start_time, end_time, created_at, updated_at).

    P3c — when ``sessions`` is supplied, the response also lists the meeting's ``session_uid``s
    (the N bots that ran against this meeting row). This rides in ``data.sessions`` (the api.v1
    ``data`` field is an open object — see the contract note in the bot_spawn README) so the
    SEALED ``MeetingResponse`` schema is honoured without an edit; a public typed ``sessions``
    field would need a ``vN+1`` (flagged).

    ``data`` goes through ``collector.projection.project_response_data`` — the ONE response-edge
    projection every other meeting-serving route already uses (``GET /meetings``,
    ``GET /meetings/{id}``, the transcript reads, the PATCH echo). This route was the one that did
    not, and the spawn it answers is the very request that WRITES the webhook signing secret onto
    the row three hundred lines below: ``POST /bots`` handed the caller's own
    ``data.webhook_secret`` straight back in clear (found in production through the MCP's
    ``request_meeting_bot`` result, 2026-09-05, fr_2261a6306224c6f8).

    ``viewer_is_owner=True`` because a spawn response is only ever served to the spawner — the row
    was created or reused under their ``user_id`` — so the v0.10 contract's ``webhook_url`` /
    ``webhook_events`` still ride back, exactly as they do on ``GET /meetings``. What goes is tier
    1: the signing secret, the share grants, the session userdata path, and anything else
    credential-SHAPED, which is dropped on name shape before anyone has thought to name it."""
    from vexa_meeting_api.meeting.record.projection import project_response_data

    data = project_response_data(row.get("data"), viewer_is_owner=True)
    if sessions is not None:
        data["sessions"] = list(sessions)
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "platform": row.get("platform"),
        "native_meeting_id": row.get("native_meeting_id") or row.get("platform_specific_id"),
        "constructed_meeting_url": data.get("constructed_meeting_url"),
        "status": row.get("status", "requested"),
        "bot_container_id": row.get("bot_container_id"),
        "start_time": row.get("start_time"),
        "end_time": row.get("end_time"),
        "completion_reason": data.get("completion_reason"),
        "failure_stage": data.get("failure_stage"),
        "data": data,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _stopped_spawn_detail(meeting_id: Any) -> str:
    """The 409 a spawn fenced by a racing stop answers with. Outward-facing: it says the stop won
    and names the one action that works."""
    return (
        f"meeting {meeting_id} was stopped while the bot was being started, so no bot was "
        f"started — POST /bots again to start a new one"
    )


async def _stop_requested_on(repo: MeetingRepo, meeting_id: Any) -> bool:
    """This row's CURRENT user-stop flag, read fresh from the store.

    Deliberately not served from the row dict the spawn already holds: the whole point is to see a
    write that landed after it. Best-effort against a repo that predates ``get_meeting`` — an older
    ``MeetingRepo`` implementation simply keeps the pre-fence behaviour, backstopped by the
    post-spawn interlock, rather than raising AttributeError through a spawn."""
    getter = getattr(repo, "get_meeting", None)
    if getter is None:
        return False
    try:
        row = await getter(meeting_id)
    except Exception:  # noqa: BLE001 — a read failure must never fail a spawn; the interlock backstops
        return False
    return bool(((row or {}).get("data") or {}).get("stop_requested"))


async def _terminalize_as_stopped(
    repo: MeetingRepo, meeting_id: Any, status: Optional[str], *,
    fenced_before_spawn: bool = False,
) -> None:
    """Land a stop-fenced row on its truthful terminal: ``failed`` / ``stopped``.

    ``failed`` and not ``completed`` because the bot never reached the meeting, and ``completed`` is
    reachable only from ACTIVE — writing it here would launder a never-admitted bot into a served
    visit, which is precisely #807. The reason is the user's (``stopped``), so
    ``lifecycle.occurrence`` reads the row as USER_STOPPED and the calendar never re-dispatches the
    occurrence. Best-effort: the reconcile sweep is the backstop, and a failure here must not mask
    the 409 the caller is about to receive."""
    try:
        await repo.fail_meeting(
            meeting_id=meeting_id,
            reason=(
                "stopped by the user before the bot workload was created"
                if fenced_before_spawn
                else "stopped by the user while the bot workload was being created"
            ),
            failure_stage=status if status in ("requested", "joining", "awaiting_admission") else "requested",
            completion_reason="stopped",
            data={"stop_requested": True},
        )
    except Exception as e:  # noqa: BLE001 — reconcile backstops; never mask the stop verdict
        log_event("bot_spawn_stop_terminalize_failed", audience="system", level="error",
                  span="bots.create", meeting_id=str(meeting_id), fields={"error": str(e)})


VOICE_NOTE_PLATFORM = "voice_note"
CALL_PLATFORM = "vexa_call"


def _voice_note_limits() -> tuple[int, int]:
    """(cap, idle timeout) in seconds — read lazily: the voice_notes module imports this package."""
    from vexa_meeting_api.outputs.voice_notes import idle_timeout_sec, max_duration_sec

    return max_duration_sec(), idle_timeout_sec()


#: Keys of a start's ``data`` that belong to a launch, not to a request still waiting for one: the
#: admitted start writes its own.
_LAUNCH_KEYS = ("service_authority", "bot_hot", "bot_hot_used", "meet_respawn")


def _may_queue(*, queue_when_full: bool, admit_queued: Optional[dict], no_page: bool,
               key_id: Optional[int], bot_context: Any) -> bool:
    """Whether a start that finds no free seat waits in the admission queue instead of being refused:
    a new meeting from a person's own API key, with the queue on for the account."""
    return (queue_when_full and admit_queued is None and not no_page and key_id is not None
            and admission_queue.enabled(bot_context))


async def _enqueue(repo: MeetingRepo, *, user_id: int, platform: str, native_meeting_id: str,
                   meeting_data: dict, cap: Optional[int], replay: dict, claim: dict) -> dict:
    """Write the start as a ``queued`` row and answer it (bot_spawn/admission_queue.py)."""
    now = datetime.now(timezone.utc)
    data = {k: v for k, v in meeting_data.items() if k not in _LAUNCH_KEYS}
    data[admission_queue.INFO_KEY] = admission_queue.entry_info(now)
    data[admission_queue.REQUEST_KEY] = replay
    limit = admission_queue.max_queued_per_account()
    try:
        row = await repo.create_meeting_queued(
            user_id=user_id, platform=platform, native_meeting_id=native_meeting_id, data=data,
            max_queued=limit, **claim)
    except MaxBotsExceeded:
        log_event("bot_admission_queue_full", audience="user", level="warning", span="bots.create",
                  user_id=user_id, fields={"max_queued": limit})
        raise
    row.pop("ended_stale", None)
    log_event("bot_admission_queued", audience="user", span="bots.create", user_id=user_id,
              meeting_id=str(row["id"]), fields={"cap": cap})
    response = _meeting_response(row)
    response["data"][admission_queue.INFO_KEY] = await admission_queue.describe(repo, row, now)
    return response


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
    # Chat consent, checked by the router (``chat_consent_fields``): the notice the bot posts on
    # admission and the chat lines that make it leave. Only for a bot with a page.
    chat_notice: Optional[str] = None,
    chat_stop_words: Optional[list] = None,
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
    from vexa_meeting_api.bots.hot import ENV_VAR as BOT_HOT_ENV, default_hot_bots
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
    # A platform with a login of its own (PLATFORM_PROFILES) gets no signed-in browser profile.
    own_login = no_page or platform in PLATFORM_PROFILES
    # A platform with a bot service of its own (discord) joins a room, but opens no browser.
    no_browser = no_page or platform in NO_BROWSER_PLATFORMS
    if not may_use(platform, user_id):
        raise SharedLoginRefused(platform)
    if no_browser:
        recording_enabled = False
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
    hot_bots = default_hot_bots() if not no_browser else None
    hot = await hot_bots.launch(
        repo, user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
        workspace_id=workspace_id) if hot_bots is not None else None
    hot_record = hot[0].record() if hot is not None else None
    if hot_bots is not None:
        from vexa_meeting_api.machinery.infra import metrics as _metrics
        _metrics.hot_launch(platform, hot[0] if hot is not None else None)
    hot_used = hot_bots.to_remember(hot[0], user_id) if hot is not None else {}

    # 1b. Resolve the transcription backend and gate BEFORE any DB write (C1, reorder not
    #     duplicate): the old router gate refused pre-insert; resolving here keeps that property —
    #     a refused spawn must not leave an orphaned `requested` meeting row (whose retry after
    #     fixing config would then 409 on the dedup guard). STT creds the bot transcribes with —
    #     the process env is the bottom fallback; a configured backend from Settings (user pref >
    #     platform setting, resolved by admin-api's bot-context) overrides it per spawn. The
    #     resolved values flow down unchanged to the invocation build. Note: config.v1's `stt`
    #     capability tri-state still drives boot preflight + /health; the spawn path trusts THIS
    #     resolver instead (issue #502 C1) because Settings-configured STT is invisible to the
    #     env-only capability check.
    transcription_service_url = os.getenv("TRANSCRIPTION_SERVICE_URL") or None
    transcription_service_token = os.getenv("TRANSCRIPTION_SERVICE_TOKEN") or None
    transcription_model = os.getenv("TRANSCRIPTION_MODEL") or None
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
    configured = _transcription_from_context(bot_context)
    # O-TEL-1 fixture collection, resolved from the SAME best-effort lookup (one hop, two readers).
    # Default ON: only an explicit false from identity stops the tape.
    capture_signal_enabled = _capture_signal_from_context(bot_context)
    # THE NAME THIS PERSON'S BOT SHOWS UP AS — third reader of the same one hop. Precedence is
    # auto-join's, unchanged: an explicit name on THIS request, then this person's default from
    # identity, then the deployment's (applied at `build_invocation` below). An explicit name wins
    # without identity being consulted about it at all — the answer could not change anything.
    if not bot_name:
        bot_name = _bot_name_from_context(bot_context)
    # THE LANGUAGE THE BOT TRANSCRIBES IN — fourth reader of the same hop. Whole-setting precedence:
    # this request, then this person's default, then the deployment's, then auto. Every spawn path
    # reaches here (POST /bots from the API, the terminal, the MCP and an invite-by-email flow; the
    # calendar sweep calls this function directly), so none of them carries its own copy of the rule.
    try:
        user_language = tlang.user_tier(bot_context)
    except tlang.LanguageRefused as e:
        user_language = None
        log_event("bot_spawn_user_language_unreadable", audience="system", level="warning",
                  span="bots.create", user_id=user_id, fields={"reason": str(e)})
    history_language = None
    if meeting_language is None and user_language is None and tlang.history_tier_enabled():
        # THE PERSON'S OWN HISTORY (VEXA_LANGUAGE_HISTORY_TIER=on), when they set nothing: the languages their recent meetings were
        # spoken in. Best effort — a history that cannot be read leaves the tiers below.
        recent = getattr(repo, "recent_transcript_languages", None)
        if recent is not None:
            try:
                history_language = tlang.history_tier(await recent(user_id))
            except Exception as e:  # noqa: BLE001
                log_event("bot_spawn_language_history_unreadable", audience="system", level="warning",
                          span="bots.create", user_id=user_id, fields={"reason": type(e).__name__})
    transcription_language = tlang.resolve(meeting_language, user_language, tlang.deployment_tier(),
                                           history_language)
    transcription_provider: Optional[str] = "none" if not transcribe_enabled else None
    if configured.get("url"):
        transcription_service_url = configured["url"]
        # A configured backend's token replaces the env token even when empty — the env token
        # belongs to the ENV backend, never to a user-supplied endpoint. Same rule for the
        # model id: the env model names the ENV backend's served model, so a configured
        # backend carries its own (unset → the client's whisper-1 default).
        transcription_service_token = configured.get("token") or None
        transcription_model = configured.get("model") or None
        configured_provider = configured.get("provider")
        if transcribe_enabled and configured_provider in ("vexa", "customer"):
            transcription_provider = configured_provider
    elif transcribe_enabled and transcription_service_url:
        # The process-level backend is operated by this Vexa deployment. A Settings response,
        # however, is not inferred from its URL: mixed-version identity may return a customer URL
        # without provenance, and guessing there could turn an unknown service into a Vexa charge.
        transcription_provider = "vexa"
    if transcribe_enabled and not transcription_service_url:
        raise TranscriptionNotConfigured("not_configured")
    # 1b-ii. SET-but-MISCONFIGURED is the other half of the same gate (#511 C3): a URL/token that is
    #     present but rejected (or points at a 404) used to spawn a bot that joined, captured, and
    #     transcribed NOTHING. Refuse it here, with one fixed sentence, before the DB
    #     write. Three bounds keep the refusal honest:
    #       * CACHED verdicts only (boot preflight seeds them, /health refreshes them per ttl) — no
    #         probe I/O rides the spawn path;
    #       * CONFIG faults only — a `unreachable` verdict is the endpoint being down, and refusing
    #         on it would make every spawn fail for a minute whenever STT restarts. The bot's own
    #         client retries; a wrong URL never heals by itself. Only the latter is ours to refuse. A
    #         `redirected` one is shown on /health and refuses nothing: it can be a maintenance page;
    #       * the ENV backend only — the verdict describes that endpoint, so a Settings-configured
    #         backend (a different endpoint) must never be blocked by the env one's health.
    if transcribe_enabled and not configured.get("url"):
        verdict = cached_probe_verdict("stt", max_age_s=_STT_VERDICT_MAX_AGE_S)
        if verdict is not None and verdict.get("kind") in START_REFUSING_KINDS:
            log_event(
                "bot_spawn_stt_backend_unhealthy", audience="user", level="warning",
                span="bots.create", user_id=user_id,
                fields={"kind": verdict["kind"], "status": verdict.get("status")},
            )
            raise TranscriptionNotConfigured(verdict["kind"])

    # 1b-iii. A person's SAVED endpoint is judged by its own probe, never by the deployment's verdict
    #     (VEXA_CHECK_SAVED_STT). A config fault or an internal address refuses; `unreachable` never
    #     does. Kind and status only: the URL and token never reach the detail or the log.
    if transcribe_enabled and configured.get("provider") == "customer" and saved_stt_probe.enabled():
        saved = await saved_stt_probe.verdict(configured["url"], configured.get("token") or "")
        if saved["kind"] in saved_stt_probe.FAULT_KINDS:
            log_event(
                "bot_spawn_saved_stt_endpoint_unhealthy", audience="user", level="warning",
                span="bots.create", user_id=user_id,
                fields={"kind": saved["kind"], "status": saved["status"]},
            )
            raise SavedTranscriptionNotWorking(saved_stt_probe.reason(saved["kind"]), saved["status"])

    # 1c. Authenticated-bot mode (#724, deployment-scoped knob — Q1-A): when BOT_AUTHENTICATED is
    #     set, EVERY spawn carries the sealed invocation.v1 auth block, so the bot restores the
    #     deployment's provisioned browser session (`make login`) and joins signed-in. Config is
    #     gated loud BEFORE any DB write (the TranscriptionNotConfigured precedent) — a half-
    #     configured knob must never spawn a bot that silently joins anonymous. Env vocabulary
    #     matches the provisioning CLI: BOT_USERDATA_S3_PATH + BOT_S3_{ENDPOINT,BUCKET,ACCESS_KEY,
    #     SECRET_KEY} (the bots' READ-ONLY userdata pair — it rides the invocation env into the bot
    #     container, so it may read the session and nothing else; a bot's write-back goes through
    #     meeting-api's session_profile route). auth_session_config also refuses a pair that reuses
    #     either half of a storage root pair (MINIO_* / S3_*), before any row or bot exists.
    # A bot account replaces the deployment's session for THIS spawn: the deployment knob is not
    # consulted (its store is not where this bot's profile lives). A spawn with no page (a voice
    # note, a call) signs nothing in either way.
    bot_account_id: Optional[str] = None if own_login else ((bot_account or {}).get("id") or None)
    # The account's sign-in this bot starts from: its write-back is stored only while that is still the
    # account's (session_profile/router.py).
    bot_account_verified_at: Optional[str] = ((bot_account or {}).get("verified_at") or None) if bot_account_id else None
    auth_cfg = None if (own_login or bot_account_id is not None) else auth_session_config()
    authenticated = auth_cfg is not None or bot_account_id is not None
    auth_userdata_path: Optional[str] = (
        f"bot-account:{bot_account_id}" if bot_account_id else (auth_cfg.userdata_path if auth_cfg else None)
    )
    if respawn_of is not None and authenticated and bot_account_id is None:
        raise ValueError("a Meet respawn is anonymous or joins as a bot account")
    auth_s3: dict[str, Optional[str]] = {}
    if auth_cfg is not None:
        auth_s3 = {
            "s3_endpoint": auth_cfg.s3_endpoint,
            "s3_bucket": auth_cfg.s3_bucket,
            "s3_access_key": auth_cfg.s3_access_key,
            "s3_secret_key": auth_cfg.s3_secret_key,
        }

    # 2c. continue_meeting (P3c): reuse a TERMINAL prior meeting row if asked. The reused row keeps
    #     its id (so its transcripts/recordings survive); a fresh session is appended below. This read
    #     stays a plain query — the reused-row path reopens an existing terminal row (no NEW active row
    #     is inserted), so it is not part of the dedup/cap TOCTOU window.
    reused_row: Optional[dict] = None
    if continue_meeting and respawn_of is None and admit_queued is None:
        latest = await repo.find_latest(user_id, platform, native_meeting_id)
        latest_data = (latest or {}).get("data") or {}
        if ((latest_data.get("room_principal") or {}).get("principal")
                != (room_principal or {}).get("principal")):
            latest, latest_data = None, {}          # a room's row is not the payer's, nor theirs the room's
        deletion = latest_data.get("artifact_deletion") or {}
        recording_delete = any(
            r.get("deletion_pending") for r in (latest_data.get("recordings") or [])
            if isinstance(r, dict)
        )
        # A row whose artifacts are deleted, or being deleted, is not reusable: reopening it in place
        # would attach a new run to a record the owner has erased. Such a request falls through to the
        # fresh-insert path and gets a NEW row, which is what "deleted" has to mean.
        if (
            latest and latest.get("status") in _TERMINAL_STATUSES
            and not deletion and not recording_delete
        ):
            # F4 — a row the USER STOPPED is never reopened. `continue_meeting` reopens a terminal
            # row IN PLACE (clearing its terminal attribution) with none of the guarded-create path's
            # protections, so it was the one way back into a run the user had ended: it once
            # resurrected 90008 to `requested` with `stop_requested` still true, and the row
            # then read as a live meeting nobody had asked for. The 409 names the path that works —
            # a stopped meeting is finished, and a new run is a new POST /bots.
            if (latest.get("data") or {}).get("stop_requested"):
                log_event(
                    "bot_spawn_continue_refused_stopped", audience="user", level="warning",
                    span="bots.create", user_id=user_id, meeting_id=str(latest["id"]),
                )
                raise MeetingStopped(_stopped_reopen_detail(latest["id"]))
            reused_row = latest

    # 2+2b+3. Dedup + max-bots cap + INSERT, made ATOMIC (ROB1/ROB2). Replaces the old read-check-
    #     then-act sequence (find_active → count_active_bots → create_meeting), whose three separate
    #     transactions opened a TOCTOU window: under concurrent POST /bots, every coroutine passed the
    #     pre-checks before any inserted its `requested` row → over-provision past the cap / double-
    #     spawn one meeting. create_meeting_guarded does dedup + cap + insert in ONE transaction (the
    #     real adapter serializes per-user with a pg advisory lock + a unique partial index backstop;
    #     the fake has no await between the check and the insert). The continue_meeting (reused-
    #     terminal-row) path reopens an existing row and is unchanged.
    # 2d. Per-identity serialization (#725 C2): one stored session = one live bot. Refuse a
    #     second concurrent authenticated spawn against the same userdata path with a typed 409
    #     naming the conflicting meeting. Control-plane pre-check against the tracked active set
    #     (the issue's default); it runs just before the row insert, so the remaining window is a
    #     single request interleaving — the storage-side lock fork stays available if a multi-
    #     replica deployment ever witnesses it.
    # A company/own BOT ACCOUNT is not serialized (no per-account limit): one Google
    # account may sit in any number of meetings at once; only the deployment-wide BOT_AUTHENTICATED
    # profile keeps one live bot.
    if authenticated and auth_userdata_path and not auth_userdata_path.startswith("bot-account:"):
        conflict = await repo.find_active_by_userdata(auth_userdata_path)
        if conflict is not None and (reused_row is None or conflict["id"] != reused_row["id"]):
            log_event(
                "bot_spawn_auth_session_busy", audience="user", level="warning",
                span="bots.create", user_id=user_id,
                fields={"conflicting_meeting_id": conflict["id"]},
            )
            raise AuthSessionBusy(conflict["id"], auth_userdata_path)

    # The service identity exists before any meeting row or workload. It is a
    # per-run identity (not the database row id): continued runs reuse a
    # meeting row but remain distinct delivered services and distinct billing
    # settlements. The admitted decision is frozen into meeting.data and
    # therefore travels with the terminal meeting projection.
    connection_id = str(uuid.uuid4())
    service_identity = f"meeting-session:{connection_id}"
    active_concurrency = await repo.count_active_bots(
        user_id=user_id,
        exclude_meeting_id=(
            reused_row["id"] if reused_row is not None
            else respawn_of["id"] if respawn_of is not None else None
        ),
    )
    if transcription_provider is None and authority.configured:
        raise ServiceAuthorityUnavailable(
            "configured service authority requires resolved service provenance"
        )
    authority_request = ServiceAuthorityRequest.admit(
        user_id=user_id,
        request_id=f"{service_identity}:admit",
        service_identity=service_identity,
        transcription_provider=transcription_provider or "none",
        active_concurrency=active_concurrency,
    )
    authority_decision = await authority.decide(authority_request)
    # The deciding service may refuse a start only because the account already runs as many bots as
    # it allows. That is the queue's case too: a new meeting that may queue waits, and a queued start
    # asked again stays queued (until its max wait) while the answer is the same.
    authority_full = False
    if (
        authority_decision.enforced
        and not authority_decision.allow
    ):
        full = (authority_decision.reason == admission_queue.AUTHORITY_FULL_REASON
                and respawn_of is None and reused_row is None)
        if full and admit_queued is not None:
            raise MaxBotsExceeded(user_id, max_concurrent)
        if full and _may_queue(queue_when_full=queue_when_full, admit_queued=admit_queued,
                               no_page=no_page, key_id=key_id, bot_context=bot_context):
            authority_full = True
        else:
            raise ServiceAuthorityDenied(
                authority_decision.reason,
                authority_decision.decision_id,
                message=authority_decision.message,
                action_url=authority_decision.action_url,
            )
    authority_record = {
        **authority_decision.to_record(),
        "mode": authority.mode,
        "service_mode": "bot",
        "transcription_provider": authority_request.transcription_provider,
        "lifecycle_contract_version":
            authority_request.lifecycle_contract_version,
        "last_boundary_at": None,
        "last_decision_id": authority_decision.decision_id,
        "teardown_confirmed": False,
    }
    # Frozen at admission and never overwritten by a continuation (continuations merge
    # `to_record()`, which does not carry it): the terminal system webhook reports the treatment
    # this run was ADMITTED under, which is what the meeting is rated by.
    if authority_decision.billing_treatment is not None:
        authority_record["billing_treatment"] = authority_decision.billing_treatment

    # The Meet respawn block a qualifying first spawn starts with (lifecycle/meet_respawn.py).
    respawn_block = (
        meet_respawn.initial_block({
            "bot_name": bot_name, "language": language, "allowed_languages": allowed_languages,
            "task": task, "transcription_tier": transcription_tier, "automatic_leave": automatic_leave,
            "chat_notice": chat_notice, "chat_stop_words": chat_stop_words,
        }, rule=(bot_context or {}).get(meet_respawn.POLICY_KEY), account_choice=bot_account_choice)
        if respawn_of is None and not no_page and meet_respawn.qualifies(
            platform, authenticated, hot_record)
        else None
    )
    if respawn_of is not None:
        # The meeting already exists and is already counted: only this run's admission is new.
        # A signed-in pod records its account on the row, as a first spawn does: the busy check,
        # the signed-out hook and the room memory read it there.
        await repo.merge_meeting_data(respawn_of["id"], {
            "service_authority": authority_record,
            **({"auth_userdata_path": auth_userdata_path, "bot_account_id": bot_account_id,
                "bot_account_verified_at": bot_account_verified_at}
               if bot_account_id else {}),
            # the new pod's own choice and report; None clears the refused pod's
            **({"bot_hot": hot_record, "bot_hot_ran": None}
               if hot_record is not None or "bot_hot" in (respawn_of.get("data") or {}) else {}),
            **hot_used,
        })
        row = respawn_of
    elif reused_row is not None:
        # continue_meeting reopens an EXISTING terminal row. The continued run is an active bot, so
        # reopen_meeting counts the cap under the per-user lock, as create_meeting_guarded does.
        reopen_patch: dict[str, Any] = {
            "transcription_language": transcription_language,
            "transcribe_enabled": transcribe_enabled,
            "recording_enabled": recording_enabled,
            "transcription_provider": transcription_provider,
            "service_authority": authority_record,
        }
        # A continued run in authenticated mode is an authenticated run: it carries the identity key
        # the per-identity serialization and the session write-back both match on.
        if authenticated and auth_userdata_path:
            reopen_patch["auth_userdata_path"] = auth_userdata_path
        elif str((reused_row.get("data") or {}).get("auth_userdata_path") or "").startswith("bot-account:"):
            # A guest run on a row a bot account last used must not keep holding that account.
            reopen_patch["auth_userdata_path"] = None
        # The account this run joins as; None clears a prior run's, so a continued guest run is not
        # mistaken for an account's bot by the restore, the write-back or the signed-out hook.
        reopen_patch["bot_account_id"] = bot_account_id
        # This run's voice, not a prior run's: None clears it, so a continued unarmed bot is not
        # taken for one that can speak.
        reopen_patch["voice_agent_enabled"] = True if voice_agent_enabled else None
        reopen_patch["bot_account_verified_at"] = bot_account_verified_at
        # A continued run starts its own respawn budget. A run with none (signed-in) closes the prior
        # run's block but KEEPS its attempts: they are the room's memory.
        prior_block = (reused_row.get("data") or {}).get(meet_respawn.KEY)
        if respawn_block is not None:
            reopen_patch[meet_respawn.KEY] = respawn_block
        elif isinstance(prior_block, dict):
            closed = {k: v for k, v in prior_block.items() if k != "next_at"}
            reopen_patch[meet_respawn.KEY] = {**closed, "state": meet_respawn.EXHAUSTED}
        # This run's hot choice; None clears a prior run's, and its report.
        reopen_patch["bot_hot"] = hot_record
        reopen_patch["bot_hot_ran"] = None
        reopen_patch.update(hot_used)
        # This run's voice, not a prior run's: None clears it, so a continued unarmed bot is not
        # taken for one that can speak.
        reopen_patch["voice_agent_enabled"] = True if voice_agent_enabled else None
        try:
            row = await repo.reopen_meeting(
                meeting_id=reused_row["id"], user_id=user_id, max_concurrent=max_concurrent,
                data_patch=reopen_patch, session_uid=connection_id,
            )
        except MaxBotsExceeded:
            log_event(
                "bot_spawn_max_bots_exceeded", audience="user", level="warning",
                span="bots.create", user_id=user_id,
                fields={"cap": max_concurrent},
            )
            raise
    else:
        meeting_data: dict[str, Any] = {}
        if constructed_url:
            meeting_data["constructed_meeting_url"] = constructed_url
        meeting_data["transcribe_enabled"] = transcribe_enabled
        meeting_data["recording_enabled"] = recording_enabled
        # The setting the bot runs with, and which tier chose it. meeting-api is its one writer:
        # here, and on every accepted live change (lifecycle/reconfigure_router.py).
        meeting_data["transcription_language"] = transcription_language
        if is_call:
            meeting_data["call"] = dict(call_data)
        if is_voice_note:
            meeting_data["voice_note"] = {"max_duration_sec": voice_note_cap}
        if transcription_provider is not None:
            meeting_data["transcription_provider"] = transcription_provider
        meeting_data["service_authority"] = authority_record
        # The workspace bind (see the parameter's note). Same key, same shape and same readers as the
        # one `bind_workspace` writes after the fact — this only writes it EARLY, so the meeting is
        # the workspace's from its first row rather than from whenever someone remembered to bind it.
        if workspace_id:
            meeting_data["workspace_id"] = workspace_id
        # The speak route's consent gate reads this (lifecycle/speak_router.py): written only when
        # the bot was armed, so an unarmed row carries no field at all.
        if voice_agent_enabled:
            meeting_data["voice_agent_enabled"] = True
        if room_principal:
            meeting_data["room_principal"] = {k: str(room_principal.get(k) or "")
                                              for k in ("principal", "principal_workspace")}
        # The serialization key for authenticated spawns — find_active_by_userdata matches on it.
        if authenticated and auth_userdata_path:
            meeting_data["auth_userdata_path"] = auth_userdata_path
        if bot_account_id:
            meeting_data["bot_account_id"] = bot_account_id
            meeting_data["bot_account_verified_at"] = bot_account_verified_at
        if respawn_block is not None:
            meeting_data[meet_respawn.KEY] = respawn_block
        # WHICH VARIANT this launch is (bot_hot); the bot adds what it ran (data.bot_hot_ran).
        if hot_record is not None:
            meeting_data["bot_hot"] = hot_record
            meeting_data.update(hot_used)
        # Per-user webhook config carried on the meeting (delivered by the lifecycle callback).
        # Stripped from any outbound meeting projection (webhooks.delivery._INTERNAL_DATA_KEYS). At
        # the API response edge the treatment splits (collector.projection): `webhook_secret` is
        # never served to anyone (SENSITIVE_OMIT_KEYS); `webhook_url`/`webhook_events` are served to
        # the OWNER — the v0.10 REST contract reads them back off the meeting row — and stripped for
        # a share/workspace reader (OWNER_ONLY_KEYS).
        if webhook_url:
            meeting_data["webhook_url"] = webhook_url
            if webhook_secret:
                meeting_data["webhook_secret"] = webhook_secret
            if webhook_events:
                meeting_data["webhook_events"] = webhook_events
        claim = {} if for_plan else claim_window(
            (automatic_leave or {}).get("waitingRoomTimeout"), lobby_budget_ms())
        try:
            if authority_full:
                # Refused by the deciding service for concurrency alone: queued like a start over
                # this service's own ceiling, below.
                raise MaxBotsExceeded(user_id, max_concurrent)
            if admit_queued is not None:
                entry = (admit_queued.get("data") or {}).get(admission_queue.INFO_KEY) or {}
                row = await repo.admit_queued(
                    meeting_id=admit_queued["id"],
                    user_id=user_id,
                    max_concurrent=max_concurrent,
                    data_patch={
                        **meeting_data,
                        admission_queue.REQUEST_KEY: None,
                        admission_queue.INFO_KEY: {
                            **entry, "admitted_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")},
                    },
                    session_uid=connection_id,
                )
            else:
                row = await repo.create_meeting_guarded(
                    user_id=user_id,
                    platform=platform,
                    native_meeting_id=native_meeting_id,
                    data=meeting_data,
                    max_concurrent=max_concurrent,
                    session_uid=connection_id,
                    **claim,
                )
        except MaxBotsExceeded:
            if _may_queue(queue_when_full=queue_when_full, admit_queued=admit_queued,
                          no_page=no_page, key_id=key_id, bot_context=bot_context):
                return await _enqueue(
                    repo, user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
                    meeting_data=meeting_data, cap=max_concurrent, claim=claim,
                    replay=admission_queue.replay_of({
                        "bot_name": bot_name, "passcode": passcode, "meeting_url": meeting_url,
                        "teams_base_host": teams_base_host, "language": language,
                        "allowed_languages": allowed_languages, "task": task,
                        "transcription_tier": transcription_tier,
                        "recording_enabled": recording_enabled,
                        "transcribe_enabled": transcribe_enabled,
                        "automatic_leave": automatic_leave,
                        "voice_agent_enabled": voice_agent_enabled or None,
                        "bot_account_choice": bot_account_choice, "key_id": key_id,
                        "chat_notice": chat_notice, "chat_stop_words": chat_stop_words,
                    }),
                )
            log_event(
                "bot_spawn_max_bots_exceeded", audience="user", level="warning",
                span="bots.create", user_id=user_id,
                fields={"cap": max_concurrent},
            )
            raise
    meeting_id = row["id"]
    from vexa_meeting_api.bots.lifecycle.stop.router import spawn_delete_left

    if ended := row.pop("ended_stale", None):
        log_event(
            "bot_spawn_ended_stale_rows", audience="user", span="bots.create", user_id=user_id,
            meeting_id=str(meeting_id), fields={"ended": [r["id"] for r in ended]},
        )
        spawn_delete_left(repo, runtime, {
            r["id"]: r["data"][WORKLOAD_LEFT] for r in ended if WORKLOAD_LEFT in r["data"]})
    if hot_used:
        hot_bots.remembered(hot[0], user_id)

    # 3b. Fresh-meeting stream hygiene (see the param doc): a brand-new row must start on an EMPTY
    # transcript stream. Row ids are monotonic, so tc:meeting:{id} normally doesn't exist yet — but if
    # the DB id sequence is ever reset/restored without flushing redis, a NEW meeting can be minted on a
    # row id whose OLD stream still holds a prior generation's session_end, and the terminal shows
    # "Meeting ended" before the first word. Purge on the FRESH insert only (reused_row is None);
    # continue_meeting KEEPS the reused row's stream for continuity. Best-effort — a purge failure must
    # never block the spawn (the collector is the stream's writer and appends after this).
    if reused_row is None and respawn_of is None and transcript_stream_purge is not None:
        try:
            await transcript_stream_purge(meeting_id)
        except Exception as _e:  # noqa: BLE001 — best-effort; never fail the spawn on a purge error
            log_event(
                "bot_spawn_stream_purge_failed", audience="system", level="warning",
                span="bots.create", user_id=user_id,
                fields={"meeting_id": meeting_id, "error": str(_e)},
            )

    # 4. MeetingToken + invocation. connection_id IS the session_uid (parent's connectionId).
    redis_url = redis_url or os.getenv("REDIS_URL", "redis://redis:6379/0")
    meeting_api_url = meeting_api_url or os.getenv("MEETING_API_URL", "http://meeting-api:8080")
    if redis_grant is not None:
        # The bot connects to Redis as this session's own user — never with the service connection.
        # A user that cannot be defined fails the spawn (the fallback would be the service credential).
        try:
            redis_url = await redis_grant(connection_id, meeting_id)
        except Exception as e:  # noqa: BLE001
            failed = SpawnFailed(kind=runtime_fault.CREDENTIAL,
                                 reference=f"mtg-{meeting_id}-{connection_id[:8]}")
            reason = str(failed)
            try:
                await repo.fail_meeting(meeting_id=meeting_id, reason=reason, failure_stage="requested")
            except Exception:  # noqa: BLE001 — failing the row is best-effort; never mask the cause
                pass
            log_event("bot_spawn_failed", audience="system", level="error", span="bots.create",
                      user_id=user_id, meeting_id=str(meeting_id),
                      fields={"reason": reason, "error": type(e).__name__})
            raise failed from e
    # STT creds were resolved and gated at step 1b (before the meeting-row write); the resolved
    # transcription_service_url/token/model flow into the invocation below. Without either the bot
    # joins + captures but cannot transcribe — None-safe: omitted from the invocation when unset
    # (transcribe still gated by transcribe_enabled, which step 1b refuses when unresolvable).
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
        language=transcription_language["language"],
        allowed_languages=transcription_language["allowed_languages"],
        task=task,
        transcription_tier=transcription_tier,
        redis_url=redis_url,
        meeting_api_callback_url=f"{meeting_api_url}/bots/internal/callback/lifecycle",
        transcribe_enabled=transcribe_enabled,
        voice_agent_enabled=True if voice_agent_enabled else None,
        transcription_service_url=transcription_service_url,
        transcription_service_token=transcription_service_token,
        transcription_model=transcription_model,
        transcription_service_owner=("customer" if configured.get("url") and configured.get("provider") == "customer"
                                     else None),
        recording_enabled=recording_enabled,
        capture_modes=(["audio", "video"] if recording_enabled else None),
        # O-TEL-1: the tape is INDEPENDENT of recording_enabled — a meeting the user never asked to
        # record still yields a fixture. Both ride the same upload endpoint below.
        capture_signal_enabled=capture_signal_enabled,
        recording_upload_url=f"{meeting_api_url}/internal/recordings/upload",
        authenticated=True if authenticated else None,
        # A bot account's profile is not in the userdata store: no S3 path or key rides its invocation.
        userdata_s3_path=auth_userdata_path if bot_account_id is None else None,
        s3_endpoint=auth_s3.get("s3_endpoint"),
        s3_bucket=auth_s3.get("s3_bucket"),
        s3_access_key=auth_s3.get("s3_access_key"),
        s3_secret_key=auth_s3.get("s3_secret_key"),
        # session-profile.v1's write-back route on this meeting-api, for this session only. Sent only
        # in authenticated mode: an older bot refuses the field, and an anonymous bot has no session.
        session_writeback_url=(f"{meeting_api_url}/internal/browser-session/{connection_id}"
                               if authenticated else None),
        voice_note=({
            "audioStream": voice_note_stream(meeting_id),
            "maxDurationSec": voice_note_cap,
            "idleTimeoutSec": voice_note_idle,
            **({"speakerName": speaker_name} if speaker_name else {}),
        } if is_voice_note else None),
        call=call_invocation if is_call else None,
        # session-profile.v1's restore route: where a bot-account bot reads its profile before launch.
        session_restore_url=(f"{meeting_api_url}/internal/browser-session/{connection_id}"
                             if bot_account_id else None),
        # The operator's VEXA_MEETING_HOST_ALLOW entries: the internal meeting hosts the bot's
        # navigation guard may also reach. Sent only when the operator listed some (an older bot
        # refuses the field), and never for a bot with no page.
        meeting_host_allow=(allowance_entries() or None) if not no_page else None,
        chat_notice=None if no_browser else chat_notice,
        chat_stop_words=None if no_browser else chat_stop_words,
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
    if await _stop_requested_on(repo, meeting_id):
        await _terminalize_as_stopped(repo, meeting_id, row.get("status"), fenced_before_spawn=True)
        log_event("bot_spawn_fenced_by_stop", audience="user", level="warning",
                  span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                  fields={"phase": "before_workload_create"})
        raise MeetingStopped(_stopped_spawn_detail(meeting_id))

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
        extra_env=({BOT_HOT_ENV: hot[1]} if hot is not None and hot[1] else None),
        avoid_nodes=avoid_nodes,
        user_id=None if room_bot else user_id,
    )
    #    The workload's id is on the row BEFORE the workload exists: a stop and the sweeps ask the runtime
    #    about the workload the row names. A write that fails starts nothing.
    workload_id = spec["workloadId"]
    try:
        row = await repo.set_bot_container(meeting_id=meeting_id, bot_container_id=workload_id)
    except Exception as e:  # noqa: BLE001
        failed = SpawnFailed(kind=runtime_fault.NOT_WRITTEN, reference=workload_id)
        reason = str(failed)
        try:
            await repo.fail_meeting(meeting_id=meeting_id, reason=reason, failure_stage="requested")
        except Exception:  # noqa: BLE001 — failing the row is best-effort; never mask the cause
            pass
        log_event("bot_spawn_failed", audience="system", level="error", span="bots.create",
                  user_id=user_id, meeting_id=str(meeting_id),
                  fields={"reason": reason, "error": type(e).__name__})
        raise failed from e
    try:
        result = await runtime.create_workload(spec)
        # Defense in depth at the service/port seam (#718 C2): the adapter already refuses a dead
        # spawn (non-201, or a 201 whose body is state=stopped/destroyed), but the service must not
        # trust ANY port's optimism either — a returned non-live state is a spawn failure here too, so
        # no code path proceeds to a 201 over a workload that never came up.
        spawned_state = result.get("state")
        if spawned_state in ("stopped", "destroyed"):
            raise SpawnFailed(reference=spec["workloadId"])
    except QuotaExceeded:
        log_event(
            "bot_spawn_quota_exceeded", audience="user", level="warning",
            span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
        )
        try:
            await repo.set_bot_container(meeting_id=meeting_id, bot_container_id=None)   # refused: none exists
        except Exception:  # noqa: BLE001 — the sweep asks the runtime about it instead
            pass
        raise
    except SpawnFailed as e:
        # No workload came up. Mark the just-inserted meeting row `failed` with the reason so no
        # `requested` row lingers for the 5-minute reaper to flip reason-less (#718): the failure and
        # its cause are on the row NOW, and POST /bots answers 502 with the same reason. The row is
        # failed BY ID. ``str(e)`` is a fixed sentence. The runtime refuses in the same words when its own
        # call had no answer, so the workload is deleted all the same.
        reason = str(e)
        try:
            await repo.fail_meeting(meeting_id=meeting_id, reason=reason, failure_stage="requested",
                                    data=not_started(spec["workloadId"]))
            spawn_delete_left(repo, runtime, {meeting_id: spec["workloadId"]})
        except Exception as fail_err:  # noqa: BLE001 — failing the row is best-effort; never mask the spawn error
            log_event(
                "bot_spawn_fail_row_error", audience="system", level="error",
                span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                fields={"error": type(fail_err).__name__},
            )
        log_event(
            "bot_spawn_failed", audience="system", level="error",
            span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
            fields={"workload_id": spec["workloadId"], **runtime_fault.for_log(e)},
        )
        raise
    except Exception as e:  # noqa: BLE001 — no answer (timeout, dropped connection) is not a refusal
        # The kernel may still start the workload after we gave up, so keep the row, its session and the
        # workload id the spec named: a bot that comes up reports in and a stop can reach it.
        # One that the runtime reports as not started, before or after this, ends the row; one that is
        # never heard of is terminalized by the stale sweeps.
        log_event(
            "bot_spawn_outcome_unknown", audience="system", level="warning",
            span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
            fields={"workload_id": spec["workloadId"], **runtime_fault.for_log(e)},
        )
        result = {}
        try:
            heard = await repo.note_start(bot_container_id=spec["workloadId"], heard=NO_ANSWER)
        except Exception as note_err:  # noqa: BLE001 — the sweep ends the row later
            heard = None
            log_event("bot_spawn_note_failed", audience="system", level="warning", span="bots.create",
                      user_id=user_id, meeting_id=str(meeting_id), fields={"error": type(note_err).__name__})
        if heard is not None and heard["both"]:
            # The runtime's `start_failed` came before our timeout: a start that it refused.
            failed = SpawnFailed(reference=spec["workloadId"])
            reason = str(failed)
            try:
                await repo.fail_meeting(meeting_id=meeting_id, reason=reason, failure_stage="requested")
            except Exception:  # noqa: BLE001 — failing the row is best-effort; never mask the cause
                pass
            spawn_delete_left(repo, runtime, {meeting_id: spec["workloadId"]})
            log_event("bot_spawn_failed", audience="system", level="error", span="bots.create",
                      user_id=user_id, meeting_id=str(meeting_id), fields={"reason": reason, "error": type(e).__name__})
            raise failed from e

    # 7. A kernel that answers with an id of its own names it on the row. The workload is ALREADY running,
    #    so a failure here would orphan it — ROB3: tear the just-created workload DOWN (best-effort) and
    #    re-raise as SpawnFailed so the route maps it to 502 and no half-spawned state is left behind.
    workload_id = result.get("workloadId") or result.get("name") or spec["workloadId"]
    try:
        if workload_id != spec["workloadId"]:
            row = await repo.set_bot_container(meeting_id=meeting_id, bot_container_id=workload_id)
    except Exception as e:  # noqa: BLE001 — any post-spawn DB failure must trigger compensation
        try:
            await runtime.delete_workload(workload_id)
        except Exception as teardown_err:  # noqa: BLE001 — teardown is best-effort, never masks the cause
            log_event(
                "bot_spawn_orphan_teardown_failed", audience="system", level="error",
                span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                fields={"workload_id": workload_id, **runtime_fault.for_log(teardown_err)},
            )
        log_event(
            "bot_spawn_post_spawn_db_failed", audience="system", level="error",
            span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
            fields={"workload_id": workload_id, "error": type(e).__name__},
        )
        raise SpawnFailed(kind=runtime_fault.NOT_RECORDED, reference=workload_id) from e

    # THE INTERLOCK — the half of the fence that has no TOCTOU hole (F2).
    #
    # The pre-spawn fence above narrows the window; it cannot close it, because a DELETE can always
    # land between that read and `create_workload`. What closes it is the ORDER the two paths write
    # and read in, which is a plain flag-then-check interlock:
    #
    #     spawn:  write bot_container_id, create the workload  →  read stop_requested (here)
    #     stop:   write stop_requested   (committed)         →  read bot_container_id (stop_router)
    #
    # Each side PUBLISHES its own fact before READING the other's, so at least one of the two reads
    # must observe the other's write, whatever the interleaving — there is no schedule in which the
    # stop misses the container AND the spawn misses the flag. Either the stop tears the workload
    # down directly, or this does. (The hole on rev 193 was that neither half held: the stop read a
    # row snapshot taken BEFORE its own write, so it saw `bot_container_id=None`; and this check read
    # only STATUS, which a stop against a PRE-ACTIVE row deliberately does not change (#807) and
    # which a stop against a session-less row cannot change at all. Both sides looked, both missed.)
    raced = await repo.get_lifecycle_state_by_session(session_uid=connection_id)
    raced_status = (raced or {}).get("status")
    raced_stop = bool(((raced or {}).get("data") or {}).get("stop_requested"))
    if raced_stop or raced_status in ("stopping", "completed", "failed"):
        torn_down = True
        try:
            await runtime.delete_workload(workload_id)
            log_event("bot_spawn_raced_stop_torn_down", audience="system", level="warning",
                      span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"workload_id": workload_id, "raced_status": raced_status,
                              "stop_requested": raced_stop})
        except Exception as teardown_err:  # noqa: BLE001 — teardown is best-effort, never masks the spawn
            torn_down = isinstance(teardown_err, WorkloadUnknown)
            log_event("bot_spawn_raced_stop_teardown_failed", audience="system", level="error",
                      span="bots.create", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"workload_id": workload_id, **runtime_fault.for_log(teardown_err)})
        if raced_stop:
            # The run is over before it began, and the row must SAY SO now rather than sit
            # non-terminal until a reaper guesses. Truthfully: `failed` (the FSM's only legal
            # pre-active terminal) with the user's own reason. While its workload may still run, the row
            # keeps it, and the sweep deletes the one and ends the other.
            if torn_down:
                await _terminalize_as_stopped(repo, meeting_id, raced_status)
            raise MeetingStopped(_stopped_spawn_detail(meeting_id))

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
    return _meeting_response(row, sessions=sessions)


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
    data = row.get("data") or {}
    replay = data.get(admission_queue.REQUEST_KEY)
    if not isinstance(replay, dict):
        raise ValueError("the queued request has nothing to start from")
    user_id = row["user_id"]
    await admission_queue.check_key(
        api_keys if api_keys is not None else admission_queue.api_keys_from_env(),
        user_id, replay.get("key_id"))
    if data.get("workspace_id"):
        if workspace_roles is None:
            from vexa_meeting_api.bots.lifecycle.reconfigure import workspace_roles_from_env
            workspace_roles = workspace_roles_from_env()
        await admission_queue.check_workspace(workspace_roles, user_id, data.get("workspace_id"))
    bot_account = await _resolve_queued_account(
        repo, bot_accounts, user_id, row["platform"],
        row.get("native_meeting_id") or row.get("platform_specific_id"),
        replay.get("bot_account_choice"))
    try:
        return await request_bot(
            repo, runtime,
            user_id=row["user_id"],
            platform=row["platform"],
            native_meeting_id=row.get("native_meeting_id") or row.get("platform_specific_id"),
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
            voice_agent_enabled=replay.get("voice_agent_enabled") is True,
            chat_notice=replay.get("chat_notice"),
            chat_stop_words=replay.get("chat_stop_words"),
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


async def _resolve_queued_account(repo: MeetingRepo, bot_accounts: Any, user_id: int, platform: str,
                                  native_meeting_id: Optional[str], choice: Optional[str]) -> Optional[dict]:
    """The bot account a queued request joins as, resolved now as ``POST /bots`` resolves it: the
    same visibility, usability, platform and sign-in rules, the room's verdict and the per-account
    load. An account that may no longer be used fails the request."""
    if bot_accounts is None:
        if choice not in (None, "default", "none"):
            raise admission_queue.Refused("bot_account_unavailable")
        return None
    from vexa_meeting_api.bots.bot_accounts import BotAccountRefused
    from vexa_meeting_api.bots.spawn.room_memory import room_verdict

    room = (await room_verdict(repo, platform, native_meeting_id)
            if choice in (None, "default") else None)

    async def _load(account):
        return await repo.count_active_by_userdata(f"bot-account:{account['id']}")

    try:
        return await bot_accounts.resolve_for_spawn(user_id, platform, choice, room=room, load=_load)
    except BotAccountRefused as e:
        raise admission_queue.Refused("bot_account_unavailable") from e
