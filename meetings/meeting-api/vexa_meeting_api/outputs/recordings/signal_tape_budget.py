"""How much tape is kept, and for how long: a byte budget over all tapes, oldest evicted first, and set ages.

Every meeting is taped, so the bound is on what is kept, not on what is captured. The budget in bytes holds the
bill whatever the traffic. An age holds a promise to the people who were taped, so it takes a tape even when there
is room; a promoted tape has an age of its own. No age is set unless the operator sets one. The operator may also set
a number of days for which the budget takes no tape: then the store may grow past the budget, and the sweep says so.

Safe to run unattended, for four reasons. A tape of a meeting under a legal hold stays. A promoted
tape, while its mark is in force (``signal_tape_marks.py``), is never evicted for the budget: if promoted tapes alone exceed it the sweep stops and says so,
because that is a person's decision. A tape is evicted whole: half a tape is a broken one. A tape
younger than ``min_age_s`` is skipped, and so is one that is still sent in parts: an upload in progress is never half
deleted.
"""
from __future__ import annotations

import time
from functools import partial
from typing import Callable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.retention.hold import HeldStorage, HoldRefusal
from vexa_meeting_api.outputs.recordings.signal_tape_marks import read_mark
from vexa_meeting_api.outputs.recordings.signal_tape_withdrawal import OPEN_FOR_S, delete_withdrawn, give_up_open_tape
from vexa_meeting_api.outputs.recordings.signal_tapes import (
    SIGNAL_OPEN_MARKER, SIGNAL_OPEN_NO_REFUSAL_MARKER, SIGNAL_PROMOTED_MARKER, SIGNAL_ROOT_PREFIX, SIGNAL_WITHDRAWN_MARKER,
)
from vexa_meeting_api.outputs.recordings.ports import Storage

#: The deployment's storage bill, not a technical limit: the operator sets it with
#: ``SIGNAL_TAPE_BUDGET_BYTES``.
DEFAULT_BUDGET_BYTES = 50 * 1024 * 1024 * 1024
DEFAULT_MIN_AGE_S = 600.0
DAY_S = 86400.0
#: How long a withdrawn tape goes on refusing parts: longer than any bot stays in a meeting.
WITHDRAWN_FOR_S = 30 * DAY_S


async def sweep_signal_tapes(
    storage: Storage,
    *,
    deleting: Callable,
    budget_bytes: int = DEFAULT_BUDGET_BYTES,
    min_age_s: float = DEFAULT_MIN_AGE_S,
    max_age_days: Optional[int] = None,
    promoted_max_age_days: Optional[int] = None,
    keep_days: Optional[int] = None,
    now: Optional[float] = None,
    prefix: str = SIGNAL_ROOT_PREFIX,
) -> dict:
    """Run one sweep and return ``{tapes, bytes, evicted, evicted_bytes, held, over_budget}``. A tape
    past its age goes first, then the oldest ones until the rest fits. With nothing to delete, nothing is logged. A tape
    younger than ``keep_days`` is not taken for the budget. ``deleting(user_id, meeting_id)`` is the store's:
    each part is deleted inside it, and it refuses while a legal hold is in force."""
    now = time.time() if now is None else now
    tapes = group_tapes(await storage.list_detailed(prefix))
    await _give_up_open(storage, tapes, now=now)
    await _finish_withdrawals(storage, tapes, deleting=deleting, now=now)
    await _forget_ended_marks(storage, tapes, now=now)
    total = sum(t["bytes"] for t in tapes.values())
    aged = _past_their_age(tapes, now=now, min_age_s=min_age_s, days=max_age_days, promoted_days=promoted_max_age_days)
    if total <= budget_bytes and not aged:
        return _counters(tapes, total, evicted=0, evicted_bytes=0, held=0, budget_bytes=budget_bytes)

    evicted = evicted_bytes = held = 0
    overdue = {t["prefix"] for t in aged}
    others = [t for t in _evictable_oldest_first(
        tapes, now=now, min_age_s=min_age_s, keep_days=keep_days) if t["prefix"] not in overdue]
    for tape in [*aged, *others]:
        if total <= budget_bytes and tape["prefix"] not in overdue:
            break
        if not tape["promoted"] and await _marked_since(storage, tape, now=now):
            continue
        # Bytes are counted as freed only when every part went; the next sweep lists the truth.
        _, user_id, meeting_id, _ = tape["prefix"].split("/", 3)
        guarded = HeldStorage(storage, partial(deleting, int(user_id), int(meeting_id)))
        try:
            whole = await _evict(guarded, tape, now=now)
        except HoldRefusal:
            held += 1
            continue
        if whole:
            total -= tape["bytes"]
            evicted += 1
            evicted_bytes += tape["bytes"]

    _report(tapes, total, evicted=evicted, evicted_bytes=evicted_bytes, held=held, budget_bytes=budget_bytes)
    return _counters(tapes, total, evicted=evicted, evicted_bytes=evicted_bytes, held=held,
                     budget_bytes=budget_bytes)


