"""The link the bot opens, built from the id when the caller sent none.

Two addresses come out: the stored one never carries a passcode, the one the bot opens may.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from vexa_meeting_api.bots.spawn.meeting_host import TEAMS_HOST_SUFFIXES, check_meeting_url_async
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest


@dataclass(frozen=True)
class MeetingLink:
    stored: Optional[str]      # what every reader of the meeting is served
    join: Optional[str]        # what the bot opens


async def meeting_link(ask: SpawnRequest) -> MeetingLink:
    """The caller's link, held to the meeting host rule on every way a bot is requested
    (``MeetingHostRefused``), or one built from the id on the platform's own host."""
    if ask.no_page:
        return MeetingLink(stored=None, join=None)
    if ask.meeting_url:
        await check_meeting_url_async(ask.platform, ask.meeting_url)
    stored = ask.meeting_url or construct_meeting_url(
        ask.platform, ask.native_meeting_id, teams_base_host=ask.teams_base_host)
    return MeetingLink(stored=stored, join=apply_join_passcode(ask.platform, stored, ask.passcode))


# Construct-URL templates per platform (the parent's ``Platform.construct_meeting_url``, core set).
# NO jitsi template: a jitsi room name is scoped to a DEPLOYMENT (meet.jit.si is only the public
# one), so constructing a URL from the bare id would silently join the public room of that name —
# the wrong meeting, on someone else's deployment. jitsi callers pass an explicit ``meeting_url``
# (same passthrough zoom uses); the UI, MCP, and calendar paths all carry it.
#
# Teams is NOT one template: see ``_teams_url`` — its two id shapes join over two different paths.
_URL_TEMPLATES = {
    "google_meet": "https://meet.google.com/{native_meeting_id}",
    "telemost": "https://telemost.yandex.ru/j/{native_meeting_id}",
}
# The id of a telemost.yandex.ru/j/<id> link; anything else builds no URL.
_TELEMOST_ID = re.compile(r"[0-9]{1,32}")


# The two Teams meeting-id shapes, and why one template cannot serve both.
#
#   * THREAD id — ``19:meeting_…@thread.v2``, the id inside a classic ``/l/meetup-join/`` deep
#     link. It joins at ``/l/meetup-join/<thread>`` and carries no separate passcode: the deep
#     link's own query string is the credential, so a caller holding this id holds the whole URL.
#   * SHORT id — the 10–16 digit meeting id Teams prints next to "Meeting ID / Passcode" and
#     hands out as ``…/meet/<id>?p=<passcode>``. It joins at ``/meet/<id>``, and the passcode is
#     a SEPARATE value by construction — this is the ONLY shape for which a bare id plus its own
#     ``passcode`` field is a complete address.
#
# Only the SHORT shape is matched: it is the one that needs a different path from the one every
# Teams id used to get, and its 10–17 digit range mirrors the SSOT parsers that produce these ids
# (``meeting/record/meeting_link.py``, the MCP ``link_parser``). Everything else — thread ids included —
# stays on ``/l/meetup-join/``. Interpolating a SHORT id into that path builds
# ``/l/meetup-join/123456789012345``: the wrong path for that id, and with nowhere for the
# passcode to go (#892). Teams answers that path with its sign-in page, never a pre-join:
# bare 16- and 17-digit ids built onto it end in `teams_auth_redirect`, while 17-digit ids handed
# out as ``/meet/<id>`` join. Hence 17, not 16.
_TEAMS_SHORT_ID = re.compile(r"^\d{10,17}$")


# A THREAD id is not a whole address on its own. Teams' deep link is
# ``/l/meetup-join/<thread>/0?context={"Tid":…,"Oid":…}``: the ``context`` names the organizer's
# tenant, and without it Teams cannot place an anonymous guest, so it sends the browser to the
# Microsoft sign-in page and no host is ever asked to admit the bot. On prod, 7 days to 28 Oct
# 2026, 9 of 9 bare thread ids ended ``teams_auth_redirect``; the same shape with its ``context``
# never did. Reproduced on our own Graph-created meeting the same day (bare → sign-in page, with
# context → pre-join). A bare thread id cannot be joined, so the door refuses it.
_TEAMS_THREAD_ID = re.compile(r"^19:[^@\s]+@thread\.[a-z0-9]+$", re.IGNORECASE)


def teams_id_needs_meeting_url(native_meeting_id: str) -> bool:
    """True when a Teams id cannot be joined without the caller's full meeting link.

    That is a THREAD id (see ``_TEAMS_THREAD_ID``): the tenant that makes it joinable lives in the
    link's ``context``, which the id does not carry and nothing here can reconstruct.
    """
    return bool(_TEAMS_THREAD_ID.match(native_meeting_id or ""))


