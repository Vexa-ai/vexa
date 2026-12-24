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
    "word": (str.lower, "one of the setting's words"),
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


def former_spelling(entry: Mapping[str, Any], raw: str) -> Optional[str]:
    """The former value that `raw` is, as it is listed, or None.

    A switch is read without regard to case, so `YES` is the listed `yes`; the exact spelling goes first. Only
    `true` and `false` themselves need it: where `TRUE` is listed, an earlier release took `true` alone as on."""
    listed = former(entry)
    if raw in listed:
        return raw
    if entry.get("type") != "boolean" or raw in ("true", "false"):
        return None
    return next((old for old in listed if old.lower() == raw.lower()), None)


def meaning(text: str, kind: str) -> Any:
    """What a former value meant. An address and an unlimited number (`inf`) may mean themselves."""
    if kind == "address":
        return text
    return float(text) if kind == "number" else read(text, kind)


def former_mistake(entry: Mapping[str, Any]) -> Optional[str]:
    """What is wrong with how a declaration lists former values, never quoting one; None when nothing is."""
    listed = entry.get("former_values")
    if listed is None:
        return None
    if not isinstance(listed, (list, dict)):
        return "has former values that are neither a list nor an object"
    if not all(isinstance(old, str) for old in listed):
        return "lists a former value that is not text"
    if not all(old.strip() for old in listed):
        return "lists an empty former value, and an empty setting is unset"
    if entry.get("type") is None:
        return "lists former values but has no type"
    for meant in former(entry).values():
        if meant is not None and not isinstance(meant, str):
            return "gives a former value a meaning that is not text"
        try:
            meant is None or meaning(meant, entry["type"])
        except ValueError:
            return "gives a former value a meaning its type cannot read"
    return None


def words_mistake(entry: Mapping[str, Any]) -> Optional[str]:
    """What is wrong with the words a service lists for a setting; None when nothing is. Letter case never matters
    in a value, so the listed words are in lower case."""
    words = entry.get("words")
    if (entry.get("type") == "word") != (words is not None):
        return "needs both the type word and its list of words, or neither"
    if words is not None and not (isinstance(words, list) and words
                                  and all(isinstance(w, str) and w and w == w.lower().strip() for w in words)):
        return "lists words that are not text in lower case"
    return None


def allowed(entry: Mapping[str, Any]) -> str:
    """What a declaration with a `type` asks of a value, its range or its words included."""
    if entry["type"] == "word":
        return "must be one of " + ", ".join(entry["words"])
    low, high = entry.get("minimum"), entry.get("maximum")
    span = {(True, True): f", from {low} to {high}", (True, False): f", {low} or more",
            (False, True): f", {high} or less", (False, False): ""}[low is not None, high is not None]
    return f"must be {TYPES[entry['type']][1]}{span}"


def mistake(entry: Mapping[str, Any], raw: str) -> Optional[str]:
    """What is wrong with a set value under its declaration, never quoting it; None when nothing is."""
    kind = entry.get("type")
    if kind is None:
        return None
    try:
        value = read(raw, kind)
    except ValueError as wrong:
        return f"{entry['key']} {wrong}"
    if kind == "word":
        return None if value in entry["words"] else f"{entry['key']} {allowed(entry)}"
    low, high = entry.get("minimum"), entry.get("maximum")
    if low is not None and value < low:
        return f"{entry['key']} must be {low} or more"
    if high is not None and value > high:
        return f"{entry['key']} must be {high} or less"
    return None
