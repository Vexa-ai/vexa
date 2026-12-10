"""Can a bot join this Zoom link? Refuse at the request the links the bot cannot turn into a join.

The bot turns a Zoom link into the web client's address (``join/src/zoom/join.ts``
``buildZoomWebClientUrl``) from the numeric meeting ID in the link's path. A link it cannot read an ID
from used to be accepted here, spawn a bot, and fail inside it: «Cannot extract meeting ID from Zoom
URL» after launch, or a 30 s / 5 min wait for a name field the page never shows. This module is the
Python twin of that function's rule, so those links get a 422 that says what to send instead.

  zoom.us / *.zoom.us and zoomgov.com / *.zoomgov.com (except events.zoom.us, which redirects itself):
    joinable when the path is ``/j/<id>``, ``/s/<id>`` (the host's start link, joined as a guest; its
    ``zak`` is stripped at the router), ``/w/<id>``, ``/meetings/<id>`` or already ``/wc/…``.
    Refused: a registration page (``/meeting/register/<token>``), a personal link (``/my/<name>``),
    anything else with no ID.
  The Linux Foundation's LFX (zoom-lfx.platform.linuxfoundation.org/meeting/<id>?password=<uuid>):
    the bot joins ``/meeting/<id>`` on the Zoom web client. The ``password`` in the link is an LFX
    token, not the Zoom passcode; the Zoom ``passcode`` comes separately (the caller, or the one
    calendar sync read from the invite). Without one the bot is still sent, and fails fast at the
    passcode field if Zoom asks for one (#1261's 300 s failures were the raw LFX page, before the
    web-client rewrite).
  Any other host: not decided here (``meeting_host`` decides whether it is a Zoom front door at all).

Keep the path rules in step with ``buildZoomWebClientUrl``.
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlsplit

_ZOOM_DOMAINS = ("zoom.us", "zoomgov.com")
_JOINABLE_PATH = re.compile(r"^/(?:j|s|w|meetings)/\d{9,}(?:/|$)")
_LFX_HOSTS = frozenset({"zoom-lfx.platform.linuxfoundation.org"})
_LFX_MEETING_PATH = re.compile(r"^/meeting/\d{9,11}/?$")

_SEND_JOIN_LINK = "send the meeting's join link (https://zoom.us/j/<meeting id>?pwd=…)"


def _on(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def zoom_join_refusal(meeting_url: str, passcode: Optional[str] = None) -> Optional[str]:
    """Why a bot cannot join ``meeting_url`` as a Zoom meeting, or ``None`` when it can (or when the
    host is not one this rule decides). The reason is for the person who sent the link."""
    try:
        parts = urlsplit((meeting_url or "").strip())
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return None  # malformed URLs are the host rule's to refuse
    path = parts.path or "/"

    if host == "events.zoom.us" or "/wc/" in path:
        return None

    if any(_on(host, d) for d in _ZOOM_DOMAINS):
        if _JOINABLE_PATH.match(path):
            return None
        lowered = path.lower()
        if lowered.startswith(("/meeting/register", "/webinar/register")):
            return ("this is a Zoom registration page, not a join link — register for the meeting, "
                    f"then {_SEND_JOIN_LINK} from the confirmation")
        if lowered.startswith("/my/"):
            return ("this is a Zoom personal link (/my/<name>), which carries no meeting ID — "
                    f"{_SEND_JOIN_LINK}")
        return f"the Zoom link carries no meeting ID — {_SEND_JOIN_LINK}"

    if host in _LFX_HOSTS:
        if not _LFX_MEETING_PATH.match(path):
            return ("the LFX link carries no meeting ID (…/meeting/<meeting id>) — send the meeting's "
                    "LFX or zoom.us join link")
        # No passcode is NOT refused (gap #10): whether a given room asks for one is unproven, and
        # the join module fails fast (`passcode_required`) when Zoom's page does. The LFX
        # `password` is never used as the passcode either way — it is an LFX token.
        return None

    return None
