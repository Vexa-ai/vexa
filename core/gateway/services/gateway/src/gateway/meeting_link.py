"""Meeting-link → ``(platform, native_meeting_id)`` parsing — the server-side twin of the
terminal's ``clients/terminal/src/surfaces/meetingId.ts`` (same id formats, same platforms).

Used by ``POST /meetings`` / ``PATCH /meetings/{id}`` (a planned meeting created from a pasted
link) and by ``calendar_sync`` (extracting the joinable link out of an ICS event's LOCATION /
DESCRIPTION). Pure string logic — no I/O, no framework imports; the config reads are
``VEXA_JITSI_HOSTS`` and ``VEXA_NEXTCLOUD_HOSTS`` (declared in config.v1.json), consulted per
call so tests and reloads see the live env.

Id formats (mirrors the dashboard join-form):
  * google_meet → ``abc-defg-hij``
  * zoom        → 9–11 digits
  * teams       → the ``19:meeting_…@thread.v2`` thread id, or the ``/meet/<id>`` short-link segment
  * jitsi       → the room name (the URL's path segment). Hosts: meet.jit.si and
                  ``VEXA_JITSI_HOSTS``-declared deployments always; *jitsi* / meet-labelled
                  hosts on pasted links only. The room name is deployment-scoped, so the raw
                  URL rides alongside as ``meeting_url`` — never reconstructed from the id.
  * nextcloud_talk → the room token of ``https://<host>/call/<token>``. Hosts: only those
                  ``VEXA_NEXTCLOUD_HOSTS`` declares — the bot signs in there with a deployment
                  account, so an undeclared host is never a Talk link. ``meeting_url`` rides along.
  * telemost    → the numeric id of a ``https://telemost.yandex.ru/j/<id>`` link (also the
                  ``telemost.360.yandex.ru`` host of Yandex 360). Hosts are matched exactly.
"""
from __future__ import annotations

import os
import re
from typing import Optional
from urllib.parse import unquote, urlparse

_GMEET_ID = re.compile(r"^[a-z]{3}-[a-z]{4}-[a-z]{3}$")
_ZOOM_ID = re.compile(r"\d{9,11}")
# The repeat is BOUNDED on purpose. Unbounded (`[^@%\s/]+@thread\.v2`) this pattern is scanned
# with `.search()` over caller-supplied text, so every start offset that fails at `@thread.v2`
# is retried at the next one — quadratic in the input length on a string an attacker chooses
# (CodeQL py/polynomial-redos). A Teams thread id is a fixed-shape base64ish blob well under
# 256 characters, so the cap costs nothing and makes the scan linear-bounded.
_TEAMS_THREAD = re.compile(r"19:meeting_[^@%\s/]{1,256}@thread\.v2", re.IGNORECASE)
_TEAMS_SHORT = re.compile(r"/meet/([^/?#]+)", re.IGNORECASE)
# A Jitsi room is the URL path's single segment; permissive by design (jitsi accepts nearly any
# room string) but excludes separators/whitespace so a mangled URL never yields a bogus room.
_JITSI_ROOM = re.compile(r"^[^/?#\s]+$")
# ``/call/<token>``, optionally behind a sub-path install prefix and/or ``/index.php``.
_TALK_CALL_PATH = re.compile(r"^(?:/[^?#\s]*?)?(?:/index\.php)?/call/([A-Za-z0-9]{1,64})/?$")
# Zoom's own two join paths, on a host that does not say "zoom" — see the hosted-domain branch in
# ``parse_meeting_url``. Anchored and digit-exact so nothing else can match it.
_ZOOM_HOSTED_PATH = re.compile(r"^/(?:meeting|j)/(\d{10,11})/?$", re.IGNORECASE)
# Yandex Telemost: the public hosts (exact — a hosted service, never self-hosted) and its one join
# path. Its `/j/<digits>` shape overlaps Zoom's hosted path above, so the Telemost branch in
# ``parse_meeting_url`` runs first.
_TELEMOST_HOSTS = frozenset({
    "telemost.yandex.ru", "telemost.yandex.com", "telemost.360.yandex.ru", "telemost.360.yandex.com",
})
# `/@/j/<id>` is the address-bar form of a loaded meeting.
_TELEMOST_PATH = re.compile(r"^(?:/@)?/j/(\d{1,32})/?$")


def _host_is(host: str, domain: str) -> bool:
    """True when ``host`` IS ``domain`` or a subdomain of it — never a substring test.

    ``"teams.live.com" in host`` also accepts ``teams.live.com.evil.example`` (the attacker owns
    the registrable domain) and ``evil-teams.live.com``; the same hole exists for every hostname
    checked with ``in`` or a bare ``endswith``. CodeQL calls it incomplete URL substring
    sanitization, and the fix is to compare the parsed ``hostname`` exactly, allowing only an
    explicit dot-separated subdomain."""
    return host == domain or host.endswith("." + domain)


