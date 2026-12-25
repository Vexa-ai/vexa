"""What each launch ran, kept on the meeting row and read back for the automatic stop of hot bots.

Both sides of the repository, Postgres and the stand-in, write a launch to an existing row with these.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from vexa_meeting_api.bots.hot import newer_used
from vexa_meeting_api.machinery.infra.logs import log_event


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
    given = (patch or {}).get("bot_hot_used")
    return {"bot_hot_used": newer_used(data.get("bot_hot_used"), given)} if given else {}


_HOT_BEFORE_CAP = 20

HOT_LAUNCHES_WINDOW = timedelta(days=30)      # how far back the automatic stop reads


def archive_hot_launch(data: dict, status: str) -> dict:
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


def claim_earlier_run(data: dict) -> dict:
    """A plan (``idle``/``scheduled``) a launch claims can hold a run that ended before PUT …/intent made it a plan again.
    Called by every claim of a plan, started or queued: that run is kept as ``reopen_meeting`` keeps it, and the launch that
    claims the row starts without its choice, its report or its ending, so what the bot reports next is of this launch."""
    archive_hot_launch(data, _run_status(data, "idle"))
    data.pop("bot_hot", None)
    data.pop("bot_hot_ran", None)
    archive_completion(data)
    return data


def _run_status(data: dict, status: str) -> str:
    """The status of the run on a row: a plan's (``idle``/``scheduled``) is how its run ended, if it ran."""
    if status not in ("idle", "scheduled"):
        return status
    last = (data.get("status_transition") or [None])[-1]
    return last["to"] if isinstance(last, dict) and last.get("to") in ("completed", "failed") else status


def mark_trail(data: dict) -> dict:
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


def archive_completion(data: dict) -> dict:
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
