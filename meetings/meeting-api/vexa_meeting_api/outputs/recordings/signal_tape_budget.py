"""How much tape is kept: a byte budget over all tapes, oldest evicted first.

Every meeting is taped, so the bound is on what is kept, not on what is captured. A budget in
bytes holds whatever the traffic; an age limit would either delete tapes still needed or let the
bucket outgrow its bill.

Safe to run unattended, for three reasons. A promoted tape is never evicted: if promoted tapes
alone exceed the budget the sweep stops and says so, because that is a person's decision. A tape
is evicted whole: half a tape is a broken one. A tape younger than ``min_age_s`` is skipped, so
an upload in progress is never half deleted.
"""
from __future__ import annotations

import time
from typing import Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.signal_tapes import SIGNAL_PROMOTED_MARKER, SIGNAL_ROOT_PREFIX
from vexa_meeting_api.outputs.recordings.ports import Storage

#: The deployment's storage bill, not a technical limit: the operator sets it with
#: ``SIGNAL_TAPE_BUDGET_BYTES``.
DEFAULT_BUDGET_BYTES = 50 * 1024 * 1024 * 1024
DEFAULT_MIN_AGE_S = 600.0


async def sweep_signal_tapes(
    storage: Storage,
    *,
    budget_bytes: int = DEFAULT_BUDGET_BYTES,
    min_age_s: float = DEFAULT_MIN_AGE_S,
    now: Optional[float] = None,
    prefix: str = SIGNAL_ROOT_PREFIX,
) -> dict:
    """Run one sweep and return ``{tapes, bytes, evicted, evicted_bytes, over_budget}``. Under
    budget, nothing is deleted and nothing is logged."""
    now = time.time() if now is None else now
    tapes = group_tapes(await storage.list_detailed(prefix))
    total = sum(t["bytes"] for t in tapes.values())
    if total <= budget_bytes:
        return _counters(tapes, total, evicted=0, evicted_bytes=0, budget_bytes=budget_bytes)

    evicted = evicted_bytes = 0
    for tape in _evictable_oldest_first(tapes, now=now, min_age_s=min_age_s):
        if total <= budget_bytes:
            break
        # Bytes are counted as freed only when every part went; the next sweep lists the truth.
        if await _evict(storage, tape, now=now):
            total -= tape["bytes"]
            evicted += 1
            evicted_bytes += tape["bytes"]

    _report(tapes, total, evicted=evicted, evicted_bytes=evicted_bytes, budget_bytes=budget_bytes)
    return _counters(tapes, total, evicted=evicted, evicted_bytes=evicted_bytes,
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
    if len(parts) != 5 or not parts[4]:
        return None
    return "/".join(parts[:4]) + "/"


def group_tapes(objects: list[dict]) -> dict[str, dict]:
    """Fold a flat object listing into one entry per tape.

    Each entry: ``{prefix, keys, bytes, newest, promoted}``. ``newest`` (not oldest) drives eviction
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
            "prefix": prefix, "keys": [], "bytes": 0, "newest": 0.0, "promoted": False,
        })
        tape["keys"].append(key)
        tape["bytes"] += int(obj.get("size") or 0)
        tape["newest"] = max(tape["newest"], float(obj.get("last_modified") or 0.0))
        if key.rsplit("/", 1)[-1] == SIGNAL_PROMOTED_MARKER:
            tape["promoted"] = True
    return tapes


def _evictable_oldest_first(tapes: dict[str, dict], *, now: float, min_age_s: float) -> list[dict]:
    """Tapes that may go: not promoted, and old enough not to be mid-upload."""
    return sorted((t for t in tapes.values() if not t["promoted"] and (now - t["newest"]) >= min_age_s),
                  key=lambda t: t["newest"])


async def _evict(storage: Storage, tape: dict, *, now: float) -> bool:
    """Delete every part of one tape. Logs ``signal_tape_evicted``, or ``signal_tape_evict_failed``
    for each part that would not go; one failing object does not stop the sweep. True when the
    whole tape is gone."""
    whole = True
    for key in sorted(tape["keys"]):
        try:
            await storage.delete(key)
        except Exception as e:  # noqa: BLE001 — one unhappy object must not stall the sweep
            whole = False
            log_event("signal_tape_evict_failed", audience="operator", level="warning",
                      span="recordings.signal.janitor", fields={"key": key, "error": str(e)})
    if whole:
        log_event("signal_tape_evicted", audience="operator", span="recordings.signal.janitor",
                  fields={"prefix": tape["prefix"], "bytes": tape["bytes"],
                          "parts": len(tape["keys"]), "age_s": round(now - tape["newest"], 1)})
    return whole


def _report(tapes: dict[str, dict], total: int, *, evicted: int, evicted_bytes: int,
            budget_bytes: int) -> None:
    """Log ``signal_tape_budget_swept``, or ``signal_tape_budget_unreclaimable`` when what is
    left over budget is all promoted or too young: raise the budget or un-promote."""
    if total > budget_bytes:
        promoted_bytes = sum(t["bytes"] for t in tapes.values() if t["promoted"])
        log_event("signal_tape_budget_unreclaimable", audience="operator", level="warning",
                  span="recordings.signal.janitor",
                  fields={"bytes": total, "budget_bytes": budget_bytes,
                          "promoted_bytes": promoted_bytes, "tapes": len(tapes),
                          "hint": "every remaining tape is promoted or younger than min_age_s — "
                                  "raise SIGNAL_TAPE_BUDGET_BYTES or un-promote fixtures"})
        return
    log_event("signal_tape_budget_swept", audience="operator", span="recordings.signal.janitor",
              fields={"evicted": evicted, "evicted_bytes": evicted_bytes,
                      "bytes": total, "budget_bytes": budget_bytes, "tapes": len(tapes) - evicted})


def _counters(tapes: dict[str, dict], total: int, *, evicted: int, evicted_bytes: int,
              budget_bytes: int) -> dict:
    return {"tapes": len(tapes), "bytes": total, "evicted": evicted,
            "evicted_bytes": evicted_bytes, "over_budget": total > budget_bytes}
