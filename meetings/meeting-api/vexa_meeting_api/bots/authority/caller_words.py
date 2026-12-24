"""What a decision carries for the caller: the words of a refusal, and the minutes left of an admission. The deciding service owns them: the reason code
says which gate closed, the message what a person can do about it. They are carried, never authored or
read here, and a malformed one is dropped so that a clear refusal never becomes "authority unavailable"."""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urlparse

MESSAGE_MAX_CHARS = 512
ACTION_URL_MAX_CHARS = 2048


def clean_message(value: Any) -> Optional[str]:
    """A refusal message that may be shown to a caller, or None. Control characters, newlines included,
    are stripped: the text is put into an error line, and a newline could forge a second line."""
    if not isinstance(value, str):
        return None
    text = "".join(ch for ch in value if ch.isprintable()).strip()
    if not text:
        return None
    return text[:MESSAGE_MAX_CHARS]


def clean_action_url(value: Any) -> Optional[str]:
    """An https URL a caller can open, or None. Any other scheme (``javascript:``, ``data:``) is
    dropped, never rewritten."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > ACTION_URL_MAX_CHARS:
        return None
    if any(not ch.isprintable() for ch in text):
        return None
    parsed = urlparse(text)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return text


def clean_minutes_left(value: Any, *, allow: Any) -> Optional[int]:
    """The whole minutes an admitted account may still use, or None. A malformed value is dropped, and a
    denied decision carries none."""
    if allow is not True or isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def caller_fields(message: Optional[str], action_url: Optional[str]) -> dict[str, Any]:
    """The fields that are present, absent ones left out. Left out, not null: a caller must be able to
    tell "this deployment said nothing" from "it said an empty thing"."""
    fields: dict[str, Any] = {}
    if message is not None:
        fields["message"] = message
    if action_url is not None:
        fields["action_url"] = action_url
    return fields
