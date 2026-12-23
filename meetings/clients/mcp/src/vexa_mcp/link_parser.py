"""Meeting-URL parsing — ported verbatim from 0.10.6 ``services/mcp/main.py::_parse_meeting_url``.

Pure function (no network): a full meeting URL → platform / native_meeting_id / passcode
(+ the raw URL for legacy Teams enterprise links, + the non-default Teams host for
enterprise short links). Raises HTTPException(422) for unsupported/invalid URLs so the
FastAPI tool route (and the MCP transport on top of it) surfaces a proper error.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import List, Optional
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException
from pydantic import BaseModel, Field


class ParseMeetingLinkResponse(BaseModel):
    platform: str
    native_meeting_id: str
    passcode: Optional[str] = None
    meeting_url: Optional[str] = None       # raw URL for long Teams /l/meetup-join/ links
    teams_base_host: Optional[str] = None   # Teams web client this short link is served by
    warnings: List[str] = Field(default_factory=list)


_TELEMOST_HOSTS = frozenset({
    "telemost.yandex.ru", "telemost.yandex.com", "telemost.360.yandex.ru", "telemost.360.yandex.com",
})

_TEAMS_ENTERPRISE_HOSTS = {
    "teams.microsoft.com",
    "gov.teams.microsoft.us",
    "dod.teams.microsoft.us",
}


# The domains that serve Zoom's own meetings. zoom-x.de is Zoom X, the same service under a
# reseller's domain.
_ZOOM_DOMAINS = ("zoom.us", "zoomgov.com", "zoom-x.de")


def _host_is(host: str, domain: str) -> bool:
    """True when ``host`` IS ``domain`` or a subdomain of it — never a substring test.

    ``"zoom.us" in host`` also accepts ``zoom.us.evil.example`` (the attacker owns the
    registrable domain) and ``notzoom.us``; ``host.endswith("teams.live.com")`` accepts
    ``eviltteams.live.com``. CodeQL calls this incomplete URL substring sanitization. The fix is
    to compare the parsed ``hostname`` exactly, and to allow only an explicit dot-separated
    subdomain — which is what the legitimate cases are (``us05web.zoom.us``,
    ``frbmeetings.zoomgov.com``, ``contoso.teams.microsoft.com``)."""
    return host == domain or host.endswith("." + domain)


def _is_teams_enterprise_host(host: str) -> bool:
    return (
        host in _TEAMS_ENTERPRISE_HOSTS
        or _host_is(host, "teams.microsoft.us")
        or _host_is(host, "teams.microsoft.com")
    )


def parse_meeting_url(meeting_url: str) -> ParseMeetingLinkResponse:
    url = (meeting_url or "").strip()
    if not url:
        raise HTTPException(status_code=422, detail="meeting_url cannot be empty")

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    query = parse_qs(parsed.query or "")

    warnings: List[str] = []

    # Google Meet
    if host == "meet.google.com":
        # Block /lookup/ paths — internal Google URLs, not directly joinable
        if path.startswith("/lookup/"):
            raise HTTPException(
                status_code=422,
                detail="Google Meet /lookup/ URLs cannot be joined directly. Use the standard meeting link from your calendar invite.",
            )
        code = path.strip("/").split("/")[0] if path else ""
        # Standard abc-defg-hij format
        if re.fullmatch(r"^[a-z]{3}-[a-z]{4}-[a-z]{3}$", code):
            return ParseMeetingLinkResponse(platform="google_meet", native_meeting_id=code, passcode=None, warnings=warnings)
        # Custom Workspace nickname: 5-40 lowercase alphanumeric + hyphens
        if re.fullmatch(r"^[a-z0-9][a-z0-9-]{3,38}[a-z0-9]$", code):
            warnings.append("Custom Google Meet nickname URL detected. This works for Google Workspace accounts only.")
            return ParseMeetingLinkResponse(platform="google_meet", native_meeting_id=code, passcode=None, warnings=warnings)
        raise HTTPException(
            status_code=422,
            detail="Invalid Google Meet URL: expected https://meet.google.com/abc-defg-hij or a custom Workspace nickname.",
        )

    # Teams personal (teams.live.com/meet/<digits>?p=<passcode>)
    if _host_is(host, "teams.live.com"):
        m = re.match(r"^/meet/(\d{10,17})/?$", path)
        if not m:
            raise HTTPException(status_code=422, detail="Unsupported teams.live.com URL format. Expected /meet/<10-17 digit id>.")
        native_id = m.group(1)
        passcode = (query.get("p") or [None])[0]
        if not passcode:
            warnings.append("Teams meeting link has no ?p= passcode. Many Teams meetings require it.")
        # The host rides along like every other short-link parse: a personal meeting id addresses
        # a meeting on teams.live.com, and the id alone does not say so. Whoever rebuilds the join
        # URL from (id, passcode) — bot_spawn's construct_meeting_url — would otherwise default to
        # the world-wide enterprise host and send the bot to a different Teams entirely.
        return ParseMeetingLinkResponse(
            platform="teams",
            native_meeting_id=native_id,
            passcode=passcode,
            teams_base_host=host,
            warnings=warnings,
        )

    # Teams enterprise: teams.microsoft.com, gov.teams.microsoft.us, dod.teams.microsoft.us, etc.
    if _is_teams_enterprise_host(host):
        # Deep link format: /v2/?meetingjoin=true#/meet/<id>?p=<passcode>
        # The meeting info lives in the fragment, not the path/query
        fragment = parsed.fragment or ""
        if path.rstrip("/") in ("/v2", "") and fragment.startswith("/meet/"):
            frag_parsed = urlparse("https://x" + fragment)
            fm = re.match(r"^/meet/(\d{10,17})/?$", frag_parsed.path)
            if fm:
                native_id = fm.group(1)
                frag_query = parse_qs(frag_parsed.query or "")
                passcode = (frag_query.get("p") or [None])[0]
                if not passcode:
                    warnings.append("Teams meeting link has no ?p= passcode. Many Teams meetings require it.")
                return ParseMeetingLinkResponse(
                    platform="teams",
                    native_meeting_id=native_id,
                    passcode=passcode,
                    teams_base_host=host,
                    warnings=warnings,
                )

        # Short new-style URL: /meet/<numeric_id>?p=<passcode>
        m = re.match(r"^/meet/(\d{10,17})/?$", path)
        if m:
            native_id = m.group(1)
            passcode = (query.get("p") or [None])[0]
            if not passcode:
                warnings.append("Teams meeting link has no ?p= passcode. Many Teams meetings require it.")
            return ParseMeetingLinkResponse(
                platform="teams",
                native_meeting_id=native_id,
                passcode=passcode,
                teams_base_host=host,
                warnings=warnings,
            )
        # Long legacy URL: /l/meetup-join/...
        if "/l/meetup-join/" in path:
            url_hash = hashlib.sha256(url.encode()).hexdigest()[:16]
            warnings.append(
                "Legacy Teams enterprise URL detected. The full URL will be passed directly to the bot. "
                "The meeting ID shown is a stable hash of the URL used for deduplication."
            )
            return ParseMeetingLinkResponse(
                platform="teams",
                native_meeting_id=url_hash,
                passcode=None,
                meeting_url=url,
                warnings=warnings,
            )
        raise HTTPException(
            status_code=422,
            detail="Unsupported Teams enterprise URL format. Expected /meet/<id>?p=<passcode> or /l/meetup-join/...",
        )

    # Zoom Events — not joinable via shareable URL (check before general zoom.us match)
    if host in {"events.zoom.us", "ev.zoom.com"} or _host_is(host, "events.zoom.us"):
        raise HTTPException(
            status_code=422,
            detail="Zoom Events links are not supported. Attendees receive unique per-registrant join links via email; these cannot be shared with a bot.",
        )

    # Zoom's own domains, apex or ANY subdomain — vanity tenancies (us02web.zoom.us,
    # company.zoom.us), the government cloud (frbmeetings.zoomgov.com) and Zoom X
    # (eu02web.zoom-x.de) are exactly the ``*.<domain>`` case, which is why the match is
    # exact-or-dot-suffix and not a substring.
    if any(_host_is(host, d) for d in _ZOOM_DOMAINS):
        parts = [p for p in path.split("/") if p]
        native_id = ""
        if len(parts) >= 2 and parts[0] in {"j", "w"}:
            native_id = parts[1]
        elif len(parts) >= 3 and parts[0] == "wc" and parts[1] == "join":
            native_id = parts[2]
        elif len(parts) >= 2 and parts[0] == "my":
            raise HTTPException(
                status_code=422,
                detail="Zoom personal meeting room links (/my/...) are not supported. Ask the host to share a direct meeting link (/j/<id>).",
            )
        # Relax to 9-11 digits (Zoom supports 9, 10, and 11 digit IDs)
        if not re.fullmatch(r"^\d{9,11}$", native_id or ""):
            raise HTTPException(
                status_code=422,
                detail="Unsupported Zoom URL format. Expected https://zoom.us/j/<9-11 digit id>.",
            )
        # `pwd` is Zoom's own spelling; `password` is what a hosted front door emits (see the
        # hosted-domain branch below). Reading only one of them drops a credential silently and
        # the bot then sits in a passcode prompt nobody can see.
        passcode = (query.get("pwd") or query.get("password") or [None])[0]
        return ParseMeetingLinkResponse(platform="zoom", native_meeting_id=native_id, passcode=passcode, warnings=warnings)

    # Nextcloud Talk: declared hosts only, https only — the bot signs in there with a deployment
    # account (the same rule meeting-api's spawn guard applies).
    nextcloud_hosts = {
        h.strip().lower() for h in os.getenv("VEXA_NEXTCLOUD_HOSTS", "").split(",") if h.strip()
    }
    try:
        host_port = host + (f":{parsed.port}" if parsed.port else "")
    except ValueError:
        host_port = ""
    if host in nextcloud_hosts or host_port in nextcloud_hosts:
        m = re.match(r"^(?:/[^?#\s]*?)?(?:/index\.php)?/call/([A-Za-z0-9]{1,64})/?$", path)
        # A backslash, user info or an undeclared port: Python and the bot's Node can read two hosts.
        unsafe = "\\" in url or "@" in parsed.netloc or host_port not in nextcloud_hosts
        if parsed.scheme != "https" or not m or unsafe:
            raise HTTPException(
                status_code=422,
                detail="Unsupported Nextcloud Talk URL format. Expected https://<host>/call/<token>.",
            )
        return ParseMeetingLinkResponse(
            platform="nextcloud_talk", native_meeting_id=m.group(1), passcode=None,
            meeting_url=url, warnings=warnings,
        )

    # Yandex Telemost — a hosted service on exact public hosts (Yandex 360 serves the same client
    # on its own sub-domain), one join path `/j/<digits>`. Checked BEFORE the hosted-Zoom path shape
    # below, which `/j/<10-11 digits>` would otherwise satisfy. meeting-api carries no URL template
    # for it, so the canonical link rides along as `meeting_url` for the bot to join.
    if host in _TELEMOST_HOSTS:
        m = re.fullmatch(r"(?:/@)?/j/(\d{1,32})/?", path)   # /@/j/<id>: the address-bar form
        if not m:
            raise HTTPException(
                status_code=422,
                detail="Unsupported Telemost URL format. Expected https://telemost.yandex.ru/j/<id>.",
            )
        return ParseMeetingLinkResponse(
            platform="telemost",
            native_meeting_id=m.group(1),
            passcode=None,
            meeting_url=f"https://{host}/j/{m.group(1)}",
            warnings=warnings,
        )

    configured_hosts = {
        h.strip().lower() for h in os.getenv("VEXA_JITSI_HOSTS", "").split(",") if h.strip()
    }
    explicit_jitsi = host == "meet.jit.si" or host in configured_hosts

    # Zoom under SOMEBODY ELSE'S hostname. An organisation can front its Zoom tenancy on its own
    # domain, and the link it hands out then carries no "zoom" anywhere: the Linux Foundation's is
    # https://zoom-lfx.platform.linuxfoundation.org/meeting/<id>?password=<uuid>, which this parser
    # answered with "Unsupported meeting URL (unknown provider)" — a 422 on a link the bot can join
    # perfectly well (found 2026-09-05, fr_042129f5d53aa543).
    #
    # Recognised on the PATH SHAPE, not the hostname, because the hostname is exactly the part that
    # has been replaced. The shape is deliberately narrow — Zoom's own two join paths, a 10-11 digit
    # meeting id, AND a passcode parameter — so an arbitrary site with a numeric path segment is not
    # claimed as a meeting. Anything looser would answer a wrong platform confidently, which is worse
    # than the 422 it replaces.
    #
    # Declared-Jitsi hosts are exempt: an operator who named a host in VEXA_JITSI_HOSTS has said
    # what it is, and a heuristic must not overrule them.
    if not explicit_jitsi:
        m = re.match(r"^/(?:meeting|j)/(\d{10,11})/?$", path)
        passcode = (query.get("password") or query.get("pwd") or [None])[0]
        if m and passcode:
            # Always reported, never silent: this host was not RECOGNIZED as Zoom (the
            # _ZOOM_DOMAINS branch above already claimed every host that is), it was INFERRED from the
            # path shape — the same honesty the jitsi inference owes its caller.
            warnings.append(
                f"'{host}' is not a Zoom hostname; the link was read as a Zoom meeting from its "
                "path shape (/meeting/<id> or /j/<id> with a passcode). The bot joins the "
                "meeting id on Zoom itself."
            )
            return ParseMeetingLinkResponse(
                platform="zoom", native_meeting_id=m.group(1), passcode=passcode,
                warnings=warnings,
            )

    # Jitsi Meet — the canonical public deployment, VEXA_JITSI_HOSTS-declared deployments
    # (the SAME setting meeting-api's parser honours), and the self-hosted naming conventions:
    # a host containing "jitsi" (jitsi.example.org) or a "meet" hostname label anywhere
    # (meet.example.org, eu.meet.example.org — jitsi's recommended naming, regionalized).
    # Checked LAST so every known provider above claims its hosts first. The room is the path's
    # single URL-safe segment (the id round-trips into path params, so whitespace is invalid);
    # the bot receives the full URL so it always lands on the right deployment.
    inferred_jitsi = "jitsi" in host or "meet" in host.split(".")
    if explicit_jitsi or inferred_jitsi:
        room = path.strip("/")
        if not room or not re.fullmatch(r"[^/?#\s]+", room):
            raise HTTPException(
                status_code=422,
                detail="Unsupported Jitsi URL format. Expected https://<jitsi-host>/<RoomName>.",
            )
        if not explicit_jitsi:
            warnings.append(
                "Host inferred as a self-hosted Jitsi deployment from its name. If this is not a "
                "Jitsi meeting the bot will fail to join; declare the host in VEXA_JITSI_HOSTS to "
                "silence this warning."
            )
        # A jitsi room name is deployment-scoped: the native id embeds the host for every
        # non-canonical deployment (room@host — jitsi's own XMPP identity shape) so two
        # deployments' same-named rooms never share an identity key. Mirrors meeting-api's
        # parse_meeting_url; meet.jit.si keeps the bare room (canonical, unambiguous).
        return ParseMeetingLinkResponse(
            platform="jitsi",
            native_meeting_id=room if host == "meet.jit.si" else f"{room}@{host}",
            passcode=None,
            meeting_url=url,
            warnings=warnings,
        )

    raise HTTPException(status_code=422, detail="Unsupported meeting URL (unknown provider).")
