"""Who may ask for a connector's sign-in: registered clients, and clients named by their own document."""

import json
import re
import time
import urllib.parse

from core.api import ports
from core.api.oauth import tokens
from core.api.request import context

CLAUDE = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
CHATGPT = ("https://chatgpt.com/connector_platform_oauth_redirect",)     # ChatGPT's and the Codex app's
REDIRECTS = CLAUDE + CHATGPT                                           # the default list of exact redirects


def redirect_ok(cfg, r):
    """an allowed client redirect: exactly one of BRAIN_MCP_REDIRECTS, or a loopback http one (127.0.0.1, [::1] or localhost, any port
    and path, no query, fragment or userinfo; RFC 8252 § 7.3)"""
    if not isinstance(r, str) or len(r) > 512: return False
    if r in cfg["redirects"]: return True
    try: u = urllib.parse.urlsplit(r); _ = u.port            # the port parses, or ValueError
    except ValueError: return False
    return u.scheme == "http" and u.hostname in ("127.0.0.1", "::1", "localhost") and not u.query and not u.fragment and "@" not in u.netloc \
        and all(c.isprintable() and c not in " \\" for c in r)


def registered(r, regs):
    """r is one of the registered redirects: exactly, or (RFC 8252 § 7.3) a loopback http one that differs only in its port, and is held
    itself to the checks of a registration"""
    if not isinstance(r, str): return False
    if r in regs: return True
    if not redirect_ok({"redirects": ()}, r): return False
    u = urllib.parse.urlsplit(r)
    for g in regs:
        try: v = urllib.parse.urlsplit(g); _ = v.port
        except ValueError: continue
        if v.scheme == "http" and v.hostname == u.hostname and (v.path or "/") == (u.path or "/") and v.query == u.query: return True
    return False


def client_of(cfg, cid):
    """a client_id -> its registration {r: [redirect URIs], n: name}, or None: a Client ID Metadata Document (an https URL with a path,
    fetched under cimd()'s fence: how claude.ai's connector names itself), else a client_id we issued at /register (a seal)"""
    if is_cimd(cid):
        d = cimd(cid)
        return d if d and all(redirect_ok(cfg, r) for r in d["r"]) else None
    d = tokens.unseal(cfg, "c", cid)
    if not d or not isinstance(d.get("r"), list) or not d["r"] or not all(redirect_ok(cfg, r) for r in d["r"]): return None
    return d


def why_none(cid):
    """the word a client_of that gave None is logged by: from what client_of kept, nothing is fetched again"""
    if not is_cimd(cid): return "unknown_client"
    hit = CIMD_CACHE.get(cid)
    return "return_address" if hit and hit[0] > time.time() and hit[1] else "description_not_read"


# ---- Client ID Metadata Documents (draft-ietf-oauth-client-id-metadata-document), fixed rules ----------
# A client_id that is an https URL with a path IS the registration: fetched, checked to name itself, cached. Fetching a URL a stranger
# hands us is an SSRF primitive, so: https on 443 only; the host resolved here and EVERY address public (no private, loopback, link-local,
# CGNAT, multicast, reserved; IPv4-mapped judged by its IPv4); the connection pinned to the validated address (no second DNS answer);
# 5 s, 10 KB, no redirect followed, status 200 only; client_id in the document == the URL; public clients only (none is the
# document's own method, or among its methods). Cached max-age (1 h default, 24 h cap).
CIMD_TIMEOUT, CIMD_MAX, CIMD_TTL, CIMD_TTL_MAX = 5, 10 * 1024, 3600, 86400
CIMD_CACHE: dict = {}   # client id -> (until, its document, or None for a refusal kept a minute); at most CIMD_MOST
CIMD_MOST, FETCH_MINUTE = 1000, 30
FETCHED: list = []      # when this process fetched a document it did not hold, in the last minute
FETCH = None            # tests: a function (url, address) -> (status, headers, body bytes); None: the pinned https GET below


