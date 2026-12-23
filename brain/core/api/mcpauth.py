"""mcpauth.py · the MCP connector's sign-in (23 Nov 2026). The MCP authorization flow (MCP spec 2025-06-18 / 2025-11-25: OAuth 2.1 with
PKCE S256, RFC 9728 protected-resource metadata, RFC 8414 / OIDC discovery, RFC 7591 dynamic client registration), backed by the core's
own Google sign-in (signin.py: the same Google client, the same callback, the same admission). No second Google app, no second key.

What it adds, all under /api/oauth/ (a path the edge already forwards) and on /mcp:
  * GET  /api/oauth/protected-resource                       RFC 9728 metadata for the resource <origin>/mcp; /mcp's 401 names it
  * GET  /api/oauth/.well-known/oauth-authorization-server    the authorization server's metadata (issuer <origin>/api/oauth);
    GET  /api/oauth/.well-known/openid-configuration          the same document (the discovery path a client tries for a path issuer)
  * POST /api/oauth/register    RFC 7591: a public client (no secret); its client_id is a seal of its redirect URIs, nothing is stored
  * GET  /api/oauth/authorize   PKCE S256 required; the person signs in with Google (account chooser), state prefix vxm_ on the shared
                                callback /api/auth/callback/google; the code (120 s, one use per process) goes to the client's redirect
  * POST /api/oauth/token       authorization_code (PKCE checked) and refresh_token grants; a 1 h access token, a 30-day refresh token
  * POST /api/oauth/revoke      RFC 7009: ends the token's grant (access and refresh) in this process; always 200
  * GET /.well-known/oauth-protected-resource[/mcp], /.well-known/oauth-authorization-server[/api/oauth] and
    /.well-known/openid-configuration/api/oauth: the same documents at the root paths a client probes without a 401 (the edge must forward them)
  * a client_id may also be a Client ID Metadata Document URL (claude.ai's connector and Claude Code name themselves this way):
    fetched under fixed rules (https:443, public addresses only, pinned, 5 s, 10 KB, no redirects), cached max-age
  * POST /mcp with Authorization: Bearer vxa.<seal>: the token's person is the caller, with the agent claim "connector" (the same
    refusals as a browser session: no vouch, no limits, releases or caps, nothing landed on "all"). The token is read on /mcp only.
Who may connect: exactly who may sign in to the panel (signin.admitted), re-checked on every call and every refresh, so taking an
address off BRAIN_GOOGLE_ALLOW cuts its connector at once. Which clients: redirect URIs on BRAIN_MCP_REDIRECTS (default Claude's two
callbacks and ChatGPT's one) or a loopback http redirect (RFC 8252, a native client such as Claude Code). Tokens: HMAC seals with a
key derived from the sign-in key (signin.configure k_mcp); ending every connector at once = a new BRAIN_MCP_EPOCH or a new key. Nothing
here logs a code, state, token, cookie, secret or address.
"""
import hashlib, hmac, http.client, ipaddress, json, re, secrets, socket, ssl, threading, time, urllib.parse, uuid

S = None          # the server module
CFG = None        # configure()'s answer; None: off (it needs Google sign-in)
AGENT = "connector"
PREFIX = "/api/oauth"
STATE_PREFIX = "vxm_"
CLAUDE = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
CHATGPT = ("https://chatgpt.com/connector_platform_oauth_redirect",)     # ChatGPT's and the Codex app's
REDIRECTS = CLAUDE + CHATGPT                                           # the default list of exact redirects
CODE_SECONDS, ACCESS_SECONDS, REFRESH_SECONDS, MAX_SECONDS = 120, 3600, 30 * 86400, 90 * 86400
STATE_COOKIE = ("__Host-brain-mcp", "brain-mcp")      # (https, loopback): its own Lax cookie, so a panel sign-in at the same time is untouched
LOCK = threading.Lock()
USED: dict = {}         # codes and states already used (this process), until they would have expired
SCOPE = "brain"


