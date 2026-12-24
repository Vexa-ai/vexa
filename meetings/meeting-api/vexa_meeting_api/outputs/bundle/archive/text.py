"""Text as a bundle may carry it: no control characters, and no join or invite token."""
from __future__ import annotations

import re
from typing import Optional

from vexa_meeting_api.outputs.bundle.archive.limits import MAX_NOTES_PAGE_BYTES
from vexa_meeting_api.outputs.bundle.archive.refusal import BundleRefused

# Text is stored as text and rendered as text; what is removed is what no transcript needs and
# what a renderer or a terminal could act on: C0 controls other than tab/newline, DEL and the C1 set.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def clean_text(value, limit: int) -> Optional[str]:
    if value is None:
        return None
    s = _CONTROL.sub("", str(value)).strip()
    return s[:limit]


# NO JOIN OR INVITE TOKEN LEAVES IN A BUNDLE (format 1.1). A page, a note or an annotation can hold
# a workspace invite link or a meeting link with its passcode; a bundle is a file that travels, so
# the value of every such query parameter is replaced in every text part the writer packs.
_TOKEN_PARAM = re.compile(
    r"([?&](?:i|invite|invite_token|token|access_token|pwd|passcode|password|tk|key|sig|signature)=)"
    r"[^&\s\"'<>()\[\]`]+", re.IGNORECASE)
REDACTED = "[removed]"


def redact_tokens(text: str) -> str:
    """``text`` with the value of every join/invite token query parameter replaced."""
    return _TOKEN_PARAM.sub(lambda m: m.group(1) + REDACTED, text)


def redact_bytes(data: bytes) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    clean = redact_tokens(text)
    return data if clean == text else clean.encode("utf-8")


def check_notes(data: bytes) -> str:
    """notes.md is UTF-8 text, at most 1 MiB, with no NUL — a page, never a binary in disguise."""
    if len(data) > MAX_NOTES_PAGE_BYTES:
        raise BundleRefused("too_large", f"notes.md is {len(data)} bytes (max {MAX_NOTES_PAGE_BYTES})")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise BundleRefused("invalid_part", "notes.md is not UTF-8 text")
    if "\x00" in text:
        raise BundleRefused("invalid_part", "notes.md contains a NUL byte")
    return text
