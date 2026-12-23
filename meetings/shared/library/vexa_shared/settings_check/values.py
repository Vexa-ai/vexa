"""A setting's text read as its declared `type`. The check at the start and the service read it here, so they agree."""
from __future__ import annotations

import math
import urllib.parse
from typing import Any, Mapping, Optional

BOOLEANS = {**dict.fromkeys(("1", "true", "yes", "y", "on"), True),
            **dict.fromkeys(("0", "false", "no", "n", "off"), False)}


def _number(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("not finite")
    return value


def _address(raw: str) -> str:
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname or any(c.isspace() for c in raw):
        raise ValueError("not an address")
    parts.port  # noqa: B018 — raises when the port is no number from 0 to 65535
    return raw


#: type -> (how it is read, what the message says it must be)
TYPES = {
    "integer": (int, "a whole number"),
    "number": (_number, "a number"),
    "boolean": (lambda raw: BOOLEANS[raw.lower()], "true or false"),
    "address": (_address, "an address that begins with http:// or https://"),
}


def text(env: Mapping[str, str], key: str) -> str:
    """The value without spaces around it; empty when it is unset."""
    return (env.get(key) or "").strip()


def read(raw: str, kind: str) -> Any:
    """`raw` as `kind`. ValueError when it is not one; the error is not for a log, since it can quote the value."""
    try:
        return TYPES[kind][0](raw)
    except (ValueError, KeyError):
        raise ValueError(f"must be {TYPES[kind][1]}") from None


def former(entry: Mapping[str, Any]) -> dict:
    """The values an earlier release read in its own way, each with what it meant; None is the default."""
    listed = entry.get("former_values") or {}
    return listed if isinstance(listed, dict) else dict.fromkeys(listed)


def meaning(text: str, kind: str) -> Any:
    """What a former value meant. An address and an unlimited number (`inf`) may mean themselves."""
    if kind == "address":
        return text
    return float(text) if kind == "number" else read(text, kind)


def mistake(entry: Mapping[str, Any], raw: str) -> Optional[str]:
    """What is wrong with a set value under its declaration, never quoting it; None when nothing is."""
    kind = entry.get("type")
    if kind is None:
        return None
    try:
        value = read(raw, kind)
    except ValueError as wrong:
        return f"{entry['key']} {wrong}"
    low, high = entry.get("minimum"), entry.get("maximum")
    if low is not None and value < low:
        return f"{entry['key']} must be {low} or more"
    if high is not None and value > high:
        return f"{entry['key']} must be {high} or less"
    return None