def configure(signin_cfg, env=None):
    """-> the settings, or None when Google sign-in is off. Unsafe redirect settings refuse the start."""
    import os
    if not signin_cfg: return None
    E = (env if env is not None else os.environ).get
    if (E("BRAIN_MCP_OAUTH") or "1").strip() == "0": return None
    red = [x.strip() for x in (E("BRAIN_MCP_REDIRECTS") or ",".join(REDIRECTS)).split(",") if x.strip()]
    for r in red:
        u = urllib.parse.urlsplit(r)
        if u.scheme != "https" or not u.hostname or u.query or u.fragment or "@" in u.netloc or "*" in r:
            raise SystemExit("refused: every BRAIN_MCP_REDIRECTS entry is one exact https URL (no query, fragment, userinfo or wildcard)")
    o = signin_cfg["origin"]
    return {"origin": o, "issuer": o + PREFIX, "resource": o + "/mcp", "redirects": red, "k": signin_cfg["k_mcp"], "g": signin_cfg["mgen"],
            "cookie": STATE_COOKIE[0] if signin_cfg["secure"] else STATE_COOKIE[1], "secure": signin_cfg["secure"]}


# ---- pure ----------------------------------------------------------------------------------------------------------------------
def seal(cfg, t, d): return S.signin.seal(cfg["k"], dict(d, t=t, g=cfg["g"]))


def unseal(cfg, t, v):
    d = S.signin.unseal(cfg["k"], v) if isinstance(v, str) and 0 < len(v) <= 4096 else None
    if not d or d.get("t") != t or d.get("g") != cfg["g"]: return None
    x = d.get("x")
    if x is not None and (not isinstance(x, int) or isinstance(x, bool) or x < time.time()): return None
    return d


def pkce_ok(verifier, challenge):
    """RFC 7636 S256: 43..128 unreserved characters, base64url(sha256(verifier)) == challenge"""
    if not isinstance(verifier, str) or not re.fullmatch(r"[A-Za-z0-9\-._~]{43,128}", verifier) or not isinstance(challenge, str): return False
    return hmac.compare_digest(S.signin.b64e(hashlib.sha256(verifier.encode()).digest()), challenge)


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
    """r is one of the registered redirects: exactly, or (RFC 8252 § 7.3) a loopback http one that differs only in its port"""
    if not isinstance(r, str): return False
    if r in regs: return True
    try: u = urllib.parse.urlsplit(r); _ = u.port            # the port parses, or ValueError
    except ValueError: return False
    if u.scheme != "http" or u.hostname not in ("127.0.0.1", "::1", "localhost"): return False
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
    d = unseal(cfg, "c", cid)
    if not d or not isinstance(d.get("r"), list) or not d["r"] or not all(redirect_ok(cfg, r) for r in d["r"]): return None
    return d


# ---- Client ID Metadata Documents (draft-ietf-oauth-client-id-metadata-document), fixed rules ----------
# A client_id that is an https URL with a path IS the registration: fetched, checked to name itself, cached. Fetching a URL a stranger
# hands us is an SSRF primitive, so: https on 443 only; the host resolved here and EVERY address public (no private, loopback, link-local,
# CGNAT, multicast, reserved; IPv4-mapped judged by its IPv4); the connection pinned to the validated address (no second DNS answer);
# 5 s, 10 KB, no redirect followed, status 200 only; client_id in the document == the URL; public clients only (none is the
# document's own method, or among its methods). Cached max-age (1 h default, 24 h cap). The chart already lets brain-api reach TCP 443
# on public addresses only (the Google sign-in egress).
CIMD_TIMEOUT, CIMD_MAX, CIMD_TTL, CIMD_TTL_MAX = 5, 10 * 1024, 3600, 86400
CIMD_CACHE: dict = {}
FETCH = None            # tests: a function (url, address) -> (status, headers, body bytes); None: the pinned https GET below


