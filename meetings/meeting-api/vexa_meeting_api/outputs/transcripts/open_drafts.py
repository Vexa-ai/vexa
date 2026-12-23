"""Which lines a speaker is still speaking, out of a meeting's segments in flight. A client replaces
that speaker's drafts with this set, so it must be complete."""
from __future__ import annotations

#: Slack, in seconds, when a finished row's window is compared with a draft's.
_COVER_EPS = 1e-3


def open_drafts(rows: dict, speaker: str) -> list:
    """``speaker``'s complete open-draft set in the live tail, in start order: non-empty, non-chat
    drafts of that slot (``""`` for unnamed) that no confirmed row of the same track covers."""
    confirmed = [r for r in rows.values() if r.get("completed")]
    out = [
        r for r in rows.values()
        if (r.get("speaker") or "") == speaker and is_open_draft(r) and not _covered(r, confirmed)
    ]
    return sorted(out, key=lambda r: float(r.get("start") or 0.0))


def is_open_draft(row: dict) -> bool:
    """A line still being spoken: not finished, not empty, not a chat line."""
    return (not row.get("completed")) and bool((row.get("text") or "").strip()) and row.get("source") != "chat"


def _same_track(a: dict, b: dict) -> bool:
    """The same speaker, by machine identity where both rows carry one, else by name."""
    if a.get("speaker_key") and b.get("speaker_key"):
        return a["speaker_key"] == b["speaker_key"]
    return (a.get("speaker") or "") == (b.get("speaker") or "")


def _covered(d: dict, confirmed: list) -> bool:
    """Whether a finished row of the same track spans the whole draft: one finished segment can
    replace several drafts."""
    try:
        ds, de = float(d["start"]), float(d["end"])
    except (KeyError, TypeError, ValueError):
        return False
    if de - ds <= _COVER_EPS:  # the in-progress (zero-length) window is never covered
        return False
    for c in confirmed:
        try:
            cs, ce = float(c["start"]), float(c["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if _same_track(c, d) and cs - _COVER_EPS <= ds and de <= ce + _COVER_EPS:
            return True
    return False


def is_csrc(row: dict) -> bool:
    """A Teams per-speaker row. That lane sends its own snapshot of the drafts."""
    return row.get("source") == "merged" and str(row.get("speaker_key") or "").startswith("csrc:")
