"""The bundle's ``meeting.json``: the meeting as a stranger may be told about it.

Names only, never an address or an account id. A link loses its query and fragment, where a
passcode or a token rides. Nothing here is a credential.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from vexa_meeting_api.doors.outbound.runtime_fault import safe_text
from vexa_meeting_api.outputs.bundle.archive import MediaBlob, clean_text
from vexa_meeting_api.outputs.bundle.transcript_part import iso, parse_time

MAX_PARTICIPANTS = 500

#: Platforms whose link can be rebuilt from the meeting's native id when none was stored.
MEETING_LINKS = {"google_meet": "https://meet.google.com/{id}"}


def meeting_part(row: dict, segments: list, media: "list[MediaBlob]") -> dict:
    """``{platform, native_meeting_id, title, status, start_time, end_time, participants, media,
    context}``. A recording with no stored duration takes the meeting's."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    start, end = parse_time(row.get("start_time")), parse_time(row.get("end_time"))
    meeting = {
        "platform": str(row.get("platform") or "unknown"),
        "native_meeting_id": clean_text(row.get("native_meeting_id"), 256) or None,
        "title": title_of(row),
        "status": str(row.get("status") or "completed"),
        "start_time": iso(start),
        "end_time": iso(end),
        "participants": _participants(data, segments),
        "media": [{"path": m.path, "type": m.type, "format": m.format,
                   "duration_seconds": m.duration_seconds} for m in media],
        "context": _context(row, data, start, end, media),
    }
    _fill_media_durations(meeting)
    return meeting


def title_of(row: dict) -> Optional[str]:
    """The meeting's title, cleaned and capped."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return clean_text(data.get("title"), 512) or None


def annotations_part(row: dict) -> dict:
    """The bundle's ``annotations.json``: ``{metadata, notes}`` as the owner wrote them."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return {
        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
        "notes": data.get("notes") if isinstance(data.get("notes"), str) else None,
    }


def _participants(data: dict, segments: list) -> list:
    """Display names only: who spoke, and the invitees' names. Never an address or an account id —
    a name that is itself an email address is left out."""
    names: list = []
    for seg in segments:
        if seg["speaker"]:
            names.append(seg["speaker"])
    for a in data.get("attendees") or []:
        if isinstance(a, dict):
            names.append(clean_text(a.get("name"), 256) or "")
    seen, out = set(), []
    for n in names:
        if n and "@" not in n and n not in seen:
            seen.add(n)
            out.append(n)
    return out[:MAX_PARTICIPANTS]


def _context(row: dict, data: dict, start: Optional[datetime], end: Optional[datetime],
             media: "list[MediaBlob]") -> dict:
    """``{duration_seconds, meeting_url, calendar_event_id, workspace_id, language, bot}``:
    provenance for whoever reads the bundle later."""
    return {
        "duration_seconds": _duration(start, end, media),
        "meeting_url": _meeting_url(row, data),
        "calendar_event_id": clean_text(data.get("calendar_uid"), 256) or None,
        "workspace_id": clean_text(data.get("workspace_id"), 128) or None,
        "language": _language(data),
        "bot": _bot_timeline(row, data),
    }


def _duration(start: Optional[datetime], end: Optional[datetime],
              media: "list[MediaBlob]") -> Optional[float]:
    """End minus start, or the longest recording when the meeting has no usable times."""
    if start is not None and end is not None and end >= start:
        return round((end - start).total_seconds(), 3)
    if media:
        return max((m.duration_seconds or 0) for m in media) or None
    return None


def _meeting_url(row: dict, data: dict) -> Optional[str]:
    """The first stored link that survives ``_clean_url``, else one rebuilt from the native id."""
    for stored in (data.get("constructed_meeting_url"), data.get("meeting_url"), row.get("meeting_url")):
        url = _clean_url(stored)
        if url:
            return url
    if row.get("platform") in MEETING_LINKS and row.get("native_meeting_id"):
        return _clean_url(MEETING_LINKS[row["platform"]].format(id=row["native_meeting_id"]))
    return None


def _clean_url(value) -> Optional[str]:
    """A meeting link with no query and no fragment — a passcode, a Teams context or any token
    rides there — and only over https; otherwise None."""
    u = str(value or "").strip()
    if not u.lower().startswith("https://"):
        return None
    u = u.split("#", 1)[0].split("?", 1)[0]
    if not u or any(c.isspace() for c in u) or len(u) > 512:
        return None
    return u


def _language(data: dict) -> Optional[dict]:
    """``{language, allowed_languages, source}``: the language the bot transcribed in."""
    stored = data.get("transcription_language")
    if not isinstance(stored, dict):
        return None
    return {
        "language": stored.get("language") if isinstance(stored.get("language"), str) else None,
        "allowed_languages": [c for c in (stored.get("allowed_languages") or []) if isinstance(c, str)][:16],
        "source": clean_text(stored.get("source"), 32) or None,
    }


def _bot_timeline(row: dict, data: dict) -> dict:
    """``{requested_at, joined_at, admitted_at, left_at, exit_reason}``, read from the row and
    the first time each status appears in its status trail."""
    trail = [t for t in (data.get("status_transition") or []) if isinstance(t, dict)]
    return {
        "requested_at": iso(parse_time(row.get("created_at"))),
        "joined_at": _first_at(trail, ("joining",)),
        "admitted_at": _first_at(trail, ("active",)),
        "left_at": _first_at(trail, ("stopping", "completed", "failed")),
        "exit_reason": clean_text(data.get("completion_reason") or safe_text(data.get("reason")), 64) or None,
    }


def _first_at(transitions: list, statuses: tuple) -> Optional[str]:
    """When the meeting first reached one of these statuses."""
    for t in transitions:
        if isinstance(t, dict) and t.get("to") in statuses:
            return iso(parse_time(t.get("timestamp")))
    return None


def _fill_media_durations(meeting: dict) -> None:
    """A recording with no stored duration takes the meeting's."""
    if meeting["context"]["duration_seconds"] is not None:
        for media in meeting["media"]:
            if media["duration_seconds"] is None:
                media["duration_seconds"] = meeting["context"]["duration_seconds"]