#: Teams web-client host SUFFIXES a constructed URL may be built on — the same set the join
#: layer recognizes as "this page IS Teams" (``join/src/msteams/auth-redirect.ts``
#: ``TEAMS_HOST_SUFFIXES``): world-wide, personal, the GCC-High/DoD clouds, and the
#: cloud.microsoft rename. A host is accepted when it equals a suffix or is a subdomain of one.
#:
#: The caller names the host through the api.v1 ``teams_base_host`` field (the MCP link parser
#: fills it from the link it parsed) and the bot's browser then navigates it — so this is an
#: ALLOWLIST, not a passthrough. An arbitrary host here is the same SSRF surface
#: ``validate_meeting_url`` guards on the URL path, and it would also aim an anonymous join at a
#: look-alike page. ``teams.microsoft.com`` is the default when the caller names nothing.
_TEAMS_HOST_SUFFIXES = TEAMS_HOST_SUFFIXES


_TEAMS_DEFAULT_HOST = "teams.microsoft.com"


def resolve_teams_base_host(teams_base_host: Optional[str]) -> Optional[str]:
    """The Teams host to build a constructed URL on, or ``None`` when the caller named a host
    that is not a Teams web client (the caller's error — the router turns it into a 422).

    Absent/blank resolves to the world-wide default, so every existing caller keeps today's host.
    """
    host = (teams_base_host or "").strip().lower().rstrip("/")
    if not host:
        return _TEAMS_DEFAULT_HOST
    if any(host == suffix or host.endswith(f".{suffix}") for suffix in _TEAMS_HOST_SUFFIXES):
        return host
    return None


def _teams_url(native_meeting_id: str, teams_base_host: Optional[str]) -> str:
    """The join URL for a Teams id, chosen by the id's SHAPE (see ``_TEAMS_SHORT_ID`` above).

    An id matching neither shape keeps the classic ``/l/meetup-join/`` path: that is what every
    such id resolved to before this rule existed, and shape does not predict joinability here
    (a bare-numeric id outside the 10–16 range has transcribed real meetings), so an unrecognized
    id is left on its established path rather than rerouted on a guess.
    """
    host = resolve_teams_base_host(teams_base_host) or _TEAMS_DEFAULT_HOST
    if _TEAMS_SHORT_ID.match(native_meeting_id):
        return f"https://{host}/meet/{native_meeting_id}"
    return f"https://{host}/l/meetup-join/{native_meeting_id}"


def construct_meeting_url(
    platform: str,
    native_meeting_id: str,
    *,
    teams_base_host: Optional[str] = None,
) -> Optional[str]:
    """Best-effort meeting URL for ``(platform, native_id)`` (zoom needs more than the id →
    None; the caller may pass an explicit ``meeting_url`` instead).

    PASSCODE-FREE by contract. This is the URL that gets PERSISTED as
    ``data.constructed_meeting_url`` and read back on every ``MeetingResponse``, so a credential
    must never reach it. The passcode is applied separately, to the invocation URL alone
    (``apply_join_passcode``) — the split is what lets the bot receive a joinable address while
    ordinary meeting readback stays clean (#892 A4).
    """
    if platform == "teams":
        return _teams_url(native_meeting_id, teams_base_host)
    if platform == "telemost" and not _TELEMOST_ID.fullmatch(native_meeting_id):
        return None
    tmpl = _URL_TEMPLATES.get(platform)
    return tmpl.format(native_meeting_id=native_meeting_id) if tmpl else None


def apply_join_passcode(platform: str, url: Optional[str], passcode: Optional[str]) -> Optional[str]:
    """The URL the BOT navigates: ``url`` with the caller's separate ``passcode`` carried on it.

    Only Teams short links (``…/meet/<id>``) take a passcode through the URL — that is where Teams
    itself puts it (``?p=``), and a bare short id plus a separate passcode is otherwise not a
    complete address. Every other platform reaches its passcode a different way and is returned
    unchanged: zoom and jitsi type theirs into a page (``join/src/zoom/join.ts``,
    ``join/src/jitsi/password.ts``) off the invocation's own ``passcode`` field, and a Teams thread
    id's ``/l/meetup-join/`` deep link carries its credential in the URL the caller already holds.

    A ``p`` the URL already carries WINS — a caller who pasted a full link is holding the
    authoritative one, and a stale separate ``passcode`` must not overwrite it.
    """
    if platform != "teams" or not url or not passcode:
        return url
    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    if not re.match(r"^/meet/[^/]+/?$", parsed.path or ""):
        return url
    query = parse_qsl(parsed.query or "", keep_blank_values=True)
    if any(k == "p" and v for k, v in query):
        return url
    query.append(("p", passcode))
    return urlunparse(parsed._replace(query=urlencode(query)))
