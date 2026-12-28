"""Which record answers a web address, and the headers its page is sent with."""

import base64
import json
import os
import re
from urllib.parse import parse_qsl, urlparse

from core.api.records import settings
from core.api.records import writers
from core.api.request import errors
from core.api.request import transaction

# The panel page may also open sockets to these exact origins (BRAIN_PANEL_CONNECT_SRC: space-separated wss:// origins, no path,
# no wildcard; anything else is dropped). Empty: connect-src stays 'self'. For a package's page that shows an outside service's live
# view over a socket; the core names no service itself.
PANEL_CONNECT_SRC = " ".join(o for o in os.environ.get("BRAIN_PANEL_CONNECT_SRC", "").split()
                             if re.fullmatch(r"wss://[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+(:[0-9]{1,5})?", o))


# The host pages of people are shown at, each at an address of its own: <the page's id, 32 hex>.<this host> (BRAIN_PAGES_HOST; empty: off).
# Another site than the panel's, so a page can neither read the panel's storage nor set a cookie for it; pages_apart checks it at start.
PAGES_HOST = os.environ.get("BRAIN_PAGES_HOST", "").strip().lower()


def pages_apart(pages, panel):
    """refuses to start when the pages' host is no plain name, or is one site with the panel's (the last two names are the same)"""
    if not pages: return
    if not HOST.match(pages) or len(pages) > 200: raise SystemExit("refused: BRAIN_PAGES_HOST must be a plain host name, not %r" % pages)
    if pages.split(".")[-2:] == (urlparse(panel).hostname or "").split(".")[-2:]:
        raise SystemExit("refused: BRAIN_PAGES_HOST must be another site than the panel's; %s is not" % pages)


def page_host(host):
    """True for the address of a page: one label of 32 hex digits before PAGES_HOST. Whether such a page exists is not said: the answer
    is the same empty room for every id, and the panel, which reads as the person looking, puts the page in it"""
    label, _, rest = (host or "").partition(".")
    return bool(PAGES_HOST) and rest == PAGES_HOST and re.fullmatch(r"[0-9a-f]{32}", label) is not None


def web_route(method, path, caller=None, body=None, token=None):
    """a webapp /api/* call answered from its declaration (web.route:<METHOD path>, landed on "all"), never from code here.
    An entry is {answer: a fixed {status, body}}; `signed_out` is the answer with no caller, else 404. Nothing declared runs:
    an entry with anything else, a {script} included, is 404 (the landing refuses one already). -> (status, json-able body)"""
    e = (settings.seed().get("routes") or {}).get("%s %s" % (method, path))
    if not isinstance(e, dict): return 404, {"error": "no such path"}
    if not caller:
        a = e.get("signed_out")
        return (a.get("status", 200), a.get("body")) if isinstance(a, dict) else (404, {"error": "no such path"})
    if isinstance(e.get("answer"), dict): return e["answer"].get("status", 200), e["answer"].get("body")
    return 404, {"error": "no such path"}          # no entry runs code (a {script} entry is 404)


def local_path(v):
    """a redirect target of the dev sign-in, on this origin only: an absolute path of plain characters, never //host; else /"""
    return v if isinstance(v, str) and re.fullmatch(r"/(?!/)[A-Za-z0-9/_.?=&%-]{0,199}", v) else "/"

SELF_API = ""   # set in app.main: brain-api's own main origin; nothing in the API reads it
WEBAPP_ORIGIN = ""   # set in app.main: the operator's webapp origin (web_site.W), "" when it is not running


SEGMENT = re.compile(r"/[a-z0-9][a-z0-9-]{0,39}")
SEGMENT_QUERY = ("v",)   # the query keys / reads: ?v=<sha256 prefix>, its immutable copy


def one_segment(m, p, query):
    """True for a GET or HEAD of exactly one path segment of lower-case letters, digits and hyphens (1-40, not starting with a
    hyphen) whose query names only what / reads. Reached only after every route and file has answered 404, so nothing served is
    ever shadowed; any such segment, with no list kept here."""
    if m not in ("GET", "HEAD") or not SEGMENT.fullmatch(p): return False
    return all(k in SEGMENT_QUERY for k, _ in parse_qsl(query, keep_blank_values=True))


def web_target(p, full):
    """a public path -> the node id its declaration (web.path:<path>, landed on "all") names, or 404"""
    mp = settings.seed().get("paths") or {}
    nid = mp.get(full) or mp.get(p) or mp.get(p.rstrip("/") + "/index.html")   # full: an exact URL with its query
    if not nid: raise errors.Fail(404, "no such path")
    return transaction.U(nid)


HOST = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


def web_host(host):
    """a package's web host: the declaration web.host:<host> = {paths: {path: node id}} a setup landed on "all". None: not declared, or
    one of the brain's own hosts (the panel's origin; the landing refuses own_hosts). Read from settings.declared(): one read every
    DECL_TTL_S, never a read per unknown name."""
    if not isinstance(host, str) or not HOST.match(host) or len(host) > 253: return None
    if settings.PANEL_ORIGIN and urlparse(settings.PANEL_ORIGIN).hostname == host: return None
    v = settings.declared().get("web.host:" + host)
    if not isinstance(v, dict) or not isinstance(v.get("paths"), dict): return None
    return {"host": host, "paths": v["paths"]}


def by_owner(nid, owner):
    """True when node nid's current revision was written by the host's owner, or by a holder of change on / member of it (a group
    owner); read as "all", so a node not shared with everyone is never served"""
    with transaction.tx(transaction.ALL) as c:
        r = c.execute("SELECT by FROM node WHERE id = %s AND core_may_see(id) AND core_ended_at(id) IS NULL", (nid,)).fetchone()
    if not r: raise errors.Fail(404, "no such path")
    return str(r[0]) == owner or writers.writer_kept(str(r[0]), owner)


def host_target(h, p, full):
    """a path on a declared host -> the node its map names (the full path, the path, then <path>/index.html), else 404. Every id
    in the map is held by the setup that declared the host (the landing checked it)"""
    for t in (full, p, p.rstrip("/") + "/index.html"):
        nid = h["paths"].get(t)
        if isinstance(nid, str): return transaction.U(nid)
    raise errors.Fail(404, "no such path")


def host_bytes(nid):
    """a declared host's node, read as "all" (only what is shared with everyone): -> (content type, bytes, csp, etag), the etag
    "<id>.<rev>" of the bytes served (public.v1); 404 when it is not shared or has ended"""
    with transaction.tx(transaction.ALL) as c:
        r = c.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_see(id) AND core_ended_at(id) IS NULL", (nid,)).fetchone()
    if not r: raise errors.Fail(404, "no such path")
    etag = '"%s.%s"' % (nid, r[1])
    try:
        d = json.loads(r[0])
        if isinstance(d, dict) and isinstance(d.get("content"), str):
            csp = d.get("csp") if isinstance(d.get("csp"), str) and "\n" not in d["csp"] and "\r" not in d["csp"] else None
            raw = base64.b64decode(d["content"]) if d.get("encoding") == "base64" else d["content"].encode()
            return d.get("content_type") or "text/plain; charset=utf-8", raw, csp, etag
    except ValueError: pass
    return "text/plain; charset=utf-8", r[0].encode(), None, etag

COOKIE = "vx_dev_session"
HOST_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self' data:; "
            "connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; base-uri 'none'")   # a published host: fixed, no inline script (public.v1)
WEB_CSP_FALLBACK = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-src 'none'; form-action 'self'; base-uri 'none'"
