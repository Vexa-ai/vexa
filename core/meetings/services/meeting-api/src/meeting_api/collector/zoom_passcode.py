"""The Zoom passcode a calendar invite carries in its TEXT, and the «passcode needed» state.

Why this exists (gap #10, Zenith SIG 10 Dec 2026): the Linux Foundation's LFX invites carry only an
LFX link, ``https://zoom-lfx.platform.linuxfoundation.org/meeting/<id>?password=<uuid>``. The
``password=<uuid>`` there is an LFX token, NOT the Zoom passcode (#2099), so meeting-api refuses an
LFX link without a separate ``passcode`` (``bot_spawn.zoom_join_url``). The real passcode is in the
invite's description, which LFX writes like this:

    Meeting ID: 91492872876
    Meeting Passcode: 745965
    US (iOS): +12532158782,,91492872876#,,,,*745965#

Calendar sync reads it at import time (the description is only in the raw ICS event) and stores
it on the planned row as ``data.join_passcode``; the auto-join sweep hands it to ``request_bot``.
The key ends in ``passcode`` so the response projection never echoes it (``projection.
SENSITIVE_KEY_SUFFIXES``).

When an LFX row has no passcode, ``join_blocker`` answers ``"passcode_needed"``: the sweep does not
dispatch (a bot would only be refused), and the meeting page says so ahead of time. Derived from
the row on every read, never stored, so it cannot go stale when the link or passcode changes.

Pure string logic, no I/O.
"""
from __future__ import annotations

import html
import re
from typing import Any, Optional
from urllib.parse import urlsplit

#: The row key the passcode is stored under. Never returned by the API (projection).
JOIN_PASSCODE_KEY = "join_passcode"
#: ``join_blocker`` value: a Zoom link that cannot be joined without a passcode we do not have.
PASSCODE_NEEDED = "passcode_needed"

# Kept in step with ``bot_spawn.zoom_join_url._LFX_HOSTS`` and the join module's ``LFX_HOSTS``.
LFX_HOSTS = frozenset({"zoom-lfx.platform.linuxfoundation.org"})

# A Zoom passcode is at most 10 characters: letters, digits and @ - _ * (Zoom's own rule).
_PASS = r"([A-Za-z0-9@*_\-]{1,10})"
# The value must END there: a 36-char LFX uuid must never be cut to its first 10 characters.
_END = r"(?=$|[\s.,;)<\]])"
# "Passcode: 745965", "Meeting Passcode: 745965", "Password: abc123", "Pass code - 1234".
# A colon / dash separator is required, so a URL's `password=<uuid>` query is never read.
_LABELLED = re.compile(
    r"(?i)\b(?:meeting\s+|zoom\s+)?(?:pass\s?code|password|pwd)\s*(?:[:：]|\s-\s)\s*" + _PASS + _END
)
_TAG = re.compile(r"<[^>]+>")


def is_lfx_link(url: Optional[str]) -> bool:
    """True when ``url`` is an LFX Zoom front-door link."""
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host in LFX_HOSTS


def _plain(text: str) -> str:
    """Invite descriptions arrive as plain text or HTML (Google writes ``<br>``/``<b>``)."""
    return html.unescape(_TAG.sub(" ", text or ""))


def find_zoom_passcode(text: Optional[str], native_meeting_id: Optional[str] = None) -> Optional[str]:
    """The Zoom passcode an invite's text gives, or ``None``.

    Read in order of how explicit the text is:
      1. a labelled line (``Meeting Passcode: 745965``, ``Passcode: …``, ``Password: …``);
      2. the one-tap dial string ``,,<meeting id>#,,,,*<passcode>#`` (iOS) or
         ``;<meeting id>#;<passcode>#`` (Android) — only for THIS meeting's id when it is known,
         since a dial string for another meeting is another meeting's passcode.
    The LFX ``password=<uuid>`` query token is never a match (no separator; too long)."""
    plain = _plain(text or "")
    if not plain.strip():
        return None
    m = _LABELLED.search(plain)
    if m:
        return m.group(1)
    mid = re.escape(native_meeting_id) if native_meeting_id else r"\d{9,11}"
    tap = re.search(r"[,;]+" + mid + r"#[,;]+\*?(\d{1,10})#", plain)
    if tap:
        return tap.group(1)
    return None


def join_blocker(data: Any) -> Optional[str]:
    """Why a planned row's bot cannot be sent yet, or ``None``.

    ``"passcode_needed"`` — the row's link is an LFX link and no Zoom passcode is stored for it.
    A row whose link was changed to a zoom.us link (which carries its own ``pwd``) is not blocked."""
    if not isinstance(data, dict):
        return None
    if not is_lfx_link(data.get("constructed_meeting_url")):
        return None
    passcode = data.get(JOIN_PASSCODE_KEY)
    if isinstance(passcode, str) and passcode.strip():
        return None
    return PASSCODE_NEEDED
