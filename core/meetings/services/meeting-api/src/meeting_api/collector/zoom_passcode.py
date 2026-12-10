"""The Zoom passcode a calendar invite carries in its TEXT, and the «passcode missing» warning.

Why this exists (gap #10, Zenith SIG 10 Dec 2026): the Linux Foundation's LFX invites carry only an
LFX link, ``https://zoom-lfx.platform.linuxfoundation.org/meeting/<id>?password=<uuid>``. The
``password=<uuid>`` there is an LFX token, NOT the Zoom passcode (#2099). The Zoom passcode is in
the invite's description, which LFX writes like this (values invented):

    Meeting ID: 12345678901
    Meeting Passcode: 000111
    US (iOS): +12532158782,,12345678901#,,,,*000111#

Calendar sync reads it at import time (the description is only in the raw ICS event) and stores
it on the planned row as ``data.join_passcode``; the auto-join sweep hands it to ``request_bot``.
The key ends in ``passcode`` so the response projection never echoes it (``projection.
SENSITIVE_KEY_SUFFIXES``).

Only where the link cannot carry the passcode itself: an LFX link, or a Zoom link with no ``pwd``.
A zoom.us link with ``pwd`` already joins, and a "Password:" line elsewhere in its description (a
different meeting, a wifi password) must not ride along.

When an LFX row has no passcode, ``join_warning`` answers ``"passcode_missing"``. The bot is STILL
sent: whether a given Zoom room asks for a passcode is unproven, and the join module fails fast
(``passcode_required``) when Zoom's page does ask. The warning shows on the meeting's page ahead of
time, so the owner can add the passcode before the start. Derived from the row on every read, never
stored, so it cannot go stale when the link or the passcode changes.

Pure string logic, no I/O.
"""
from __future__ import annotations

import html
import re
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

#: The row key the passcode is stored under. Never returned by the API (projection).
JOIN_PASSCODE_KEY = "join_passcode"
#: ``join_warning`` value: an LFX link with no Zoom passcode stored for it.
PASSCODE_MISSING = "passcode_missing"

# Kept in step with ``bot_spawn.zoom_join_url._LFX_HOSTS`` and the join module's ``LFX_HOSTS``.
LFX_HOSTS = frozenset({"zoom-lfx.platform.linuxfoundation.org"})

# A Zoom passcode is at most 10 characters: letters, digits and @ - _ * (Zoom's own rule).
_PASS = r"([A-Za-z0-9@*_\-]{1,10})"
# The value must END there: a 36-char LFX uuid must never be cut to its first 10 characters.
_END = r"(?=$|[\s.,;)<\]])"
# "Meeting Passcode: 000111", "Passcode: …", "Password: …", "Pass code - …".
# A colon / dash separator is required, so a URL's `password=<uuid>` query is never read.
_LABELLED = re.compile(
    r"(?i)\b(?:meeting\s+|zoom\s+)?(?:pass\s?code|password|pwd)\s*(?:[:：]|\s-\s)\s*" + _PASS + _END
)
_TAG = re.compile(r"<[^>]+>")


def _host(url: Optional[str]) -> str:
    try:
        return (urlsplit((url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def is_lfx_link(url: Optional[str]) -> bool:
    """True when ``url`` is an LFX Zoom front-door link."""
    return _host(url) in LFX_HOSTS


def link_needs_passcode_from_text(url: Optional[str]) -> bool:
    """Should the invite's text supply this Zoom link's passcode? Yes for an LFX link (its
    ``password`` is not the Zoom passcode) and for a Zoom link without ``pwd``; no when the link
    carries its own ``pwd``."""
    if is_lfx_link(url):
        return True
    try:
        query = parse_qs(urlsplit((url or "").strip()).query or "")
    except ValueError:
        return False
    return not (query.get("pwd") or [""])[0]


def _plain(text: str) -> str:
    """Invite descriptions arrive as plain text or HTML (Google writes ``<br>``/``<b>``)."""
    return html.unescape(_TAG.sub(" ", text or ""))


def find_zoom_passcode(text: Optional[str], native_meeting_id: Optional[str] = None) -> Optional[str]:
    """The Zoom passcode an invite's text gives, or ``None``.

    Read in order of how explicit the text is:
      1. a labelled line (``Meeting Passcode: …``, ``Passcode: …``, ``Password: …``) whose value has
         a digit, so "Password: see below" is not read as ``see``;
      2. the one-tap dial string ``,,<meeting id>#,,,,*<passcode>#`` (iOS) or
         ``;<meeting id>#;<passcode>#`` (Android), only for THIS meeting's id when it is known,
         since a dial string for another meeting is another meeting's passcode.
    The LFX ``password=<uuid>`` query token is never a match (no separator; too long)."""
    plain = _plain(text or "")
    if not plain.strip():
        return None
    for m in _LABELLED.finditer(plain):
        if any(ch.isdigit() for ch in m.group(1)):
            return m.group(1)
    mid = re.escape(native_meeting_id) if native_meeting_id else r"\d{9,11}"
    tap = re.search(r"[,;]+" + mid + r"#[,;]+\*?(\d{1,10})#", plain)
    if tap:
        return tap.group(1)
    return None


def join_warning(data: Any) -> Optional[str]:
    """What the owner should know before a planned row's bot goes, or ``None``.

    ``"passcode_missing"``: the row's link is an LFX link and no Zoom passcode is stored for it.
    A row whose link was changed to a zoom.us link (which carries its own ``pwd``) has no warning."""
    if not isinstance(data, dict):
        return None
    if not is_lfx_link(data.get("constructed_meeting_url")):
        return None
    passcode = data.get(JOIN_PASSCODE_KEY)
    if isinstance(passcode, str) and passcode.strip():
        return None
    return PASSCODE_MISSING
