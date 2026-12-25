"""One person in a finished meeting: which rows are theirs, when their words may be taken out, and what else on the
row names them. Pure functions; both transcript stores decide by them, under the lock that writes the row.

A stored segment names its speaker by display name and by nothing else, so a person is that name here: two people
called the same cannot be told apart.
"""
from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Any, Iterable, Optional

from vexa_meeting_api.machinery.infra.storable import text as storable
from vexa_meeting_api.outputs.transcripts import transcription_run
from vexa_meeting_api.outputs.transcripts.ports import ARTIFACT_DELETION_FIELD, SPEAKERS_ERASED_FIELD

#: How much of a name a transcript line holds; a longer one is stored cut to it.
NAME_ROOM = 255
#: The longest name that is looked for.
MAX_NAME = 512

#: What may quote or name anybody and is written by people, agents or the calendar: it is not searched.
FREE_TEXT_FIELDS = ("title", "notes", "metadata", "agenda", "docs", "attendees", "processed", "bot_logs")


def spoken_name(value: Any) -> Optional[str]:
    """A display name as it is compared: as a stored line holds it, in composed characters, no blanks around it.
    None for no name."""
    return (unicodedata.normalize("NFC", storable(value, NAME_ROOM)).strip() or None) if isinstance(value, str) else None


def is_said_by(name: str, segment: dict) -> bool:
    return spoken_name(segment.get("speaker")) == name


def is_unnamed(segment: dict) -> bool:
    """Speech of nobody in particular: it may be anybody's, the erased person's too."""
    return segment.get("source") != "chat" and spoken_name(segment.get("speaker")) is None


def _roster(data: dict) -> dict:
    context = data.get("retained_context")
    return context if isinstance(context, dict) else {}


def participant_keys(data: dict, name: str) -> set:
    """The bot's own keys of everybody it saw under this name."""
    return {p.get("participant_key") for p in _roster(data).get("participants") or []
            if isinstance(p, dict) and spoken_name(p.get("display_name")) == name}


def people_called(data: dict, name: str) -> Optional[int]:
    """How many participants the bot saw under this name; None when the row has no roster, or not all of it."""
    roster = _roster(data)
    if not roster or roster.get("truncated") or roster.get("participants_dropped"):
        return None
    return len(participant_keys(data, name))


def refusal(status: str, data: dict, now: datetime, name: str, *, all_with_this_name: bool) -> Optional[str]:
    """Why this person's words may not be taken out of this row now, or None."""
    if data.get(ARTIFACT_DELETION_FIELD):
        return "deleted"
    if status not in transcription_run.TERMINAL_STATUSES:
        return "not_completed"
    if transcription_run.is_running(data, now):
        return "already_running"
    if len(participant_keys(data, name)) > 1 and not all_with_this_name:
        return "ambiguous_speaker"
    return None


def without_person(data: dict, name: str, segment_ids: Iterable[str]) -> "tuple[dict, dict]":
    """``data`` without what is attributable to this person outside the transcript rows, and the counts of it:
    their name in the roster and their speaking times, their name among those given with an upload and on the times
    that were not transcribed, the chat and speaking times a 0.10 row holds itself, and the processed notes made of a
    segment of theirs."""
    kept, removed = dict(data), {"names": 0, "chat_messages": 0, "speaker_events": 0, "processed_notes": 0}
    keys = participant_keys(data, name)
    if keys:
        roster = _roster(data)
        people, events = roster["participants"], roster.get("speaker_events") or []
        kept["retained_context"] = {
            **roster,
            "participants": [p for p in people if not (isinstance(p, dict) and p.get("participant_key") in keys)],
            "speaker_events": [e for e in events if not (isinstance(e, dict) and e.get("participant_key") in keys)]}
        removed["names"] += len(people) - len(kept["retained_context"]["participants"])
        removed["speaker_events"] = len(events) - len(kept["retained_context"]["speaker_events"])
    stated = data.get("participants")
    if isinstance(stated, list):
        kept["participants"] = [p for p in stated
                                if spoken_name(p.get("name") if isinstance(p, dict) else p) != name]
        removed["names"] += len(stated) - len(kept["participants"])
    for field, named_by in (("chat_messages", "sender"), ("speaker_events", "participant_name")):
        if isinstance(data.get(field), list):
            kept[field] = [e for e in data[field] if not (isinstance(e, dict) and spoken_name(e.get(named_by)) == name)]
            removed[field] += len(data[field]) - len(kept[field])
    gaps = data.get("transcript_gaps")
    if isinstance(gaps, list):
        # The time stays: the transcript has a hole there, whoever spoke.
        theirs = [isinstance(g, dict) and is_said_by(name, g) for g in gaps]
        kept["transcript_gaps"] = [{k: v for k, v in g.items() if k != "speaker"} if his else g
                                   for g, his in zip(gaps, theirs)]
        removed["names"] += sum(theirs)
    if isinstance(data.get("processed"), dict):
        kept["processed"], removed["processed_notes"] = _without_notes(data["processed"], name, set(segment_ids))
    return kept, removed


