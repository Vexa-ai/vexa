"""The operator's own web pages on their own origin."""

import json
from urllib.parse import parse_qs, urlparse

from core.api.records import bytes as records_bytes
from core.api.records import settings
from core.api.request import caller_tokens
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import session as dev_signin
from core.api.server import handler
from core.api.pages import page_room
from core.api.server import routes
from core.api.pages import web_paths

class W(handler.H):
    """The webapp origin: published hosts by their web.host declaration, else the operator's own web pages, served unsandboxed on their
    own origin (WEBAPP_PORT), separate from /panel's origin, which holds tokens. Serves only: declared web paths (web.path:<path>, read
    as "all"), the declared /api/* routes (web.route:<METHOD path>), and (DEV_MOCK_SIGNIN=1 only) /dev/signin, /dev/signout.
    Never /panel, /app, /v1, /mcp. The caller is the dev session cookie (HttpOnly) holding a stand-in signer token, verified like a
    Bearer token; outside the dev stand every request here is signed out."""
    server_version = "brain-api-webapp/0.2"

    def do_OPTIONS(s): s.send(404, {"error": "no such path"})

    def web_token(s):
        for part in (s.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == web_paths.COOKIE and v: return v
        return None

    def host(s):
        """the request's host name, lower case, without a port; '' when absent or not a plain name"""
        h = (s.headers.get("Host") or "").strip().lower()
        h = h.rsplit(":", 1)[0] if h.count(":") == 1 else h
        return h if web_paths.HOST.match(h) else ""

    def host_ask(s, m, p, q):
        """the edge's question before it asks for a certificate (on-demand TLS): is this host published? 200 yes, 404 no"""
        if m != "GET": raise errors.Fail(405, "GET only")
        if not web_paths.web_host((q.get("domain") or [""])[0].strip().lower()): raise errors.Fail(404, "no such host")
        return s.send(200, {"ok": True})

    def web_caller(s):
        # signed in only on the dev stand (its mock sign-in cookie); anywhere else this origin serves signed-out: no cookie is
        # honoured, so nothing here can act as a person
        if not dev_signin.DEV: return None
        t = s.web_token()
        return caller_tokens.verify(caller_tokens.PUB, t) if t else None

    def route(s, m):
        try:
            u = urlparse(s.path); p = u.path; q = parse_qs(u.query)
            if web_paths.page_host(s.host()): return s.page_room(m, p)      # nothing else is served at a page's address
            return getattr(s, (routes.pick(routes.WROUTES, m, p) or routes.WROOT).run)(m, p, q)
        except errors.Fail as f:
            s.send(f.status, dict({"error": f.msg}, **f.extra))
        except Exception as e:
            errors.log_fault("a page request", e); s.send(500, {"error": "server error"})

    def page_room(s, m, p):
        """the room of one page (page_room.py): the same bytes for every page, read from nothing and told nothing"""
        if m != "GET": raise errors.Fail(405, "GET only")
        if p != "/": raise errors.Fail(404, "no such path")
        return s.send(200, raw=page_room.document(settings.PANEL_ORIGIN).encode(), ctype="text/html; charset=utf-8", headers=page_room.headers(settings.PANEL_ORIGIN))

    def to_main(s, m, p, q):
        # never served here (the panel holds tokens and never shares an origin with the web pages): sent to the panel's
        # origin instead, so a web page's own link to it (e.g. the landing's "<dashboard>/mcp") lands where it lives
        if not settings.PANEL_ORIGIN: raise errors.Fail(404, "no such path")
        return s.send(308, raw=b"", ctype="text/plain", headers=[("Location", settings.PANEL_ORIGIN + s.path)])

    def web_api(s, m, p, q):
        if web_paths.web_host(s.host()): raise errors.Fail(404, "no such path")   # a declared host serves its map only, never the declared routes
        body = s.jbody() if m == "POST" else None
        r = web_paths.web_route(m, p, s.web_caller(), body, s.web_token())
        return s.send(r[0], r[1])

    def web_get(s, m, p, q):
        if m != "GET": raise errors.Fail(405, "GET only")
        return s.web_path(p, s.path)

    def web_path(s, p, full):
        """only nodes a declaration landed on "all" names (web.path:<path>) are served here, unsandboxed; anything else -> 404"""
        h = web_paths.web_host(s.host())
        try: nid = web_paths.host_target(h, p, full) if h else web_paths.web_target(p, full)   # a declared host by its map; else the declared paths
        except errors.Fail:
            # A Next RSC fetch (header RSC: 1: a <Link> prefetch or client navigation) of a page the map does not serve: the
            # web pages may link to pages that are not declared. 204 No Content, not a 404 and not a page: Next
            # reads a non-flight answer as "navigate the whole document", so a click still lands on the honest 404 of the real path,
            # and the prefetch is no error. A plain GET answers 404.
            if s.headers.get("RSC") == "1": return s.send(204, raw=b"", ctype="text/plain", headers=[("Cache-Control", "no-store")])
            raise
        if h:
            ct, b, csp, etag = web_paths.host_bytes(nid)          # id, revision and bytes in one read
            # public.v1: what a published host serves is fixed bytes, so a cache in front may keep it 60 s, then must ask again (an
            # unpublished node is gone from any cache within 60 s); the host's CSP is fixed (no inline script), a node's own csp only narrows it
            hd = [("Content-Security-Policy", web_paths.HOST_CSP)] + ([("Content-Security-Policy", csp)] if csp else []) + [
                  ("Cache-Control", "public, max-age=0, s-maxage=60, must-revalidate"), ("ETag", etag), ("Vary", "Accept-Encoding")]
            inm = [t.strip() for t in (s.headers.get("If-None-Match") or "").split(",")]
            if "*" in inm or etag in inm or "W/" + etag in inm:   # a cache that compressed may send the tag back weak
                return s.send(304, raw=b"", ctype=ct, headers=hd)
            return s.send(200, raw=b, ctype=ct, headers=hd)
        else:
            ct, b, csp = records_bytes.get_bytes(None, nid)          # read as "all": only what is shared with everyone
        s.send(200, raw=b, ctype=ct, headers=[("Content-Security-Policy", csp or web_paths.WEB_CSP_FALLBACK)])

    def webdev(s, m, p, q):
        if not dev_signin.DEV or not caller_tokens.SIGNER or web_paths.web_host(s.host()): raise errors.Fail(404, "no such path")
        if p == "/dev/signin" and m == "GET":
            nxt = web_paths.local_path(q.get("next", ["/"])[0])
            rows = "".join('<li><form method="post" action="/dev/signin"><input type="hidden" name="sub" value="%s"><input type="hidden" name="next" value="%s"><button>%s</button></form></li>'
                           % (x["id"], nxt, str(x.get("name") or x["id"]).replace("<", "&lt;")) for x in dev_signin.dev_people())
            html = ("<!doctype html><meta charset=utf-8><title>Dev sign-in (stand only)</title><h1>STAND ONLY — dev mock sign-in</h1>"
                    "<p>Not identity. Pick a person; an HttpOnly cookie with a stand-in signer token is set for this origin.</p><ul>%s</ul>" % rows)
            return s.send(200, raw=html.encode(), ctype="text/html; charset=utf-8")
        if p == "/dev/signin" and m == "POST":
            n = int(s.headers.get("Content-Length") or 0); raw = s.rfile.read(n).decode() if n else ""
            if (s.headers.get("Content-Type") or "").startswith("application/json"): sub = json.loads(raw or "{}").get("sub")
            else: sub = parse_qs(raw).get("sub", [None])[0]
            nxt = web_paths.local_path((json.loads(raw or "{}") if (s.headers.get("Content-Type") or "").startswith("application/json") else {k: v[0] for k, v in parse_qs(raw).items()}).get("next") or "/")
            tok = caller_tokens.issue(caller_tokens.SIGNER, transaction.U(sub, "sub"), 8 * 3600)   # the v1 form: a v2 bearer (about 4.6 KB) is over a browser's 4096-byte cookie
            return s.send(303, raw=b"", ctype="text/plain", headers=[("Location", nxt),
                          ("Set-Cookie", "%s=%s; HttpOnly; SameSite=Lax; Path=/; Max-Age=28800" % (web_paths.COOKIE, tok))])
        if p == "/dev/signout":
            return s.send(303, raw=b"", ctype="text/plain", headers=[("Location", "/"), ("Set-Cookie", "%s=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0" % web_paths.COOKIE)])
        raise errors.Fail(404, "no such path")