def is_cimd(cid):
    if not isinstance(cid, str) or not cid.startswith("https://") or len(cid) > 2048: return False
    try: u = urllib.parse.urlsplit(cid); port = u.port
    except ValueError: return False
    return bool(u.hostname) and len(u.path) > 1 and not u.fragment and "@" not in u.netloc and port in (None, 443)


def public(a):
    try: ip = ipaddress.ip_address(a)
    except ValueError: return False
    if ip.version == 6 and ip.ipv4_mapped: ip = ip.ipv4_mapped
    if ip.version == 6 and ip in ipaddress.ip_network("64:ff9b::/96"): ip = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not (ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10"))


def pinned_get(url, addr):
    """GET url over TLS to exactly addr (certificate and SNI checked against the URL's host); -> (status, headers, body)"""
    u = urllib.parse.urlsplit(url)
    class C(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection((addr, 443), CIMD_TIMEOUT)
            self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
    c = C(u.hostname, 443, timeout=CIMD_TIMEOUT)
    try:
        c.request("GET", (u.path or "/") + ("?" + u.query if u.query else ""), headers={"Accept": "application/json", "User-Agent": "Brain-OAuth/1.0"})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read(CIMD_MAX + 1)
    finally: c.close()


def _cimd_addrs(cid):
    host = urllib.parse.urlsplit(cid).hostname
    try: addrs = sorted({x[4][0] for x in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}) if FETCH is None else ["93.184.216.34"]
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
    with LOCK:
        hit = CIMD_CACHE.get(cid)
        if hit and hit[0] > now: return hit[1]
    addrs = _cimd_addrs(cid)
    if addrs is None: return None
    got = _cimd_doc(cid, addrs[0])
    if got is None: return None
    d, hdrs = got
    red = d.get("redirect_uris")
    m = re.search(r"(?:^|[,\s])max-age\s*=\s*(\d+)", hdrs.get("cache-control") or "", re.I)
    ttl = min(int(m.group(1)), CIMD_TTL_MAX) if m and int(m.group(1)) > 0 else CIMD_TTL
    out = {"r": red, "n": "".join(c for c in str(d.get("client_name") or "")[:80] if c.isprintable()), "cimd": True}
    with LOCK:
        for k in [k for k, v in CIMD_CACHE.items() if v[0] < now]: del CIMD_CACHE[k]
        CIMD_CACHE[cid] = (now + ttl, out)
    return out


REVOKED: dict = {}            # grant ids revoked in this process (until the grant's longest token would expire); like signin's sign-out


def revoked(g):
    """the grant ended here, or on any replica (a grant-revoked fact, signin.pair_revoked)"""
    if not isinstance(g, str): return False
    with LOCK:
        if g in REVOKED: return True
    return S.signin.pair_revoked(g)


def used_once(k, until):
    """True the first time k is seen in this process (kept until `until`), False after"""
    with LOCK:
        now = time.time()
        for x in [x for x, t in USED.items() if t < now]: del USED[x]
        if k in USED: return False
        USED[k] = until
        return True


def person_ok(cfg, d):
    """the token's person is still admitted, as signin.session_caller re-checks a cookie: an allow-list person (m absent or "a") by
    signin.admitted on its address, never the install root (step 72); an open person (m "c") while open sign-in is on, its
    address outside our domains (signin.open_person), on the invite list when sign-in is "invited", never the operator. An open
    person's calls run on an open person's budget (S.AGENT.limited), as its cookie's"""
    sc = S.signin.CFG
    if not sc: return None
    op, m = S.seedkeys.OPERATOR, d.get("m", "a")
    if m == "a":
        if not S.signin.admitted(sc, d.get("e"), d.get("hd")): return None
        if d.get("p") == op: return None                                    # step 72: nobody signs in as the install root
    elif m == "c":
        if not S.signin.open_person(sc, d.get("e")) or d.get("p") == op: return None   # open sign-in off since: every open token stops
        if not S.signin.invited(sc, d.get("e"), d.get("u")): return None             # "invited": off the list since: the token stops
    else: return None
    try: p = str(uuid.UUID(d.get("p")))
    except Exception: return None
    if d.get("k") and not S.signin.credential_live(d.get("k"), p): return None   # C17: an added sign-in's seals stop with its record
    if S.erased(p): return None                                         # an erased account's connector tokens stop at once
    if m == "c": S.AGENT.limited = p                                    # an open person's budget, as signin.session_caller (OPEN.v)
    return p


# ---- the bearer, read by server.H.caller on /mcp --------------------------------------------------------------------------------
def bearer_caller(token):
    """an access token we issued -> its person (still admitted), or None. A test token (m "t") -> its test person while its
    owner's credential lives (test_caller)"""
    cfg = CFG
    if not cfg or not token.startswith("vxa."): return None
    d = unseal(cfg, "at", token[4:])
    if not d or d.get("aud") != cfg["resource"] or revoked(d.get("gi")): return None
    if d.get("m") == "t": return test_caller(d)
    return person_ok(cfg, d) if d.get("m", "a") in ("a", "c") else None


def claims(token):
    """the claims of a live access token (bearer_caller already said yes on this request): what server.H.caller keeps as the
    request's credential (AGENT.cred), so the test-account doors can tell an owner's token from a test token"""
    return unseal(CFG, "at", token[4:]) if CFG and isinstance(token, str) and token.startswith("vxa.") else None


TEST_TOKEN_SECONDS = 3600        # review MED-2: sign-out and revoke are per process (2 replicas), so no test token outlives 1 h


def test_caller(d):
    """a test token -> its test person, or None: the id recomputes from its owner (signin.test_id), neither is erased, and the
    owner's credential it was sealed with still lives (signin.owner_bound: a revoked or expired connector token, a signed-out
    session, an owner no longer admitted end it at once). Its calls run on an open person's budget (AGENT.limited), as its cookie's"""
    t, n, p = d.get("w"), d.get("n"), d.get("p")              # w: the owner ("t" is the seal's own type field)
    if not (isinstance(t, str) and isinstance(n, str) and isinstance(p, str)) or p != S.signin.test_id(S.seedkeys.OPERATOR, t, n): return None
    o = d.get("o")
    if S.erased(p) or not isinstance(o, dict) or o.get("p") != t or not S.signin.owner_bound(o): return None
    if S.signin.test_e2e.marked(t, p): return None               # the owner's end-to-end test person: their own browser only
    S.AGENT.limited = p
    return p


def test_token(cfg, person, owner, n, o):
    """a test token for the test person `person` of `owner`, sealed with o (signin.owner_seal: the owner's credential, kept only
    as what owner_bound re-checks): -> (token, expiry). Its life: at most the owner credential's, at most TEST_TOKEN_SECONDS.
    Its own grant id, so POST /api/oauth/revoke ends it alone"""
    x = min(int(time.time()) + TEST_TOKEN_SECONDS, int(o["x"]))
    return "vxa." + seal(cfg, "at", {"p": person, "m": "t", "w": owner, "n": n, "o": o, "aud": cfg["resource"], "gi": secrets.token_urlsafe(12),
                                     "x": x, "s": secrets.token_urlsafe(12)}), x


def challenge(cfg, error=None):
    """the WWW-Authenticate header on /mcp's 401 (RFC 9728 § 5.1; RFC 6750 § 3)"""
    v = 'Bearer resource_metadata="%s%s/protected-resource", scope="%s"' % (cfg["origin"], PREFIX, SCOPE)
    return ("WWW-Authenticate", v + (', error="%s"' % error if error else ""))


# ---- the doors ------------------------------------------------------------------------------------------------------------------
JSON_HDR = [("Access-Control-Allow-Origin", "*"), ("Pragma", "no-cache")]


def answer(h, m, p, q):
    """server.H.oauth: every path under /api/oauth/"""
    cfg = CFG
    bad = S.signin.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": "invalid_request", "error_description": bad[1]}, headers=[("Connection", "close")])
    sub = p[len(PREFIX):]
    gets = {"/protected-resource": prm, "/.well-known/oauth-protected-resource": prm, "/.well-known/oauth-authorization-server": asm,
            "/.well-known/openid-configuration": asm, "/jwks": jwks, "/authorize": authorize}
    posts = {"/register": register, "/token": token, "/revoke": revoke}
    f = gets.get(sub) if m == "GET" else posts.get(sub) if m == "POST" else None
    if not f:
        if sub in gets or sub in posts: return h.send(405, {"error": "invalid_request", "error_description": "method not allowed"},
                                                     headers=[("Allow", "GET" if sub in gets else "POST")])
        return h.send(404, {"error": "no such path"})
    return f(cfg, h, q)


WELL_KNOWN = ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-authorization-server",
              "/.well-known/oauth-authorization-server/api/oauth", "/.well-known/openid-configuration/api/oauth")


def well_known(h, m, p, q):
    """server.H.oauth_root: the RFC 9728 / RFC 8414 root paths a client probes when it has not seen /mcp's 401 (Claude Code's `mcp login`
    does exactly this: /.well-known/oauth-protected-resource[/mcp], then the server's metadata). The same documents as under /api/oauth/."""
    bad = S.signin.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": "invalid_request", "error_description": bad[1]}, headers=[("Connection", "close")])
    return (prm if "protected-resource" in p else asm)(CFG, h, q)


def prm(cfg, h, q):
    return h.send(200, {"resource": cfg["resource"], "authorization_servers": [cfg["issuer"]], "bearer_methods_supported": ["header"],
                        "scopes_supported": [SCOPE], "resource_name": urllib.parse.urlsplit(cfg["resource"]).hostname or "brain"}, headers=JSON_HDR)


def asm(cfg, h, q):
    i = cfg["issuer"]
    return h.send(200, {"issuer": i, "authorization_endpoint": i + "/authorize", "token_endpoint": i + "/token", "registration_endpoint": i + "/register",
                        "jwks_uri": i + "/jwks", "scopes_supported": [SCOPE], "response_types_supported": ["code"], "response_modes_supported": ["query"],
                        "grant_types_supported": ["authorization_code", "refresh_token"], "code_challenge_methods_supported": ["S256"],
                        "token_endpoint_auth_methods_supported": ["none"], "authorization_response_iss_parameter_supported": True,
                        "client_id_metadata_document_supported": True, "revocation_endpoint": i + "/revoke",
                        "revocation_endpoint_auth_methods_supported": ["none"],
                        # OIDC discovery readers require these three; no id token is ever issued here (no openid scope)
                        "subject_types_supported": ["public"], "id_token_signing_alg_values_supported": ["none"]}, headers=JSON_HDR)


def jwks(cfg, h, q): return h.send(200, {"keys": []}, headers=JSON_HDR)


def body_of(h):
    """a POST body: form-encoded (RFC 6749) or JSON (RFC 7591), at most 16 KB -> dict, or None"""
    n = int(h.headers.get("Content-Length") or 0)
    if n > 16384: return None
    raw = h.rfile.read(n) if n else b""
    ct = (h.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    try:
        if ct == "application/json": d = json.loads(raw or b"{}")
        else:
            d = {}
            for k, v in urllib.parse.parse_qsl(raw.decode(), keep_blank_values=True, strict_parsing=bool(raw)):
                if k in d: return None                                   # a repeated parameter is refused (RFC 6749 § 3.1)
                d[k] = v
    except (ValueError, UnicodeDecodeError): return None
    return d if isinstance(d, dict) else None


def oerr(h, status, code, why): return h.send(status, {"error": code, "error_description": why}, headers=JSON_HDR)


def register(cfg, h, q):
    """RFC 7591: redirect_uris (each allowed), a public client; nothing is stored, the client_id carries the registration"""
    d = body_of(h)
    if d is None: return oerr(h, 400, "invalid_client_metadata", "the body is a JSON object")
    r = d.get("redirect_uris")
    if not isinstance(r, list) or not 1 <= len(r) <= 5 or not all(isinstance(x, str) for x in r):
        return oerr(h, 400, "invalid_redirect_uri", "redirect_uris: one to five URLs")
    if not all(redirect_ok(cfg, x) for x in r): return oerr(h, 400, "invalid_redirect_uri", "a redirect URI this brain does not serve")
    am = d.get("token_endpoint_auth_method", "none")
    if am != "none": return oerr(h, 400, "invalid_client_metadata", "token_endpoint_auth_method: none (a public client, PKCE)")
    gt = d.get("grant_types", ["authorization_code", "refresh_token"])
    if not isinstance(gt, list) or not set(gt) <= {"authorization_code", "refresh_token"}: return oerr(h, 400, "invalid_client_metadata", "grant_types")
    name = "".join(c for c in str(d.get("client_name") or "")[:80] if c.isprintable())
    now = int(time.time())
    cid = seal(cfg, "c", {"r": r, "n": name, "i": now, "s": secrets.token_urlsafe(9)})   # each registration its own id
    return h.send(201, {"client_id": cid, "client_id_issued_at": now, "redirect_uris": r, "client_name": name, "token_endpoint_auth_method": "none",
                        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "scope": SCOPE}, headers=JSON_HDR)


def page(h, status, why):
    body = ("<!doctype html><meta charset=utf-8><title>Connect</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
            "<h1>We could not connect</h1><p>%s</p></body>" % why)
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8", headers=S.signin.OWN)


def back(redirect, params):
    return redirect + ("&" if "?" in redirect else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})


def authorize(cfg, h, q):
    f = S.signin.first
    cl = client_of(cfg, f(q, "client_id"))
    if not cl: return page(h, 400, "This connector is not registered here.")
    red = f(q, "redirect_uri") or (cl["r"][0] if len(cl["r"]) == 1 else None)
    if not registered(red, cl["r"]): return page(h, 400, "The connector's return address does not match its registration.")
    st = f(q, "state")
    def no(code, why): return h.send(302, raw=b"", ctype="text/plain", headers=S.signin.OWN + [("Location", back(red, {"error": code,
                                     "error_description": why, "state": st, "iss": cfg["issuer"]}))])
    if f(q, "response_type") != "code": return no("unsupported_response_type", "response_type=code")
    cc = f(q, "code_challenge")
    if f(q, "code_challenge_method") != "S256" or not isinstance(cc, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", cc):
        return no("invalid_request", "PKCE S256 is required")
    res = f(q, "resource")
    if res is not None and res.rstrip("/") != cfg["resource"]: return no("invalid_target", "the resource is %s" % cfg["resource"])
    if st is not None and len(st) > 512: return no("invalid_request", "state is at most 512 characters")
    sc = S.signin.CFG
    gstate, verifier, nonce = STATE_PREFIX + secrets.token_urlsafe(24), secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    to = S.signin.AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": sc["client_id"], "redirect_uri": sc["origin"] + "/api/auth/callback/google", "response_type": "code",
        "scope": "openid email profile", "state": gstate, "nonce": nonce, "prompt": "select_account",
        "code_challenge": S.signin.b64e(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
        | ({"hd": sc["hd"][0]} if len(sc["hd"]) == 1 and not sc.get("open") else {}))   # open sign-in: any Google account may choose (signin.start)
    ck = seal(cfg, "s", {"s": gstate, "v": verifier, "n": nonce, "c": f(q, "client_id"), "r": red, "cc": cc, "cs": st,
                         "x": int(time.time()) + S.signin.STATE_SECONDS})
    return h.send(302, raw=b"", ctype="text/plain", headers=S.signin.OWN + [("Location", to), cookie(cfg, ck, S.signin.STATE_SECONDS)])


def cookie(cfg, v, age):
    return ("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax%s" % (cfg["cookie"], v, age, "; Secure" if cfg["secure"] else ""))


def is_mine(q):
    """the shared Google callback carries a connector's state (vxm_): this module answers it"""
    v = q.get("state") or []
    return bool(CFG) and len(v) == 1 and v[0].startswith(STATE_PREFIX)


def callback(h, q):
    """GET /api/auth/callback/google with a vxm_ state: the person is who Google says, admitted like the panel's sign-in; a code goes
    to the client's own redirect"""
    cfg, f = CFG, S.signin.first
    bad = S.signin.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=S.signin.OWN + [("Connection", "close")])
    again = "The sign-in was not completed. Please start again from your connector."
    st = unseal(cfg, "s", S.signin.cookies(h).get(cfg["cookie"]) or "")
    gstate, code = f(q, "state"), f(q, "code")
    if not st or not isinstance(st.get("s"), str) or not gstate or not hmac.compare_digest(st["s"], gstate): return done(cfg, h, page(h, 403, again))
    if not used_once(st["s"], st["x"]): return done(cfg, h, page(h, 403, again))
    red = st.get("r")
    cl = client_of(cfg, st.get("c"))
    if not cl or not registered(red, cl["r"]): return done(cfg, h, page(h, 403, again))
    if f(q, "error") or not code:
        return done(cfg, h, redirect(h, back(red, {"error": "access_denied", "state": st.get("cs"), "iss": cfg["issuer"]})))
    person, addr, hd, k, mode, sub = S.signin.google_person(S.signin.CFG, code, st.get("v") or "", st.get("n") or "")
    if not person: return done(cfg, h, redirect(h, back(red, {"error": "access_denied", "error_description": addr or "sign-in refused",
                                                               "state": st.get("cs"), "iss": cfg["issuer"]})))
    c = seal(cfg, "code", dict({"p": person, "e": addr, "hd": hd, "k": k, "c": st["c"], "r": red, "cc": st["cc"], "a": int(time.time()),
                                "x": int(time.time()) + CODE_SECONDS, "s": secrets.token_urlsafe(16)}, **who(mode, sub)))
    return done(cfg, h, redirect(h, back(red, {"code": c, "state": st.get("cs"), "iss": cfg["issuer"]})))


def redirect(h, to): return (302, to)


def done(cfg, h, r):
    """send a callback answer, always dropping the connector's state cookie"""
    drop = cookie(cfg, "", 0)
    if isinstance(r, tuple): return h.send(302, raw=b"", ctype="text/plain", headers=S.signin.OWN + [("Location", r[1]), drop])
    return r


def who(mode, sub):
    """an open person's mode and Google subject, carried in its code and tokens (person_ok re-checks the invite list by it); nothing for the allow-list"""
    return {"m": "c", "u": sub} if mode == "c" else {}


def tokens(cfg, p, e, hd, c, a, gi, k=None, w=None):
    """gi: the grant id, minted at the code exchange and carried by every refresh; /revoke ends the grant (both tokens). w: who()"""
    now, w = int(time.time()), w or {}
    at = "vxa." + seal(cfg, "at", dict({"p": p, "e": e, "hd": hd, "k": k, "c": c, "aud": cfg["resource"], "gi": gi, "x": now + ACCESS_SECONDS, "s": secrets.token_urlsafe(12)}, **w))
    rt = "vxr." + seal(cfg, "rt", dict({"p": p, "e": e, "hd": hd, "k": k, "c": c, "a": a, "gi": gi, "x": min(now + REFRESH_SECONDS, a + MAX_SECONDS), "s": secrets.token_urlsafe(12)}, **w))
    return {"access_token": at, "token_type": "Bearer", "expires_in": ACCESS_SECONDS, "refresh_token": rt, "scope": SCOPE}


def _grant_code(cfg, h, d, cid):
    c = unseal(cfg, "code", d.get("code") or "")
    if not c or c.get("c") != cid or d.get("redirect_uri", c["r"]) != c["r"]: return oerr(h, 400, "invalid_grant", "the code is not valid")
    if not pkce_ok(d.get("code_verifier"), c.get("cc")): return oerr(h, 400, "invalid_grant", "the code verifier does not match")
    if not used_once("code:" + c["s"], c["x"]): return oerr(h, 400, "invalid_grant", "the code was used")
    if not person_ok(cfg, c): return oerr(h, 400, "invalid_grant", "this account is not admitted")
    return h.send(200, tokens(cfg, c["p"], c["e"], c["hd"], cid, c["a"], secrets.token_urlsafe(12), c.get("k"), who(c.get("m"), c.get("u"))), headers=JSON_HDR)


def _grant_refresh(cfg, h, d, cid):
    rt = d.get("refresh_token") or ""
    r = unseal(cfg, "rt", rt[4:]) if rt.startswith("vxr.") else None
    if not r or r.get("c") != cid or not isinstance(r.get("a"), int) or not isinstance(r.get("gi"), str) or revoked(r["gi"]):
        return oerr(h, 400, "invalid_grant", "the refresh token is not valid")
    if not person_ok(cfg, r): return oerr(h, 400, "invalid_grant", "this account is not admitted")
    return h.send(200, tokens(cfg, r["p"], r["e"], r["hd"], cid, r["a"], r["gi"], r.get("k"), who(r.get("m"), r.get("u"))), headers=JSON_HDR)


def token(cfg, h, q):
    d = body_of(h)
    if d is None: return oerr(h, 400, "invalid_request", "a form-encoded body, each parameter once")
    if d.get("client_secret"): return oerr(h, 401, "invalid_client", "a public client sends no secret")
    cid = d.get("client_id")
    if not client_of(cfg, cid): return oerr(h, 401, "invalid_client", "this client is not registered here")
    res = d.get("resource")
    if res is not None and res.rstrip("/") != cfg["resource"]: return oerr(h, 400, "invalid_target", "the resource is %s" % cfg["resource"])
    g = d.get("grant_type")
    if g == "authorization_code": return _grant_code(cfg, h, d, cid)
    if g == "refresh_token": return _grant_refresh(cfg, h, d, cid)
    return oerr(h, 400, "unsupported_grant_type", "authorization_code or refresh_token")


def revoke(cfg, h, q):
    """RFC 7009: an access or refresh token -> its grant ends (both tokens), here at once and on every replica within
    signin.PAIR_REVOKE_TTL s (a grant-revoked fact, as signin's sign-out). 200 whatever the token; 503 when the fact could not be
    written (RFC 7009 2.2.1: the client retries)."""
    d = body_of(h) or {}
    t = d.get("token") if isinstance(d.get("token"), str) else ""
    x = unseal(cfg, "at", t[4:]) if t.startswith("vxa.") else unseal(cfg, "rt", t[4:]) if t.startswith("vxr.") else None
    if x and isinstance(x.get("gi"), str) and (d.get("client_id") in (None, x.get("c"))):
        with LOCK:
            now = time.time()
            for k in [k for k, v in REVOKED.items() if v < now]: del REVOKED[k]
            REVOKED[x["gi"]] = now + MAX_SECONDS
        if not S.signin.pair_revoked(x["gi"]) and not S.signin.pair_signout(x["gi"], "grant-revoked"):
            return oerr(h, 503, "temporarily_unavailable", "revoked here; try again so every replica stops it")
    return h.send(200, {}, headers=JSON_HDR)
