"""Which stretches of a recording may have one person's voice. Pure functions; times are milliseconds from the
recording's first sample.

What is kept is only what a line of the transcript gives to somebody else by name, away from every moment the person
was speaking, or may have been. Everything else is silenced: nobody can say whose voice a stretch without a line has.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from vexa_meeting_api.outputs.recordings.deletion import _recording_prefix
from vexa_meeting_api.outputs.recordings.storage_keys import recording_stores
from vexa_meeting_api.outputs.transcripts import one_speaker
from vexa_meeting_api.outputs.transcripts.gaps import EPOCH_THRESHOLD_S, _epoch

#: Silenced on both sides of each of the person's times. A meeting page shows who speaks 0.2 to 1 s late, and the
#: bot's own naming looks for a name up to 3 s after the voice (DEFAULT_LAGS in bot/modules/mixed-pipeline/src/
#: naming/source-name-correlator.ts), so a time read off the page can be 3 s off.
MARGIN_MS = 3_000

#: The most by which a recording may be shorter than the time its bot was recording: one timeslice of the recorder
#: (15 s) and its upload. Past that something is missing from it, and a position in it is no moment of the meeting.
MAX_SHORTFALL_MS = 20_000

#: Formats whose sound can be decoded and written again with its times.
FORMATS = ("webm", "wav")


class ClockMismatch(Exception):
    """The recording's length does not fit the clock its transcript is timed by."""


def _dicts(value: Any) -> list:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def recording_refusal(recording: dict, store: str) -> Optional[str]:
    """Why this one recording cannot be cut by the transcript's times, or None. ``store``: the configured storage."""
    files = _dicts(recording.get("media_files"))
    if any(f.get("type") != "audio" for f in files):
        return "recording_has_video"
    if recording_stores(recording) - {store}:
        return "recording_in_another_store"
    if recording.get("status") != "completed" or not files:
        return "recording_unfinished"
    if recording.get("incomplete") or recording.get("gaps") or any(len(f.get("parts") or []) > 1 for f in files):
        return "recording_incomplete"
    if len(files) > 1 or files[0].get("format") not in FORMATS:
        return "recording_format"
    place = _recording_prefix(recording)
    if not place or not str(files[0].get("storage_path")).startswith(place):
        return "recording_place_unknown"
    if wall_ms(recording) is None:
        return "recording_clock_unknown"
    return None


def the_recording(data: dict, rows: Iterable[dict], store: str) -> "tuple[Optional[dict], Optional[str]]":
    """The meeting's one recording, and why it cannot be cut."""
    recordings = [r for r in _dicts(data.get("recordings")) if not r.get("deletion_pending")]
    if not recordings:
        return None, "no_recording"
    sessions = {r.get("session_uid") for r in rows if r.get("source") != "chat" and r.get("session_uid")}
    if len(recordings) > 1 or len(sessions) > 1:
        return None, "several_recordings"
    return recordings[0], recording_refusal(recordings[0], store)


def started_ms(recording: dict) -> Optional[float]:
    """When the first sample was heard, by the bot's clock, which also times the live transcript."""
    files = _dicts(recording.get("media_files"))
    return files[0].get("capture_started_at_ms") if files else None


def wall_ms(recording: dict) -> Optional[int]:
    """From the first sample to the arrival of the last chunk; None when either is not known."""
    started, ended = started_ms(recording), _epoch(recording.get("completed_at"))
    return int(ended * 1000 - started) if started and ended else None


def merged(spans: Iterable) -> list:
    out: list = []
    for start, end in sorted((s, e) for s, e in spans if e > s):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def without(spans: Iterable, taken: Iterable) -> list:
    """``spans`` less every part of ``taken``."""
    out, holes = [], merged(taken)
    for start, end in merged(spans):
        for a, b in holes:
            if b <= start or a >= end:
                continue
            if a > start:
                out.append([start, a])
            start = b
            if start >= end:
                break
        if start < end:
            out.append([start, end])
    return out


def length(spans: Iterable) -> int:
    return sum(end - start for start, end in merged(spans))