def _without_notes(processed: dict, name: str, segment_ids: set) -> "tuple[dict, int]":
    views, removed = processed.get("views"), 0
    if not isinstance(views, list):
        return processed, 0
    out = []
    for view in views:
        doc = view.get("doc") if isinstance(view, dict) else None
        notes = doc.get("notes") if isinstance(doc, dict) else None
        if isinstance(notes, list):
            left = [n for n in notes if not (isinstance(n, dict) and (
                str(n.get("id")) in segment_ids or is_said_by(name, n)))]
            removed += len(notes) - len(left)
            view = {**view, "doc": {**doc, "notes": left}}
        out.append(view)
    return {**processed, "views": out}, removed


def free_text(data: dict) -> list:
    """The fields of this row that hold text nobody can attribute, so that it stays."""
    held = [field for field in FREE_TEXT_FIELDS if data.get(field)]
    sources = data.get("calendar_sources")
    if isinstance(sources, list) and any(isinstance(s, dict) and s.get("event") for s in sources):
        held.append("calendar_sources")
    return held


def after_erase(data: dict, now: datetime, *, name: str, segment_ids: Iterable[str], segments: int,
                versions: dict, segments_left: int, scrubbed_before: bool) -> "tuple[dict, dict]":
    """The row's ``data`` once ``segments`` of this person are gone, and what else went with them.

    ``versions`` is how many segments each kept earlier transcript has left, by its id. ``scrubbed_before``: an
    earlier call took words out of one of those and ended there, so the row is marked now. It is marked also when
    only the name was there: the recording still has the voice, and a transcription would write the words down."""
    out, removed = without_person(data, name, segment_ids)
    run = out.get(transcription_run.FIELD)
    if isinstance(run, dict):
        out[transcription_run.FIELD] = transcription_run.after_speaker_erase(run, now, versions)
    if "segments_captured" in out:
        out["segments_captured"] = segments_left
    if segments or any(removed.values()) or (scrubbed_before and not data.get(SPEAKERS_ERASED_FIELD)):
        at = now.isoformat().replace("+00:00", "Z")
        out[SPEAKERS_ERASED_FIELD] = [*(data.get(SPEAKERS_ERASED_FIELD) or []), {"at": at, "segments": segments}]
    return out, removed


def outcome(data: dict, rows: list, theirs: list, now: datetime, *, name: str, versions: dict, version_segments: int,
            scrubbed_before: bool) -> "tuple[dict, dict]":
    """The row's new ``data``, and what both stores answer, for ``rows`` of which ``theirs`` go."""
    ids = [str(r["segment_id"]) for r in theirs if r.get("segment_id")]
    chat_rows = sum(r.get("source") == "chat" for r in theirs)
    recordings = [r for r in data.get("recordings") or [] if isinstance(r, dict)]
    left, removed = after_erase(
        data, now, name=name, segment_ids=ids, segments=len(theirs) + version_segments, versions=versions,
        segments_left=len(rows) - len(theirs), scrubbed_before=scrubbed_before)
    return left, {
        "segments": len(theirs) - chat_rows, "chat_messages": chat_rows + removed.pop("chat_messages"),
        "rows": len(theirs), "segment_ids": ids, "removed": removed,
        "segments_without_speaker": sum(is_unnamed(r) for r in rows),
        "people_with_this_name": people_called(data, name),
        "free_text": free_text(left),
        "recordings": [r["id"] for r in recordings if r.get("id") is not None],
        "marked": bool(left.get(SPEAKERS_ERASED_FIELD)),
    }
