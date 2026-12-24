"""Who asked in the meeting's chat to be left out, kept on the row until what they said before is erased.

Pure functions; both transcript stores decide by them, under the lock that writes the row. The names are on the row
only as long as they are needed, no reader gets them, and they are not logged.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from vexa_meeting_api.outputs.transcripts.one_speaker import MAX_NAME, spoken_name
from vexa_meeting_api.outputs.transcripts.ports import ARTIFACT_DELETION_FIELD, REFUSED_SPEAKERS_FIELD

#: How many are kept for one meeting. Who writes in a meeting's chat chooses the name.
MAX_REFUSALS = 256


def folded(name: Any) -> str:
    """A name as the bot compares it when it leaves somebody out: letters' size and blanks do not count. Empty for
    what names nobody (``nameKey`` in the bot's ``refusal/person-filter.ts``)."""
    key = " ".join((spoken_name(name) or "").split()).lower()
    return "" if key == "unknown" else key


def names(data: Any) -> list:
    held = data.get(REFUSED_SPEAKERS_FIELD) if isinstance(data, dict) else None
    return [n for n in held if isinstance(n, str)] if isinstance(held, list) else []


def remembered(data: dict, name: Any) -> dict:
    """``data`` with this person among those to erase. The same data when nobody is named, when they are there, or when
    the meeting is deleted. Of more than ``MAX_REFUSALS`` the first stay."""
    held, spoken = names(data), spoken_name(name)
    if data.get(ARTIFACT_DELETION_FIELD) or not folded(name) or len(name) > MAX_NAME or len(held) >= MAX_REFUSALS \
            or folded(name) in {folded(n) for n in held}:
        return data
    return {**data, REFUSED_SPEAKERS_FIELD: [*held, spoken]}


def forgotten(data: dict, name: str) -> dict:
    """``data`` without this name; without the field once nobody is left in it."""
    left = [n for n in names(data) if n != name]
    out = {k: v for k, v in data.items() if k != REFUSED_SPEAKERS_FIELD}
    return {**out, REFUSED_SPEAKERS_FIELD: left} if left else out


def seen_names(data: dict) -> set:
    """Every name the row itself gives to somebody who was there."""
    context = data.get("retained_context")
    people = context.get("participants") if isinstance(context, dict) else None
    return {p.get("display_name") for p in people or [] if isinstance(p, dict)}


def spellings(name: str, seen: Iterable[Optional[str]]) -> list:
    """The name, and each name in the meeting that differs from it in the size of letters or in blanks only."""
    like = {spoken_name(s) for s in seen if folded(s) == folded(name)}
    return sorted(like | {name})