def times_of(data: dict, recording: dict, rows: list, earlier: list, name: str) -> "tuple[Optional[dict], Optional[str]]":
    """The times the cut needs, with no name in them, or why there are none.

    ``rows`` are the transcript's, ``earlier`` those of the kept earlier transcripts of the same recording. ``doubt``
    is when the person spoke or somebody unnamed did, by either; ``others`` is when the transcript names somebody
    else; ``lines`` is the first and last moment of the transcript; ``speaker_events`` says how much the page's own
    display of who speaks added: ``complete``, ``partial`` (some were not kept) or ``none``."""
    origin = started_ms(recording)
    speech = [r for r in rows if r.get("source") != "chat"]
    before = [r for r in earlier if r.get("source") != "chat"]
    if not all(_on_the_clock(r) for r in [*speech, *before]):
        return None, "transcript_clock_unknown"

    def span(r):
        return [int(r["start"] * 1000 - origin), int(r["end"] * 1000 - origin) + 1]

    theirs = lambda r: one_speaker.is_said_by(name, r)  # noqa: E731
    shown = _shown_speaking(data, name, origin)
    if not shown and not any(theirs(r) for r in [*speech, *before]):
        return None, "no_speaker_times"
    lost = [{"start": g.get("start"), "end": g.get("end"), "speaker": g.get("speaker")}
            for g in _dicts(data.get("transcript_gaps"))]
    doubt = [span(r) for r in [*speech, *before, *(g for g in lost if _on_the_clock(g))]
             if theirs(r) or one_speaker.is_unnamed(r)]
    moments = [m for r in speech for m in span(r)]
    roster = data.get("retained_context") or {}
    return {
        "doubt": merged([*doubt, *shown]),
        "others": merged(span(r) for r in speech if not theirs(r) and not one_speaker.is_unnamed(r)),
        "lines": [min(moments), max(moments)] if moments else None,
        "speaker_events": "none" if not shown else "partial" if (
            roster.get("truncated") or roster.get("speaker_events_dropped")) else "complete",
    }, None


def _on_the_clock(row: dict) -> bool:
    """Whether the row is timed in seconds of the calendar, not from some start of its own."""
    start, end = row.get("start"), row.get("end")
    return all(isinstance(t, (int, float)) and t >= EPOCH_THRESHOLD_S for t in (start, end)) and end >= start


def _shown_speaking(data: dict, name: str, origin: float) -> list:
    """When the meeting page showed the person speaking. A start or an end that was not kept is taken as far as the
    next thing known about them allows."""
    keys = one_speaker.participant_keys(data, name)
    events = []
    for event in _dicts((data.get("retained_context") or {}).get("speaker_events")):
        at = _epoch(event.get("at"))
        if event.get("participant_key") in keys and at is not None:
            events.append((int(at * 1000 - origin), event.get("kind")))
    spans, since, last = [], None, 0
    for at, kind in sorted(events):
        if kind == "stopped_speaking":
            spans.append([last if since is None else since, at + 1])
            since = None
        elif since is None:
            since = at
        last = at
    if since is not None:
        spans.append([since, FOREVER_MS])
    return spans


#: Later than any recording's end.
FOREVER_MS = 1_000 * 3_600 * 1_000


def merge_times(one: dict, other: dict) -> dict:
    """Both people's times. A person whose words are gone from the transcript is still in the first."""
    lines = [m for t in (one, other) for m in t.get("lines") or []]
    grade = ("none", "partial", "complete")
    return {"doubt": merged([*one["doubt"], *other["doubt"]]),
            "others": merged(other["others"]),
            "lines": [min(lines), max(lines)] if lines else None,
            "speaker_events": min(one["speaker_events"], other["speaker_events"], key=grade.index)}


def spans(times: dict, duration_ms: int, wall: int) -> dict:
    """What to silence in a recording of this length: ``silence`` and ``keep``, which together are the whole of it,
    and how long the silence is and how much of it had other people's transcribed words.

    ``wall`` is how long the bot was recording. By what the file is shorter, sound may be missing somewhere in it,
    and everything after that lies earlier than its time says: the person's times are widened to the left by it."""
    shortfall = wall - duration_ms
    first, last = times.get("lines") or (0, 0)
    if (not -MARGIN_MS <= shortfall <= MAX_SHORTFALL_MS
            or first < -MAX_SHORTFALL_MS or last > duration_ms + MAX_SHORTFALL_MS):
        raise ClockMismatch(f"{duration_ms} ms of sound for {wall} ms of recording")
    left = MARGIN_MS + max(0, shortfall)
    others = _within(times["others"], duration_ms)
    keep = without(others, ([a - left, b + MARGIN_MS] for a, b in times["doubt"]))
    silence = without([[0, duration_ms]], keep)
    return {"silence": silence, "keep": keep, "silenced_ms": length(silence),
            "others_words_ms": length(others) - length(keep)}


def _within(some: Iterable, end: int) -> list:
    return merged([max(0, a), min(b, end)] for a, b in some)

