"""What an occurrence's earlier runs mean for planning it again: finished, or a retry that still has to wait."""
from __future__ import annotations

from typing import Any, Iterable, Optional

from vexa_meeting_api.bots.lifecycle import may_dispatch_again
from vexa_meeting_api.doors.outbound.stored_text import safe_text
from vexa_meeting_api.schedule.calendar_sync.occurrences import as_utc, parse_iso, same_occurrence
from vexa_meeting_api.schedule.calendar_sync.sources import auto_join_user_set, switched_off

TERMINAL = ("completed", "failed")


def is_over(row: dict) -> bool:
    """Is this terminal row's occurrence not to be planned again? The bot was there, or the user stopped it
    (``lifecycle.occurrence``) or had switched it off on this row: a new row would be armed by the
    calendar's default."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return not may_dispatch_again(row) or switched_off(data)


# What the auto-join sweep stamps about ONE occurrence: the refusal, the dispatch attempt, the backoff.
_ATTEMPT_KEYS = ("auto_join_error", "auto_join_last_attempt", "auto_join_next_retry")


def attempt_reset(data: dict, scheduled_at: Any) -> dict:
    """The ``update_planned_meeting`` patch that drops a row's auto-join attempt stamps when sync
    moves it to ANOTHER occurrence. A nudge inside ``OCCURRENCE_MATCH_S`` is the same occurrence and
    keeps them — the backoff is still owed. All three keys go, not only those in ``data``: the sweep
    may stamp the row between this tick's read and the store's locked write."""
    if same_occurrence(data.get("scheduled_at"), scheduled_at):
        return {}
    return dict.fromkeys(_ATTEMPT_KEYS)


def _is_of(row: dict, ev: dict) -> bool:
    """Is the row's date the event's occurrence? While a deployment changes over, at either of the
    occurrence's times (``also_at``)."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return any(same_occurrence(data.get("scheduled_at"), ev.get(key)) for key in ("scheduled_at", "also_at"))


def finished_row(rows: Iterable[dict], ev: dict) -> Optional[dict]:
    """The one of a UID's finished rows that FINISHED this event's occurrence, or ``None``.

    Finished means ``lifecycle.occurrence`` classed the row SERVED (the bot reached the room and the
    visit is over) or USER_STOPPED (the user said no). Either way the occurrence must not be
    recreated: the recreated row is what the auto-join sweep dispatches a SECOND bot on once the
    backoff elapses (90007 completed/stopped 22:28:31 → 90008 recreated 22:28:46 →
    bot dispatched 22:28:47, uninvited, into a meeting its owner had ended).

    An occurrence whose bot the user had switched off on its row is finished too, however the run ended.

    Deliberately NOT gated on ``auto_join_last_attempt`` the way ``spent_attempt`` is. The backoff
    needs positive evidence of a dispatch because it is a rate limit on retries; this is not a retry
    rule but an eligibility rule, and an occurrence the user botted BY HAND and then stopped is as
    finished as one the sweep dispatched.

    Occurrence-scoped (``OCCURRENCE_MATCH_S``), never UID-scoped: today's weekly standup being
    finished says nothing about next week's, which imports armed. A plan can end ahead of its time (the
    user cancels it), also while an earlier one is still to come, so every finished row counts.
    """
    return next((row for row in rows if _is_of(row, ev)), None)


def follows_a_finished(row: dict, ev: dict) -> bool:
    """Does the series' planned row follow the feed to the event's occurrence, which is FINISHED? Only where that
    sends no uninvited bot: the user switched the row off, or it is their own plan for this very occurrence (they
    planned it again, or set the bot to join on this row)."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    theirs = auto_join_user_set(data) or not data.get("calendar_managed")
    return switched_off(data) or (theirs and _is_of(row, ev))


def is_later(row: dict, ev: dict) -> bool:
    """Is the row the plan of a later date than the event's occurrence? When it is not, and that occurrence is the
    next one, the row is a second plan for it or of a date the series does not have."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    at = as_utc(parse_iso(data.get("scheduled_at")))
    return not _is_of(row, ev) and (at is None or at > as_utc(parse_iso(ev["scheduled_at"])))


def spent_attempt(row: dict, ev: dict) -> Optional[dict]:
    """The auto-join backoff a FAILED row leaves owed to a re-import of the SAME occurrence.

    ``None`` when nothing is owed. A ``failed`` row that carries ``auto_join_last_attempt`` is a row
    the auto-join sweep dispatched a bot for; if the bot then failed to join, the row went terminal
    and dropped out of both the sweep's predicate and this module's ``by_uid`` index — so the very
    next sync saw an unmatched UID and created a sibling, which was due on sight. The result was a
    fresh bot every sync interval until the grace window expired (live 2026-08-17:
    90003 failed 20:06:25 → 90004 created 20:06:35 → dispatched 20:06:42).

    The fix is to carry the attempt forward, not to suppress the import: the row still appears, the
    terminal still renders it, and it re-arms once the backoff the sweep owns has elapsed.

    Scoped to the OCCURRENCE, never to the UID: a weekly meeting whose bot failed today must still
    send one tomorrow. Same UID + a ``scheduled_at`` outside ``OCCURRENCE_MATCH_S`` is a different
    occurrence and owes nothing.
    """
    if not may_dispatch_again(row) or row.get("status") not in TERMINAL:
        return None
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    attempted_at = data.get("auto_join_last_attempt")
    if not isinstance(attempted_at, str) or not attempted_at:
        return None  # positive evidence only — a row nothing auto-dispatched owes no backoff
    if not same_occurrence(data.get("scheduled_at"), ev.get("scheduled_at")):
        return None
    error = safe_text(data.get("auto_join_error"))
    if not isinstance(error, str) or not error:
        # The sweep's spawn SUCCEEDED and the bot failed later, so no spawn-side error was ever
        # stamped. Say the true thing rather than nothing (P18) — this row is not firing yet, and
        # the terminal has to be able to tell the user why.
        error = (f"the previous auto-join for this occurrence ended '{row.get('status')}' "
                 f"(meeting {row.get('id')}) — waiting out the auto-join backoff before retrying")
    return {"auto_join_last_attempt": attempted_at, "auto_join_error": error}