def _has_passcode_param(query: str) -> bool:
    """True when the query string carries a Zoom passcode under either spelling.

    Required by the hosted-domain branch: the passcode is what makes a bare `/meeting/<digits>`
    path recognizably a Zoom join link rather than an arbitrary numeric route."""
    from urllib.parse import parse_qs

    params = parse_qs(query or "")
    return bool((params.get("password") or [""])[0] or (params.get("pwd") or [""])[0])


def _configured_jitsi_hosts() -> set[str]:
    """Deployment-declared Jitsi hostnames (``VEXA_JITSI_HOSTS``, comma-separated) — for
    self-hosted deployments whose hostname carries neither "jitsi" nor a "meet" label. A
    listed host is as explicit as meet.jit.si, so it is honoured in EVERY mode, including
    the calendar (ICS) free-text scan."""
    raw = os.getenv("VEXA_JITSI_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def configured_nextcloud_hosts() -> set[str]:
    """``VEXA_NEXTCLOUD_HOSTS``: the only hosts the bot's deployment login may be sent to."""
    raw = os.getenv("VEXA_NEXTCLOUD_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def nextcloud_talk_token(url: str) -> Optional[str]:
    """The room token of a Talk call link on a declared host, else ``None``.

    A backslash, user info, or a port not declared as ``host:port`` is refused: Python and the
    bot's Node can read such a URL as two different hosts."""
    url = (url or "").strip()
    parsed = urlparse(url)
    try:
        host = (parsed.hostname or "").lower() + (f":{parsed.port}" if parsed.port else "")
    except ValueError:
        return None
    if "\\" in url or "@" in parsed.netloc or parsed.scheme != "https":
        return None
    if host not in configured_nextcloud_hosts():
        return None
    m = _TALK_CALL_PATH.match(parsed.path)
    return m.group(1) if m else None


def parse_meeting_url(raw: str, *, generic_hosts: bool = True) -> Optional[tuple[str, str]]:
    """Parse a pasted meeting URL (or bare id) → ``(platform, native_meeting_id)``, or ``None``
    when nothing valid can be extracted. Accepts the same inputs the terminal's
    ``parseMeetingInput`` accepts, so a link that validates client-side also validates here.

    ``generic_hosts`` widens jitsi inference to the self-hosted conventions (a host containing
    "jitsi", or a bare ``meet.*`` host) — right for a DELIBERATELY pasted link, too loose for the
    ICS free-text scan (``find_meeting_link`` passes False so a calendar full of arbitrary links
    never imports a non-meeting as a jitsi room)."""
    value = (raw or "").strip()
    if not value:
        return None

    # Bare Google Meet code, e.g. "abc-defg-hij"
    if _GMEET_ID.match(value.lower()):
        return ("google_meet", value.lower())

    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host:
        if _host_is(host, "meet.google.com"):
            code = next((p for p in reversed(parsed.path.split("/")) if p), "").lower()
            return ("google_meet", code) if _GMEET_ID.match(code) else None
        # Deliberately a NAME heuristic, not a domain allowlist: it is what claims a vanity or
        # hosted Zoom front door whose hostname still says "zoom" (zoom-lfx.platform.
        # linuxfoundation.org), including in the ICS free-text scan where the path-shape branch
        # below is switched off. It is not a trust decision — the only thing taken from the URL
        # is a 9-11 digit meeting id — so it is not the substring-sanitization defect that the
        # exact-host checks around it fix.
        if "zoom" in host:
            m = _ZOOM_ID.search(parsed.path) or _ZOOM_ID.search(parsed.query)
            return ("zoom", m.group(0)) if m else None
        if _host_is(host, "teams.microsoft.com") or _host_is(host, "teams.live.com"):
            # Classic deep link carries the thread id (…/l/meetup-join/19:meeting_…@thread.v2).
            thread = _TEAMS_THREAD.search(unquote(value))
            if thread:
                return ("teams", thread.group(0))
            # New short meeting link: teams.microsoft.com/meet/<id>?p=<passcode>.
            short = _TEAMS_SHORT.search(parsed.path)
            if short:
                return ("teams", short.group(1))
            return None
        # Nextcloud Talk: declared hosts only (an operator opt-in, so honoured in every mode).
        if token := nextcloud_talk_token(value):
            return ("nextcloud_talk", token)
        if host in configured_nextcloud_hosts():
            return None
        if host in _TELEMOST_HOSTS:
            telemost = _TELEMOST_PATH.match(parsed.path)
            return ("telemost", telemost.group(1)) if telemost else None
        # Zoom under SOMEBODY ELSE'S hostname — the twin of the MCP link parser's hosted-domain
        # branch, and it must stay in step with it (the two parsers answer the same question on
        # two doors: this one for a pasted/ICS link, that one for `parse_meeting_link`). An
        # organisation can front its Zoom tenancy on its own domain, and the link then carries no
        # "zoom" anywhere — the Linux Foundation's is
        # zoom-lfx.platform.linuxfoundation.org/meeting/<id>?password=<uuid>.
        #
        # Matched on the PATH SHAPE (Zoom's own two join paths, a 10-11 digit id) AND a passcode
        # parameter, never on the hostname — the hostname is the part that was replaced. The
        # narrowness is the point: a site with a numeric path segment must not be read as a
        # meeting. Declared-Jitsi hosts are exempt, and `generic_hosts=False` (the ICS free-text
        # scan) skips this entirely for the reason that flag exists — an event description full of
        # arbitrary links must not import one as a meeting.
        if generic_hosts and host not in _configured_jitsi_hosts() and host != "meet.jit.si":
            hosted = _ZOOM_HOSTED_PATH.match(parsed.path)
            if hosted and _has_passcode_param(parsed.query):
                return ("zoom", hosted.group(1))
        # Jitsi: the canonical public deployment, plus (for a deliberately pasted link) the common
        # self-hosted conventions — a host containing "jitsi", or a bare ``meet.*`` host (jitsi's
        # own recommended naming). Known platforms are matched ABOVE, so this only fires for
        # unclaimed hosts. The room is the path's single segment, kept EXACTLY as it appears in
        # the URL (case + percent-encoding preserved) — the native id is embedded back into the
        # construct-URL template and the DELETE path param, so it must stay URL-safe; decoding
        # here would corrupt rooms with encoded characters. Callers keep the raw URL alongside
        # (``meeting_url``) so a self-hosted room joins on ITS deployment, not the template's.
        is_jitsi_host = (
            host == "meet.jit.si"
            or host in _configured_jitsi_hosts()     # deployment-declared (VEXA_JITSI_HOSTS)
            # Naming HEURISTICS — pasted-link-only (a deliberate user action): a host naming
            # jitsi, or a "meet" hostname LABEL anywhere (meet.example.org, eu.meet.example.org —
            # jitsi's recommended naming, regionalized). Both are too loose for the ICS scan,
            # where an event description full of arbitrary links (jitsi.github.io docs, vendor
            # meet.* products) must not import as joinable rooms — there, only the explicit
            # hosts above count; VEXA_JITSI_HOSTS is the opt-in.
            or (generic_hosts and ("jitsi" in host or "meet" in host.split(".")))
        )
        if is_jitsi_host:
            room = parsed.path.strip("/")
            if not room or not _JITSI_ROOM.match(room):
                return None
            # A jitsi room name is deployment-scoped, so the native id embeds the host for
            # every non-canonical deployment (room@host — jitsi's own XMPP identity shape).
            # A bare room would make meet.jit.si/daily and video.corp/daily collide on every
            # (platform, native_meeting_id) key: duplicate checks, calendar adoption, MCP
            # idempotency. meet.jit.si keeps the bare room (canonical, unambiguous).
            return ("jitsi", room if host == "meet.jit.si" else f"{room}@{host}")
        return None

    # Bare numeric id → assume Zoom
    if re.fullmatch(r"\d{9,11}", value):
        return ("zoom", value)

    return None


def find_meeting_links(text: str) -> list[tuple[str, str, str]]:
    """Scan free text (an ICS LOCATION/DESCRIPTION) for EVERY recognizable meeting URL, in text
    order → ``[(platform, native_meeting_id, url), …]`` (a URL repeated in the text appears once).
    Only http(s) URLs are considered. The caller decides which link names the room — a calendar
    event can carry more than one (Google's auto-attached Meet conference beside the organiser's
    own link to another platform), and that choice belongs to the calendar reader, not the scan."""
    found: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    if not text:
        return found
    for m in re.finditer(r"https?://[^\s<>\"']+", text):
        url = m.group(0).rstrip(").,;")
        if url in seen:
            continue
        # Free-text scan: hold jitsi to the explicit hosts (meet.jit.si + VEXA_JITSI_HOSTS) —
        # a calendar description is full of arbitrary links, and the pasted-link naming
        # heuristics (*jitsi* / ``meet.*``) would misread them as rooms.
        parsed = parse_meeting_url(url, generic_hosts=False)
        if parsed:
            seen.add(url)
            found.append((parsed[0], parsed[1], url))
    return found


def find_meeting_link(text: str) -> Optional[tuple[str, str, str]]:
    """The FIRST recognizable meeting URL in free text → ``(platform, native_meeting_id, url)``,
    or ``None`` — ``find_meeting_links`` for callers that want one link and no choice."""
    links = find_meeting_links(text)
    return links[0] if links else None