def _tape_prefix(key: str) -> Optional[str]:
    """The owning tape prefix (``signal/{user}/{meeting}/{session}/``) for an object key.

    Returns ``None`` for anything that is not shaped like a tape object, which is how a stray key
    under ``signal/`` gets LEFT ALONE rather than swept up by a delete loop that assumed everything
    it listed was ours.
    """
    if not key.startswith(SIGNAL_ROOT_PREFIX):
        return None
    parts = key.split("/")
    # signal / user / meeting / session / <file>
    if len(parts) != 5 or not parts[4] or not (parts[1].isdigit() and parts[2].isdigit()):
        return None
    return "/".join(parts[:4]) + "/"


def _is_marker(key: str) -> bool:
    return key.rsplit("/", 1)[-1] == SIGNAL_PROMOTED_MARKER


def group_tapes(objects: list[dict]) -> dict[str, dict]:
    """Fold a flat object listing into one entry per tape.

    Each entry: ``{prefix, keys, bytes, newest, taped, promoted, withdrawn, open}``. ``taped`` is when its first part was stored, from
    which its age counts: promoting a tape later does not make it younger. ``newest`` (not oldest) drives eviction
    order — a tape's parts land within seconds of each other, and using the newest object means a
    marker written later never makes a tape look older than it is.
    """
    tapes: dict[str, dict] = {}
    for obj in objects:
        key = obj["key"]
        prefix = _tape_prefix(key)
        if prefix is None:
            continue
        tape = tapes.setdefault(prefix, {
            "prefix": prefix, "keys": [], "bytes": 0, "newest": 0.0, "taped": None, "promoted": False,
            "withdrawn": False, "open": False,
        })
        tape["keys"].append(key)
        tape["bytes"] += int(obj.get("size") or 0)
        tape["newest"] = max(tape["newest"], float(obj.get("last_modified") or 0.0))
        if _is_marker(key):
            tape["promoted"] = True
        elif obj.get("last_modified"):
            stored = float(obj["last_modified"])
            tape["taped"] = stored if tape["taped"] is None else min(tape["taped"], stored)
    return tapes


def _is_open(tape: dict) -> bool:
    return any(tape["prefix"] + marker in tape["keys"] for marker in (SIGNAL_OPEN_MARKER, SIGNAL_OPEN_NO_REFUSAL_MARKER))


async def _give_up_open(storage: Storage, tapes: dict[str, dict], *, now: float) -> None:
    """Settle the tapes whose bot has not been heard of for ``OPEN_FOR_S``. The others are left alone."""
    for tape in tapes.values():
        tape["open"] = _is_open(tape)
        if not tape["open"] or now - tape["newest"] < OPEN_FOR_S:
            continue
        try:
            await give_up_open_tape(storage, tape)
            tape["open"] = False
        except Exception as e:  # noqa: BLE001 — one unhappy object must not stall the sweep
            log_event("signal_tape_evict_failed", audience="operator", level="warning",
                      span="recordings.signal.janitor", fields={"key": tape["prefix"], "error": type(e).__name__})


async def _finish_withdrawals(storage: Storage, tapes: dict[str, dict], *, deleting: Callable, now: float) -> None:
    """Delete what is left of the tapes whose meeting said no, whatever their age. They are no tapes to the rest of
    the sweep, but for one that a legal hold or a fault keeps: its bytes still count, and it is tried again."""
    for prefix, tape in list(tapes.items()):
        marker = prefix + SIGNAL_WITHDRAWN_MARKER
        if marker not in tape["keys"]:
            continue
        tape["withdrawn"] = True
        try:
            if tape["keys"] != [marker]:
                await delete_withdrawn(storage, prefix, deleting=deleting)
            elif now - tape["newest"] >= WITHDRAWN_FOR_S:
                await storage.delete(marker)
        except HoldRefusal:
            continue
        except Exception as e:  # noqa: BLE001 — one unhappy object must not stall the sweep
            log_event("signal_tape_evict_failed", audience="operator", level="warning",
                      span="recordings.signal.janitor", fields={"key": prefix, "error": type(e).__name__})
            continue
        del tapes[prefix]


async def _forget_ended_marks(storage: Storage, tapes: dict[str, dict], *, now: float) -> None:
    """A tape whose mark is past its end is an ordinary one."""
    for tape in tapes.values():
        if tape["promoted"]:
            tape["promoted"] = (await read_mark(storage, tape["prefix"] + SIGNAL_PROMOTED_MARKER)).in_force(now)


