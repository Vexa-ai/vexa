"""The pages: the panel, the installed web pages and the sign-in pages."""

import hashlib
import re
from urllib.parse import unquote, urlparse

from core.api.connections import calls
from core.api.connections import own_keys
from core.api.connections import connect_page
from core.api.connections import connect_checks
from core.api.oauth import auth
from core.api.oauth import tokens
from core.api.records import bytes as records_bytes
from core.api.records import settings
from core.api.request import caller_tokens
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import session as dev_signin
from core.api.pages import web_paths
from core.api.signin import config
from core.api.signin import session as signin_session

class Sites:
    """The part of the handler that serves pages."""
    def own_page(s, m, p, q): return own_keys.page(s, m, p, q) if "scope" in q or (calls.CFG and config.CFG) else s.shell(m, p, q)   # off: the shell
    def oauth(s, m, p, q): return auth.answer(s, m, p, q) if tokens.CFG else s.at_api(m, p, q)
    def oauth_root(s, m, p, q): return auth.well_known(s, m, p, q) if tokens.CFG else s.at_root(m, p, q)   # the MCP connector's OAuth; off: the path map
    def connect(s, m, p, q): return connect_page.answer(s, m, p, q) if calls.CFG else s.at_api(m, p, q)   # the broker; off: the declared-route door
    def server_press(s, m, p, q): return connect_checks.press(s, m, p, q) if calls.CFG else s.at_root(m, p, q)   # a declared server press; off: the path map
    def at_root(s, m, p, q):
        """root-named public files, then the path map; last, a GET of one bare path segment (one_segment) answers what / answers"""
        try: return s.root_answer(m, p, q, s.path)
        except errors.Fail as f:
            qs = urlparse(s.path).query
            if f.status != 404 or not web_paths.one_segment(m, p, qs): raise
        return s.root_answer(m, "/", q, "/?" + qs if qs else "/")
    def root_answer(s, m, p, q, full):
        if p == "/" and not s.shell_map() and not web_paths.WEBAPP_ORIGIN:   # a brain with nothing installed says so at its root
            return s.shell(m, p, q, root=True)
        return s.shell(m, p, q, root=True) if p in s.shell_map() else s.by_path(p, full)

    def own_site(s):
        """a door whose auth is "session" (POST /v1/tool): no Authorization header at all (refused, not read as a bearer), Sec-Fetch-Site
        exactly same-origin (absent or "none" is refused), and, with sign-in on, this site's own Origin
        (session.same_site_write, the check session_caller runs on every cookie write). No sign-in: no cookie, 401 after."""
        return (s.headers.get("Authorization") is None and s.headers.get("Sec-Fetch-Site") == "same-origin"
                and (not config.CFG or signin_session.same_site_write(config.CFG, s)))

    SHELL_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.googleusercontent.com; "
                 "font-src 'self' data:; connect-src 'self'" + (" " + web_paths.PANEL_CONNECT_SRC if web_paths.PANEL_CONNECT_SRC else "") + "; frame-src 'self' blob: data:" + (" https://*." + web_paths.PAGES_HOST if web_paths.PAGES_HOST else "") + "; form-action 'self'; base-uri 'none'")   # img-src: + the person's picture

    def shell_map(s):
        """the declared shell ({served path: node id}: web.shell, landed on "all"); {} when nothing declares it"""
        return settings.seed()["shell"] or {}

    def shell(s, m, p, q=None, root=False):
        """the panel shell: the files the declaration web.shell names ({served path: node id}).
        /panel and every client route under it (no file extension) get the page; /panel/<file> gets that file; root=True: a
        public file the shell names from the root (its paths list). Served unsandboxed on this origin: every node web.shell names is
        held by the setup that declares it, landed on "all" by its admin; else 404."""
        mp = s.shell_map()
        if not mp: raise errors.Fail(404, "nothing is served here yet: no installed setup declares web.shell")   # fails closed, and says why
        key = p if root else "/panel" if p == "/app" else unquote(p).rstrip("/") or "/panel"   # the export names files like [[...rest]]
        nid = mp.get(key) or (None if root or re.search(r"\.[A-Za-z0-9]{1,6}$", key) else mp.get("/panel"))
        if not nid: raise errors.Fail(404, "no such path")
        ct, b, _ = records_bytes.get_bytes(None, transaction.U(nid)); csp = ("Content-Security-Policy", s.SHELL_CSP)
        if "/_next/static/" in key:                      # content-hashed names: kept for a year
            return s.send(200, raw=b, ctype=ct, headers=[csp, ("Cache-Control", "public, max-age=31536000, immutable")])
        # any other file here: the browser keeps it and revalidates on every load; unchanged bytes answer a bodyless 304.
        # The tag is the bytes' sha256, so new bytes answer 200 at once.
        # private: never kept by a shared cache.
        h = hashlib.sha256(b).hexdigest()
        tag = 'W/"%s"' % h[:32]   # weak: the same bytes go out gzip or plain
        v = ((q or {}).get("v") or [""])[0]
        if 12 <= len(v) <= 64 and h.startswith(v):
            # a link that names the bytes' own sha256 (?v=<at least 12 hex of it>) can never name other bytes, so the
            # file is kept for a year with no revalidation, like /_next/static/ (a document that links its files this way loads them
            # with no round trip at all). Any other v, or none: as below.
            return s.send(200, raw=b, ctype=ct, headers=[csp, ("Cache-Control", "public, max-age=31536000, immutable"), ("ETag", tag)])
        hd = [csp, ("Cache-Control", "private, no-cache"), ("ETag", tag)]
        if tag in [t.strip() for t in (s.headers.get("If-None-Match") or "").split(",")]:
            return s.send(304, raw=b"", ctype=ct, headers=hd)
        s.send(200, raw=b, ctype=ct, headers=hd)

    def by_path(s, p, full):
        """a public path declared on "all" (web.path:<path>) is the operator's web page: never served on this origin, it answers 302
        to the operator's webapp origin (web_site.W), or 404 when that origin is not running or nothing declares the path."""
        web_paths.web_target(p, full)
        if not web_paths.WEBAPP_ORIGIN: raise errors.Fail(404, "no such path")
        return s.send(302, raw=b"", ctype="text/plain", headers=[("Location", web_paths.WEBAPP_ORIGIN + full)])

    def dev(s, m, p, q=None):
        """Dev stand only (DEV_MOCK_SIGNIN=1): mocked sign-in, in place of the real sign-in page."""
        if not dev_signin.DEV or not caller_tokens.SIGNER: raise errors.Fail(404, "no such path")
        if p == "/dev/signin" and m == "GET":
            # linked from nowhere: pick a person, get a mock-signed token, hand it to the shell the way its shim reads it
            # (sessionStorage brain.token -> /api/auth/me answers signed in), then open /panel.
            return s.send(200, raw=dev_signin.DEV_SIGNIN.encode(), ctype="text/html; charset=utf-8", headers=[("Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'")])
        if p == "/dev/people" and m == "GET":
            people = dev_signin.dev_people()
            return s.send(200, {"dev_stand": True, "people": people})
        if p == "/dev/token" and m == "POST":
            sub = transaction.U(s.jbody().get("sub"), "sub")
            return s.send(200, {"dev_stand": True, "token": caller_tokens.mint(caller_tokens.SIGNER, caller_tokens.SIGNER_PQ, sub, 8 * 3600)})
        raise errors.Fail(404, "no such path")
