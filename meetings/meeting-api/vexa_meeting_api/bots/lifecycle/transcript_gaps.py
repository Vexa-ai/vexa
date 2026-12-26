"""Audio the bot captured and got no text for, as it reports it on its last event: audio never transcribed, and
stretches a voice was heard in that no text came of.

Kept on the meeting row at `data.transcript_gaps`, and left off every answer unless a
reader asks for it.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from vexa_meeting_api.machinery.infra.logs import log_event

MAX_TRANSCRIPT_GAPS = 500

# The only keys of a gap that are kept, so the field cannot carry arbitrary data into the row.
GAP_KEYS = ("start", "end", "absolute_start_time", "absolute_end_time", "speaker", "reason")

# The bot's reasons for a stretch that held a voice and got no text: answered with no text kept, its text cut
# as over silence, or too quiet for the bot to send. The service ran: such a gap is shown to a reader who asks,
# and nothing else is decided by it alone.
HEARD_WITHOUT_TEXT = frozenset({
    "voice heard, no text kept", "voice heard, its text cut as over silence", "voice heard, too quiet to send",
})


# Of those, the one whose audio the bot did not send at all.
TOO_QUIET = "voice heard, too quiet to send"


def heard_without_text(gap: Any) -> bool:
    """Whether a stored gap is a stretch a voice was heard in that got no text (`HEARD_WITHOUT_TEXT`)."""
    return isinstance(gap, dict) and gap.get("reason") in HEARD_WITHOUT_TEXT


def service_gaps(gaps: Any) -> List[Dict[str, Any]]:
    """The gaps that are audio the service did not transcribe: every gap but those a voice was heard in that got
    no text."""
    return [g for g in gaps if not heard_without_text(g)] if isinstance(gaps, list) else []


def sanitize_transcript_gaps(raw: Any) -> List[Dict[str, Any]]:
    """The well-formed gaps of a bot's report, at most `MAX_TRANSCRIPT_GAPS`, known keys only.

    A gap needs numeric `start < end`; anything else is dropped. Text values are cut at 300
    characters.
    """
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for g in raw:
        if len(out) >= MAX_TRANSCRIPT_GAPS:
            break
        if not isinstance(g, dict):
            continue
        start, end = g.get("start"), g.get("end")
        if isinstance(start, bool) or isinstance(end, bool):
            continue
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or not end > start:
            continue
        kept = {k: g[k] for k in GAP_KEYS if k in g and g[k] is not None}
        for k in ("absolute_start_time", "absolute_end_time", "speaker", "reason"):
            if k in kept:
                kept[k] = str(kept[k])[:300]
        out.append(kept)
    return out


def count_transcript_gaps(connection_id: Optional[str], gaps: List[Dict[str, Any]]) -> None:
    """Log `transcript_gaps_recorded` once per meeting that lost audio: count, seconds, reasons. Stretches a voice
    was heard in that got no text are not lost audio: they are counted apart, in `heard_count` and `heard_seconds`,
    and a meeting with only those logs `transcript_heard_without_text` at info level instead.
    Never raises: a counter must not break the terminal it counts."""
    try:
        heard = [g for g in gaps if heard_without_text(g)]
        lost = service_gaps(gaps)
        heard_fields = {"heard_count": len(heard), "heard_seconds": round(sum(float(g["end"]) - float(g["start"]) for g in heard), 3)}
        if not lost:
            if heard:
                log_event(
                    "transcript_heard_without_text", audience="system", level="info",
                    span="lifecycle.terminal", meeting_id=connection_id, fields=heard_fields,
                )
            return
        gaps = lost
        seconds = sum(float(g["end"]) - float(g["start"]) for g in gaps)
        reasons: Dict[str, int] = {}
        for g in gaps:
            key = str(g.get("reason") or "unspecified").split(" (", 1)[0][:80]
            reasons[key] = reasons.get(key, 0) + 1
        log_event(
            "transcript_gaps_recorded", audience="system", level="warning",
            span="lifecycle.terminal", meeting_id=connection_id,
            fields={"gap_count": len(gaps), "gap_seconds": round(seconds, 3), "reasons": reasons, **heard_fields},
        )
    except Exception:  # noqa: BLE001 — see above
        pass