async def _marked_since(storage: Storage, tape: dict, *, now: float) -> bool:
    """Whether somebody marked the tape after the sweep listed it. A store that does not say keeps the tape: the
    next sweep asks again."""
    key = tape["prefix"] + SIGNAL_PROMOTED_MARKER
    try:
        # Listed, not ``exists``: that one may answer a fault with "not there".
        return key in await storage.list(key) and (await read_mark(storage, key)).in_force(now)
    except Exception as e:  # noqa: BLE001 — see above
        log_event("signal_tape_mark_unread", audience="operator", level="warning", span="recordings.signal.janitor",
                  fields={"prefix": tape["prefix"], "error": type(e).__name__})
        return True


def _evictable_oldest_first(tapes: dict[str, dict], *, now: float, min_age_s: float,
                            keep_days: Optional[int]) -> list[dict]:
    """Tapes that may go: not promoted, old enough not to be mid-upload, and past the days every tape is kept. What
    is no more than a mark has no such day."""
    def may_go(tape: dict) -> bool:
        kept = keep_days is not None and tape["taped"] is not None and now - tape["taped"] < keep_days * DAY_S
        return not (tape["promoted"] or tape["withdrawn"] or tape["open"] or kept) and now - tape["newest"] >= min_age_s

    return sorted((t for t in tapes.values() if may_go(t)), key=lambda t: t["newest"])


def _past_their_age(tapes: dict[str, dict], *, now: float, min_age_s: float, days: Optional[int],
                    promoted_days: Optional[int]) -> list[dict]:
    """The tapes kept longer than the age set for their kind, oldest first. One whose store tells no time stays.
    A mark with no tape beside it is overdue at once."""
    def overdue(tape: dict) -> bool:
        if tape["withdrawn"] or tape["open"]:
            return False
        if all(_is_marker(key) for key in tape["keys"]):
            return now - tape["newest"] >= min_age_s
        limit = promoted_days if tape["promoted"] else days
        return (limit is not None and tape["taped"] is not None and now - tape["taped"] >= limit * DAY_S
                and now - tape["newest"] >= min_age_s)

    return sorted((t for t in tapes.values() if overdue(t)), key=lambda t: t["taped"] or 0.0)


async def _evict(storage: Storage, tape: dict, *, now: float) -> bool:
    """Delete every part of one tape. Logs ``signal_tape_evicted``, or ``signal_tape_evict_failed``
    for each part that would not go; one failing object does not stop the sweep. The promotion marker goes last, and
    only when the rest went: what is left is still a promoted tape, and is tried again. True when the whole tape is gone. ``HoldRefusal`` at the first part a legal hold keeps."""
    whole = True
    for key in sorted(tape["keys"], key=lambda k: (_is_marker(k), k)):
        if _is_marker(key) and not whole:
            break
        try:
            await storage.delete(key)
        except HoldRefusal:
            raise
        except Exception as e:  # noqa: BLE001 — one unhappy object must not stall the sweep
            whole = False
            log_event("signal_tape_evict_failed", audience="operator", level="warning",
                      span="recordings.signal.janitor", fields={"key": key, "error": str(e)})
    if whole:
        log_event("signal_tape_evicted", audience="operator", span="recordings.signal.janitor",
                  fields={"prefix": tape["prefix"], "bytes": tape["bytes"],
                          "parts": len(tape["keys"]), "age_s": round(now - tape["newest"], 1)})
    return whole


def _report(tapes: dict[str, dict], total: int, *, evicted: int, evicted_bytes: int, held: int,
            budget_bytes: int) -> None:
    """Log ``signal_tape_budget_swept``, or ``signal_tape_budget_unreclaimable`` when what is
    left over budget is all promoted, held or too young: raise the budget or un-promote."""
    if total > budget_bytes:
        promoted_bytes = sum(t["bytes"] for t in tapes.values() if t["promoted"])
        log_event("signal_tape_budget_unreclaimable", audience="operator", level="warning",
                  span="recordings.signal.janitor",
                  fields={"bytes": total, "budget_bytes": budget_bytes,
                          "promoted_bytes": promoted_bytes, "tapes": len(tapes), "held": held,
                          "hint": "every remaining tape is promoted, under a legal hold or too young to go "
                                  "(SIGNAL_TAPE_MIN_AGE_S, SIGNAL_TAPE_KEEP_DAYS) — "
                                  "raise SIGNAL_TAPE_BUDGET_BYTES, wait for the marks to reach their end dates, "
                                  "or remove marks that have no end date"})
        return
    log_event("signal_tape_budget_swept", audience="operator", span="recordings.signal.janitor",
              fields={"evicted": evicted, "evicted_bytes": evicted_bytes,
                      "bytes": total, "budget_bytes": budget_bytes, "tapes": len(tapes) - evicted,
                      "held": held})


def _counters(tapes: dict[str, dict], total: int, *, evicted: int, evicted_bytes: int, held: int,
              budget_bytes: int) -> dict:
    return {"tapes": len(tapes), "bytes": total, "evicted": evicted,
            "evicted_bytes": evicted_bytes, "held": held, "over_budget": total > budget_bytes}
