"""Who was in the meeting, and when the platform showed them speaking (Vexa-ai/vexa#861).

Each run's bot reports this once, on its terminal ``lifecycle.v1`` event, as ``retained_context``. The
receiver persists it at ``meeting.data.retained_context`` — the only copy — and it leaves with the
meeting's other artifacts when the owner deletes them.

:func:`sanitize_retained_context` is the write edge: only the contract's own keys and values pass, so
the field cannot become a channel for identifiers, URLs or text, and it is bounded whatever the
producer sends. The two readers below it are the shapes the API serves.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 1
MAX_PARTICIPANTS = 256
MAX_SPEAKER_EVENTS = 1024
MAX_BYTES = 128 * 1024
MAX_NAME_CODE_POINTS = 128

_KEY = re.compile(r"p_[0-9a-f]{24}\Z")
_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z\Z", re.ASCII)
_IDENTITY_QUALITIES = frozenset({"platform_id", "ephemeral"})
_KINDS = frozenset({"started_speaking", "stopped_speaking"})
_SOURCES = frozenset({"dom-active", "dom-outline"})


def _utc(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not _UTC.match(value):
        return None
    try:
        datetime.fromisoformat(value[:19])
    except ValueError:
        return None
    return value


def _one_of(value: Any, allowed: frozenset) -> Optional[str]:
    return value if isinstance(value, str) and value in allowed else None


def _count(value: Any) -> int:
    return value if type(value) is int and 0 < value < 10**9 else 0


def _participant(raw: Any) -> Optional[Dict[str, str]]:
    if not isinstance(raw, dict):
        return None
    key, name = raw.get("participant_key"), raw.get("display_name")
    if not isinstance(key, str) or not _KEY.match(key) or not isinstance(name, str):
        return None
    # A lone surrogate is no text: it has no UTF-8 form and no place in JSONB.
    name = "".join(c for c in name if not "\ud800" <= c <= "\udfff" and c != "\0")
    name = unicodedata.normalize("NFC", name).strip()[:MAX_NAME_CODE_POINTS].strip()
    out = {
        "participant_key": key,
        "display_name": name,
        "identity_quality": _one_of(raw.get("identity_quality"), _IDENTITY_QUALITIES),
        "first_seen_at": _utc(raw.get("first_seen_at")),
        "last_seen_at": _utc(raw.get("last_seen_at")),
    }
    return out if all(out.values()) else None


def _size(context: Dict[str, Any]) -> int:
    return len(json.dumps(context, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def sanitize_retained_context(raw: Any) -> Optional[Dict[str, Any]]:
    """The contract-shaped part of a bot's ``retained_context``, or ``None`` when there is none.

    A malformed participant or event is dropped and counted with the ones the bot itself dropped; an
    event whose participant did not survive goes with it. Overflow opens a hole in the MIDDLE of the
    timeline, which a reader can see as a gap in ``seq``."""
    if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
        return None
    raw_people, raw_events = raw.get("participants"), raw.get("speaker_events")
    if not isinstance(raw_people, list) or not isinstance(raw_events, list):
        return None

    people: Dict[str, Dict[str, str]] = {}
    for entry in raw_people:
        if len(people) >= MAX_PARTICIPANTS:
            break
        person = _participant(entry)
        if person is not None:
            people.setdefault(person["participant_key"], person)
    if not people:
        return None

    events: List[Dict[str, Any]] = []
    last_seq = 0
    for entry in raw_events:
        if not isinstance(entry, dict):
            continue
        seq, key = entry.get("seq"), entry.get("participant_key")
        kind, source = _one_of(entry.get("kind"), _KINDS), _one_of(entry.get("source"), _SOURCES)
        at = _utc(entry.get("at"))
        if type(seq) is not int or seq <= last_seq or not isinstance(key, str) or key not in people:
            continue
        if kind is None or source is None or at is None:
            continue
        last_seq = seq
        events.append({"seq": seq, "participant_key": key, "kind": kind, "at": at, "source": source})

    context: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "participants": list(people.values()),
        "speaker_events": events,
        "truncated": False,
        "participants_dropped": _count(raw.get("participants_dropped")) + len(raw_people) - len(people),
        "speaker_events_dropped": _count(raw.get("speaker_events_dropped")) + len(raw_events) - len(events),
    }

    def drop_middle(count: int) -> None:
        count = min(count, len(events))
        head = (len(events) - count) // 2
        del events[head:head + count]
        context["speaker_events_dropped"] += count

    if len(events) > MAX_SPEAKER_EVENTS:
        drop_middle(len(events) - MAX_SPEAKER_EVENTS)
    while events and _size(context) > MAX_BYTES:
        drop_middle(max(1, len(events) // 16))
    # A full roster of long names in a multi-byte script exceeds the cap on its own.
    while len(context["participants"]) > 1 and _size(context) > MAX_BYTES:
        context["participants"].pop()
        context["participants_dropped"] += 1
    context["truncated"] = bool(
        raw.get("truncated") is True or context["participants_dropped"] or context["speaker_events_dropped"])
    return context


def join_contexts(earlier: Any, later: Any) -> Any:
    """Who was there over two runs of one meeting: ``later`` with the people and events of ``earlier``.

    A person of the same display name is one participant, as within one run, under the key the later run
    gave. Keys are random per run, so a shared key says that ``earlier`` already holds ``later``: writing a
    run twice joins it once."""
    before, after = sanitize_retained_context(earlier), sanitize_retained_context(later)
    if before is None or after is None:
        return later if before is None else earlier
    if {p["participant_key"] for p in before["participants"]} & {p["participant_key"] for p in after["participants"]}:
        return earlier

    people = {p["participant_key"]: dict(p) for p in after["participants"]}
    by_name = {p["display_name"]: p for p in people.values() if p["identity_quality"] == "ephemeral"}
    key_now: Dict[str, str] = {}
    for person in before["participants"]:
        same = by_name.get(person["display_name"]) if person["identity_quality"] == "ephemeral" else None
        if same is None:
            people[person["participant_key"]] = person
        else:
            key_now[person["participant_key"]] = same["participant_key"]
            same["first_seen_at"] = min(same["first_seen_at"], person["first_seen_at"])
    events = [{**e, "participant_key": key_now.get(e["participant_key"], e["participant_key"])}
              for e in before["speaker_events"]]
    last_seq = events[-1]["seq"] if events else 0
    events += [{**e, "seq": e["seq"] + last_seq} for e in after["speaker_events"]]

    # The later run's people come first, so that the cap never drops them all.
    joined = sanitize_retained_context({
        **after, "participants": list(people.values()), "speaker_events": events,
        "truncated": before["truncated"] or after["truncated"],
        "participants_dropped": before["participants_dropped"] + after["participants_dropped"],
        "speaker_events_dropped": before["speaker_events_dropped"] + after["speaker_events_dropped"],
    })
    joined["participants"].sort(key=lambda p: p["first_seen_at"])
    return joined


def with_sanitized_context(event: Any) -> Any:
    """A lifecycle event whose ``retained_context`` is contract-shaped or absent.

    Runs BEFORE the event is validated: a terminal event is the only word on how a meeting ended,
    and a defect in the report about its participants must not get it refused."""
    if not isinstance(event, dict) or "retained_context" not in event:
        return event
    clean = {k: v for k, v in event.items() if k != "retained_context"}
    context = sanitize_retained_context(event["retained_context"])
    if context is not None:
        clean["retained_context"] = context
    return clean


def stored_context(data: Any) -> Optional[Dict[str, Any]]:
    """The context on a stored row's ``data``, or ``None`` when none was recorded."""
    context = data.get("retained_context") if isinstance(data, dict) else None
    return context if isinstance(context, dict) else None


def observed_names(data: Any) -> Optional[List[str]]:
    """The display names on the observed roster, ``None`` when no roster was recorded."""
    context = stored_context(data)
    if context is None:
        return None
    return [p["display_name"] for p in context.get("participants") or [] if p.get("display_name")]


def stated_names(data: Any) -> List[str]:
    """The names a person gave with a recording they uploaded (``data.participants``)."""
    given = data.get("participants") if isinstance(data, dict) else None
    return [p["name"] for p in given or [] if isinstance(p, dict) and p.get("name")] if isinstance(given, list) else []


def detail_fields(data: Any) -> Dict[str, Any]:
    """The top-level fields of ONE meeting's response: none when nothing was recorded, so the answer
    of a deployment that keeps no participants is the answer it always was."""
    context = stored_context(data)
    if context is None:
        return {}
    return {"retained_context": context, "retained_context_status": "recorded"}


def list_fields(data: Any) -> Dict[str, Any]:
    """The top-level fields of a LIST row: how much there is, never the names or the events."""
    context = stored_context(data)
    if context is None:
        return {}
    return {
        "participant_count": len(context.get("participants") or []),
        "speaker_event_count": len(context.get("speaker_events") or []),
        "retained_context_truncated": context.get("truncated") is True,
    }