def is_cimd(cid):
    if not isinstance(cid, str) or not cid.startswith("https://") or len(cid) > 2048: return False
    try: u = urllib.parse.urlsplit(cid); port = u.port
    except ValueError: return False
    return bool(u.hostname) and len(u.path) > 1 and not u.fragment and "@" not in u.netloc and port in (None, 443)


def public(a):
    """True only for an address on the open internet (request/context.py)"""
    return context.public(a)


def pinned_get(url, addr):
    """GET url over TLS to exactly addr (certificate and SNI checked against the URL's host); -> (status, headers, body)"""
    u = urllib.parse.urlsplit(url)
    target, sockets = (u.path or "/") + ("?" + u.query if u.query else ""), []
    try:
        status, headers, r = ports.wired().open_web.get(addr, u.hostname, target, {"Accept": "application/json", "User-Agent": "Brain-OAuth/1.0"}, CIMD_TIMEOUT, sockets)
        return status, headers, r.read(CIMD_MAX + 1)
    finally:
        for x in sockets: x.close()


def _cimd_addrs(cid):
    host = urllib.parse.urlsplit(cid).hostname
    try: addrs = ports.wired().open_web.addresses(host) if FETCH is None else ["93.184.216.34"]
    except (OSError, UnicodeError): return None
    if not addrs or not all(public(a) for a in addrs): return None
    return addrs


def _cimd_doc(cid, addr):
    """fetch and check the metadata document -> (document, headers) or None"""
    try: status, hdrs, body = (FETCH or pinned_get)(cid, addr)
    except Exception: return None
    if status != 200 or len(body) > CIMD_MAX: return None
    try: d = json.loads(body)
    except ValueError: return None
    if not isinstance(d, dict) or d.get("client_id") != cid: return None
    red = d.get("redirect_uris")
    if not isinstance(red, list) or not 1 <= len(red) <= 10 or not all(isinstance(x, str) for x in red): return None
    am, ms = d.get("token_endpoint_auth_method", "none"), d.get("token_endpoint_auth_methods_supported")
    if am != "none" and not (isinstance(ms, list) and "none" in ms): return None     # public: none is its method, or among its methods
    return d, hdrs


def cimd(cid):
    """the metadata document at cid -> {r: redirect_uris, n: client_name}, or None (any refusal); cached"""
    now = time.time()
    with tokens.LOCK:
        hit = CIMD_CACHE.get(cid)
        if hit and hit[0] > now: return hit[1]
        FETCHED[:] = [t for t in FETCHED if now - t < 60]
        if len(FETCHED) >= FETCH_MINUTE: return None                 # strangers' ids fetch no more than this a minute
        FETCHED.append(now)
    addrs = _cimd_addrs(cid)
    got = _cimd_doc(cid, addrs[0]) if addrs else None
    if got is None: return keep(cid, now, now + 60, None)
    d, hdrs = got
    red = d.get("redirect_uris")
    m = re.search(r"(?:^|[,\s])max-age\s*=\s*(\d+)", hdrs.get("cache-control") or "", re.I)
    ttl = min(int(m.group(1)), CIMD_TTL_MAX) if m and int(m.group(1)) > 0 else CIMD_TTL
    out = {"r": red, "n": "".join(c for c in str(d.get("client_name") or "")[:80] if c.isprintable()), "cimd": True}
    return keep(cid, now, now + ttl, out)


def keep(cid, now, until, out):
    """caches cid's answer until `until`; when CIMD_MOST are held, the one that ends soonest goes -> out"""
    with tokens.LOCK:
        for k in [k for k, v in CIMD_CACHE.items() if v[0] < now]: del CIMD_CACHE[k]
        if len(CIMD_CACHE) >= CIMD_MOST: del CIMD_CACHE[min(CIMD_CACHE, key=lambda k: CIMD_CACHE[k][0])]
        CIMD_CACHE[cid] = (until, out)
    return out
