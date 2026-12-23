"""A calendar component as plain JSON, kept with the meeting it was planned from."""
from __future__ import annotations

from typing import Any

from vexa_meeting_api.doors.outbound.meeting_url import strip_host_tokens_in


def _ical_text(value: Any, redact_values: tuple[str, ...] = ()) -> str:
    """One iCalendar value/parameter as lossless-enough UTF-8 JSON text."""
    encoded = value.to_ical() if hasattr(value, "to_ical") else value
    text = encoded.decode("utf-8", errors="replace") if isinstance(encoded, bytes) else str(encoded)
    for secret in redact_values:
        if secret:
            text = text.replace(secret, "[REDACTED_FEED_URL]")
    # A host's own calendar carries Zoom START links (`?zak=`, the host token); the snapshot is
    # stored, so the token is dropped from every URL in it.
    return strip_host_tokens_in(text)


def component_metadata(comp, *, include_components: bool = True,
                        redact_values: tuple[str, ...] = ()) -> dict:
    """JSON-safe snapshot of every property + parameter on one iCalendar component.

    Values stay in their canonical iCalendar representation so timezone identifiers, recurrence
    rules, custom X-properties, attendee parameters, and provider extensions survive without a
    provider-specific schema. Repeated properties remain ordered arrays.

    ``recursive=False`` is load-bearing: icalendar's ``property_items`` defaults to walking the
    component's DESCENDANTS as well, so the flat property map for one VEVENT absorbed every OTHER
    VEVENT's UID/SUMMARY/DESCRIPTION/ATTENDEE/LOCATION when called on the Calendar, and every
    VALARM's when called on an event (measured live 2026-08-17: four UIDs inside one event's
    snapshot — a cross-event property bleed AND O(N²) stored bytes). Child components still ride
    along, in their own ``components`` entries, via the explicit ``subcomponents`` walk below.
    """
    properties: dict[str, list[dict]] = {}
    for raw_name, value in comp.property_items(recursive=False):
        name = str(raw_name).upper()
        if name in ("BEGIN", "END"):
            continue
        entry: dict = {"value": _ical_text(value, redact_values)}
        params = getattr(value, "params", None)
        if params:
            entry["parameters"] = {
                str(key).upper(): [_ical_text(item, redact_values) for item in param]
                if isinstance(param, (list, tuple)) else _ical_text(param, redact_values)
                for key, param in params.items()
            }
        properties.setdefault(name, []).append(entry)
    snapshot: dict = {"name": str(getattr(comp, "name", "")).upper(),
                      "properties": properties}
    if include_components:
        children = [component_metadata(child, redact_values=redact_values)
                    for child in getattr(comp, "subcomponents", [])]
        if children:
            snapshot["components"] = children
    return snapshot
