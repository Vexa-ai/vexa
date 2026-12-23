"""signin.py · sign-in with OpenID Connect inside the core (sign-in goes INTO the core, so
production's brain is two programs, brain-edge and brain-api). Lifted from the reviewed sign-in program (services/signin/signin.py
and its two reviews), keeping every hardening it had, minus its second door: there is no second key and no pass-through. The
core sets its own session cookie, and the /v1 doors read it. Which provider: its declaration (provider.py; shared/deploy/signin/<id>.json,
outside the core), read at import (use): its doors, issuers, scope, picture host and environment names. Below, <ALLOW> is the setting
named by the declaration's env prefix and ALLOW (likewise <CLIENT_ID>, <SECRET_FILE>, <HD>, <OPERATOR>, <TOKEN_URL>, <TEST>).

What it adds to the core, and nothing else:
  * four paths on the main origin (server.ROUTES): GET /api/auth/providers, GET signin_path(), GET callback_path() (/api/auth/signin/<id>,
    /api/auth/callback/<id>), POST /api/auth/signout. Off (<CLIENT_ID> unset) they answer exactly as before this change (the declared-route door).
  * one more way to call (server.AUTH "session"): the cookie this module sets, read by server.H.caller for the /v1 doors whose auth is
    "required", never for /mcp, never for the optional bytes door, never when an Authorization header is sent.
Who may sign in (allow-list mode, always on): an account of the provider whose address is on <ALLOW>, verified by the provider (its verified claim is the boolean true), and whose
id token's domain claim (`hd`) names the address's own domain, which is on <HD>. Every admitted account is a person whose id is
derived from its subject alone, and its own person node is made, as that person, at its first sign-in. Step 72 (the operator is a role, not an account): nobody signs in as the install root (seedkeys.OPERATOR, the database's core_operator(): the seed
key space, the deploy tooling's and brain-api's own identity). <OPERATOR> is still read (it must be on <ALLOW>) but names no identity any more:
that address signs in as its own person, which a C17 attach may send to the person who holds the operator's role. The role is
membership of operator:group; its rights need a step-up (elevated(): a session signed in at signin_path()?elevate=1 with the
provider's fresh re-authentication, for FRESH_SECONDS), which server.tx marks on the transaction as core.elevated. An open session
steps up too (72.3) when its person is on the operator's invite list and a member of operator:group (open_may_step_up); while it is
stepped up its write fence and write budget are lifted (server.fenced), and nothing else of its open limits.
More providers (off by default; BRAIN_SIGNIN_PROVIDERS, provider.added): each provider the operator adds signs people in beside the
declared one, at its own signin_path and callback_path, through the same start, callback and checks, run with its own settings
(cfg["added"]; doors() names the provider of a settings dict). The state, the session and every seal made from it carry which provider
it was (`i`, the settings' tag), and are refused through any other. Its people are always open persons, with ids of their own
issuer (open_id): an address equal to someone else's joins nothing, no sign-in of it is added to a person (C17) or approves one,
it never steps up, and its word on an address is not the verified_email others act on. Admission: its domains, else the open sign-in mode.
The confirm origin and the MCP connector sign in with the declared provider alone.
Open sign-in (R31 §2.2; off by default, on with BRAIN_OPEN_SIGNIN=1): also any other account of the provider whose
address it verified, personal accounts included, except an address in a domain of <HD> (our own domains sign in only
through the allow-list, with the provider's `hd` proof). An open person is a person of its subject, never the operator; at its first
sign-in one write makes, as that person, its person node and its private group (key account-group:<person>, the person its only
member); then the operator makes its node budget (a Budget node keyed node-budget:<person> in the operator's namespace, meter "nodes",
limit BRAIN_OPEN_NODES; the core lets only the operator write a limit) and grants the person `see` on it (it reads its meter,
and holds no right there). Every node an open person makes after is counted there by server.budget, as the operator, in the open person's
own transaction; an open person with no budget makes no node (fail closed). An open person's id has its own namespace (open_id). New open persons are
limited per address (BRAIN_OPEN_RATE_ADDRESS sign-ins a minute) and in all (BRAIN_OPEN_RATE_MINUTE new persons a minute), in
this process: with N replicas the limits are N times these (N = brain-api replicas; 2 today). An open person's writes are budgeted too
(server.budget): BRAIN_OPEN_WRITES_DAY ops a UTC day, exact across replicas (a meter on its Budget node), and
BRAIN_OPEN_WRITES_MINUTE ops a minute in this process (N times across replicas); its request bodies are capped at
BRAIN_OPEN_BODY_CAP bytes (everyone else: server.BODY_MAX). BRAIN_OPEN_BUDGET=count (the default: limits ship switched off) counts
every op on the same meters and refuses none for count (server.COUNT_ONLY); limit, the operator's flag, refuses as before. The body
cap holds in both. Open sessions are refused by the connections broker
(connections.py) and never admitted on the confirm origin (its settings carry no open sign-in). An open session carries its mode (m: "c") and every request re-checks it, so turning the mode off (and the pods
restarting with it) ends every open session at once, whatever the session key; an allow-list session (m: "a") is checked only
against the allow-list, as before. The MCP connector (mcpauth.py) admits the allow-list only.
What a session may not do (the same refusals as a token with an `agent` claim; AGENT below): vouch, write limits, releases or caps,
land a node on "all". Sign and erase need the person's own signature over the content, which no cookie carries. A write (any method
but GET) needs this site's own Origin header and no Sec-Fetch-Site: cross-site.
Sessions: an HMAC-SHA256 seal with a key from BRAIN_SESSION_KEY_FILE (one key for every replica) and a generation made from that key
and BRAIN_SESSION_EPOCH (the chart passes the release revision), so every release ends every session at once; with no key file, a key
and a generation made fresh at each start (one process: a restart ends every session). Signed out: the cookie is dropped and its id
remembered by the process that served the sign-out, until it would have expired.
Nothing here logs a code, state, token, cookie, secret or address.
"""
import base64, hashlib, hmac, json, os, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request, uuid
import provider
import signin_config
import signin_session
import signin_callback
import signin_redeem
import signin_pair
import test_e2e
import own_delete

S = None     # the server module (server.py sets it)
CFG = None   # configure()'s answer; None: sign-in is off
AGENT = "browser"   # the `agent` claim a session's calls carry (server.AGENT): its refusals are the agent refusals

PROVIDER = None                  # the one provider (provider.P), its declaration read at import (use)
AUTH_URL = TOKEN_URL = None      # the provider's own doors, pinned (review C3): the id token is trusted because it comes straight
ISS = ()                         # from its token door over TLS (OIDC Core 3.1.3.7); ISS: the issuers its id tokens may name
PICTURE = None                   # a profile picture's address: https on the provider's own image host only
LOOPBACK = ("127.0.0.1", "localhost", "::1")
PERSON_NS = uuid.UUID("5b0c1d8e-3f47-5a21-9e6d-2c8b7f4a1e90")   # the issuer's subject -> person id: uuid5(PERSON_NS, "<operator>:<sub>")
LANDING = "/panel"
ORIGIN_ENV = "PANEL_ORIGIN"   # this site's own origin, the one setting server.main already reads
BODY_CAP = 65536
STATE_SECONDS = 600
OWN_CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
OWN = [("Content-Security-Policy", OWN_CSP), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")]
LOCK = threading.Lock()
USED, REVOKED = {}, {}  # type: ignore[var-annotated]   # state values already used (15 min), session ids signed out (until their expiry): this process only


def use(p):
    """sign in with provider p (provider.P): its doors, issuers and picture host become this module's AUTH_URL, TOKEN_URL, ISS and
    PICTURE, as they were when they were written here; its environment names are read by configure()"""
    global PROVIDER, AUTH_URL, TOKEN_URL, ISS, PICTURE
    PROVIDER, AUTH_URL, TOKEN_URL, ISS = p, p.auth_url, p.token_url, p.issuers
    PICTURE = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)*\.%s/[A-Za-z0-9._~/=+%%-]{1,2000}\Z" % re.escape(p.picture_host))


use(provider.load())


def signin_path(p=None): return "/api/auth/signin/" + (p or PROVIDER).id
def callback_path(p=None): return "/api/auth/callback/" + (p or PROVIDER).id


def doors(cfg):
    """the provider these settings sign in with: the one the operator added (provider.P), else the declared one with this module's doors"""
    return cfg.get("provider") or PROVIDER._replace(auth_url=AUTH_URL, token_url=TOKEN_URL, issuers=ISS)


def every(cfg): return (cfg, *(cfg.get("added") or {}).values())   # the settings of every provider people sign in with, the declared one first


def through(cfg, tag):
    """the settings of the provider a seal names (its `i`): cfg itself when it names none, None when no provider here has that tag"""
    return cfg if tag is None else next((v for v in every(cfg)[1:] if v["tag"] == tag), None)


def issuer_of(cfg):
    """the issuer that scopes these settings' subjects: an added provider's; None for the declared one, whose ids carry none"""
    return cfg["provider"].issuers[0] if cfg.get("tag") else None


def added_path(p):
    """p is the sign-in or callback path of a provider the operator added (server.H.auth_added)"""
    return bool(CFG) and any(p in (signin_path(doors(v)), callback_path(doors(v))) for v in every(CFG)[1:])


def configure(env=None):
    """-> the settings, or None when the provider's client id (its env prefix + CLIENT_ID) is unset. Any unsafe or incomplete setting
    raises SystemExit (start refused)."""
    E, V, name = (env if env is not None else os.environ).get, PROVIDER.var, PROVIDER.name
    cid = (E(V("CLIENT_ID")) or "").strip()
    if not cid:
        for k in (V("SECRET_FILE"), V("ALLOW"), V("HD"), V("OPERATOR"), "BRAIN_SESSION_KEY_FILE", "BRAIN_OPEN_SIGNIN", "BRAIN_SIGNIN_PROVIDERS"):
            if E(k): raise SystemExit("refused: %s is set but %s is not (%s sign-in is off without it)" % (k, V("CLIENT_ID"), name))
        return None
    origin, secure, loop = signin_config.cfg_origin(E, name)
    sf, hd, allow, op = signin_config.cfg_people(E, V)
    stepup = signin_config.cfg_stepup(E, V)
    tu = signin_config.cfg_door(E, V, name, loop)
    key, gen, mgen = signin_config.cfg_keys(E)
    secs = int(E("BRAIN_SESSION_SECONDS") or 12 * 3600)
    if not 300 <= secs <= 12 * 3600: raise SystemExit("refused: BRAIN_SESSION_SECONDS is 300..43200")
    opn, nodes, ra, rm, wday, wmin, bcap, bmode = signin_config.cfg_open(E)
    e2e = test_e2e.owner_of(E)                                          # the operator's Person (BRAIN_TEST_E2E_PERSON); None: off
    delay = own_delete.delay_of(E)                                      # a person's own delete waits this long (BRAIN_DELETE_DELAY_SECONDS)
    marker = own_delete.marker_of(E)                                    # the one Person whose own record marks fast deletes; None: none
    cfg = {"e2e_owner": e2e, "delete_delay": delay, "delete_marker": marker, "open": opn in ("1", "invited"), "invited_only": opn == "invited", "open_nodes": nodes, "rate_address": ra, "rate_minute": rm,
            "writes_day": wday, "writes_minute": wmin, "open_body": bcap, "count_only": bmode == "count",
            "client_id": cid, "secret_file": sf, "origin": origin, "secure": secure, "allow": allow, "hd": hd, "op": op, "stepup": stepup,
            "token_url": tu, "gen": gen, "seconds": secs,
            "k_state": hmac.new(key, b"state", hashlib.sha256).digest(), "k_session": hmac.new(key, b"session", hashlib.sha256).digest(),
            "k_mcp": hmac.new(key, b"mcp", hashlib.sha256).digest(), "mgen": mgen,
            "k_who": hmac.new(key, b"who-attest/v1", hashlib.sha256).digest(),   # who-attest: its own subkey, used for nothing else
            "session_cookie": "__Host-brain-session" if secure else "brain-session",
            "state_cookie": "__Host-brain-signin" if secure else "brain-signin",
            "owner_cookie": "__Host-brain-owner" if secure else "brain-owner"}
    return dict(cfg, added=signin_config.cfg_added(E, cfg))


# ---- pure ----------------------------------------------------------------------------------------------------------------------
def b64e(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def seal(k, d):
    raw = b64e(json.dumps(d, separators=(",", ":")).encode())
    return raw + "." + b64e(hmac.new(k, raw.encode(), hashlib.sha256).digest())


def unseal(k, v):
    try:
        raw, sig = v.split(".")
        if not hmac.compare_digest(sig, b64e(hmac.new(k, raw.encode(), hashlib.sha256).digest())): return None
        d = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        return d if isinstance(d, dict) else None
    except Exception: return None


SAFE_PATH = re.compile(r"/(?![/\\])[A-Za-z0-9\-._~/?=&%+,]*\Z")


def safe_callback(v):
    """review H2: only a path on this site -> the path or None. One leading "/", only letters, digits and - . _ ~ / ? = & % + , (no
    scheme, no backslash, "@", space or control character) and no "//"; the same after percent-decoding, as often as it changes (at
    most 4 layers, more is refused)."""
    if not isinstance(v, str) or not 0 < len(v) <= 512: return None
    d = v
    for _ in range(5):
        if not SAFE_PATH.match(d) or "//" in d or "\\" in d or any(ord(c) < 32 or ord(c) == 127 for c in d): return None
        try: n = urllib.parse.unquote(d, errors="strict") if "%" in d else d
        except UnicodeDecodeError: return None
        if n == d: return v
        d = n
    return None


def admitted(cfg, addr, hd):
    """an exact allowed address, in a domain of <HD>, whose id token's `hd` names that same domain (review C4: the provider is
    authoritative for a Workspace address only when `hd` names its domain; no `hd`, a personal account, is never admitted)"""
    if not isinstance(addr, str) or not isinstance(hd, str) or addr.count("@") != 1: return False
    a = addr.lower(); dom = a.split("@")[1]
    return a in cfg["allow"] and hd == dom and dom in cfg["hd"]


ADDRESS = re.compile(r"[^@\s\x00-\x1f\x7f]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+\Z")


def open_person(cfg, addr, hd=None):
    """open sign-in: on, and an address of a plain shape outside our own domains (<HD>: those sign in only through the
    allow-list, where the provider's `hd` proves the Workspace account; a consumer account bearing one of our addresses is never admitted;
    a subdomain of one of them counts as ours). An added provider with domains: an address in exactly one of them instead, named by its
    domain claim (hd) too where it declares one"""
    if not cfg.get("open") or not isinstance(addr, str) or len(addr) > 254: return False
    a = addr.lower(); d = a.split("@")[-1]
    if cfg.get("domains"): return bool(ADDRESS.match(a)) and d in cfg["domains"] and (not doors(cfg).domain_claim or hd == d)
    return bool(ADDRESS.match(a)) and not any(d == x or d.endswith("." + x) for x in cfg["hd"])   # an address in a subdomain of ours is ours too


INVITES_KEY = "signin:invited"   # the invite list: one node at this key in the operator's namespace (only the operator can make it)


def invited(cfg, addr, sub):
    """open sign-in "invited" (R31: before the switch, only us and the persons we invite): the address or the provider's subject is on
    the operator's invite list, read fresh on every call (no cache: taking someone off ends their session on their next request).
    The list is the node keyed signin:invited in the operator's namespace, body {"kind": "Invites", "addresses": [...],
    "subjects": [...]}, read as the operator and trusted only when its current revision was written by the operator (server.op_writer);
    it is the operator's alone (no grant: readable by nobody else). No list, an unreadable one, or any error: not invited.
    Mode "1" (everyone): always True. An added provider's subject is listed as "<issuer> <subject>": a bare one is the declared provider's."""
    if not cfg.get("invited_only"): return True
    iss = issuer_of(cfg)
    return listed(addr, "%s %s" % (iss, sub) if iss else sub)


def listed(addr, sub):
    """the address or the provider's subject is on the operator's invite list itself, whatever the open sign-in mode (invited's read).
    Step 72: an open person on the list may take an allow-list sign-in by C17 (attach_seen). Any fault: False"""
    try:
        op = S.seedkeys.OPERATOR
        with S.tx(op) as c:
            r = c.execute("SELECT body, by FROM node WHERE id = %s AND core_may_see(id)", (S.seedkeys.sid(INVITES_KEY),)).fetchone()
        if not r or not S.op_writer(r[1]): return False
        b = json.loads(r[0])
        if not isinstance(b, dict): return False
        adds = {a.strip().lower() for a in b.get("addresses") or [] if isinstance(a, str)} if isinstance(b.get("addresses"), list) else set()
        subs = {x for x in b.get("subjects") or [] if isinstance(x, str) and x} if isinstance(b.get("subjects"), list) else set()
        return (isinstance(addr, str) and addr.lower() in adds) or (isinstance(sub, str) and sub in subs)
    except Exception: return False


def mode_of(cfg, addr, hd, open_signin):
    """-> "a" (the allow-list), "c" (an open person, only where the caller takes open persons) or None"""
    if admitted(cfg, addr, hd): return "a"
    return "c" if open_signin and open_person(cfg, addr, hd) else None


RATE: dict = {}   # open person sign-ins in this process: ("a", address) and ("n",) -> [times in the last minute]


def writes_ok(cfg, person, n, count=False):
    """an open person's writes this minute, in this process: at most writes_minute ops (N times across N replicas); count (server.budget:
    count mode, BRAIN_OPEN_BUDGET=count) counts every op the same and refuses none"""
    with LOCK:
        now = time.time(); k = ("w", person)
        if len(RATE) > 100000:
            for x in [x for x, v in RATE.items() if not v or now - v[-1] > 60]: del RATE[x]
        v = [t for t in RATE.get(k, []) if now - t < 60]
        if len(v) + n > cfg["writes_minute"] and not count: RATE[k] = v; return False
        RATE[k] = v + [now] * n
        return True


def rate_ok(cfg, addr, new):
    """open person sign-ins: at most rate_address a minute per address; new persons at most rate_minute a minute in all (this process)"""
    with LOCK:
        now = time.time()
        for k in [k for k, v in RATE.items() if not v or now - v[-1] > 60]: del RATE[k]
        if len(RATE) > 100000: RATE.clear()
        keys = [(("a", addr), cfg["rate_address"])] + ([(("n",), cfg["rate_minute"])] if new else [])
        for k, lim in keys:
            RATE[k] = [t for t in RATE.get(k, []) if now - t < 60]
            if len(RATE[k]) >= lim: return False
        for k, _ in keys: RATE[k].append(now)
        return True


def open_id(operator, sub, iss=None):
    """an open person's person id: its own namespace (review #2), so an account that once signed in through the allow-list and later
    comes back as an open person (its domain off <HD>, an address renamed) is a new person with none of its old grants. iss: an added provider's issuer, in a namespace of its own (an issuer holds no
    space, so no two pairs of issuer and subject read the same)"""
    if iss: return str(uuid.uuid5(PERSON_NS, "issuer:%s %s %s" % (operator, iss, sub)))
    return str(uuid.uuid5(PERSON_NS, "open:%s:%s" % (operator, sub)))


def person_of(cfg, addr, sub, operator):
    """an admitted account: a person of its subject alone, <OPERATOR>'s address included (step 72: never the install root)"""
    p = str(uuid.uuid5(PERSON_NS, "%s:%s" % (operator, sub)))
    return None if p == operator else p


ERASE_GENERATIONS = 100000


def generation(person, n):
    """the sign-in's n-th person id: its own (n = 1), then uuid5(PERSON_NS, "<id>#<n>")"""
    return person if n == 1 else str(uuid.uuid5(PERSON_NS, "%s#%d" % (person, n)))


def after_erase(person):
    """the person id to sign in as: the account's own or, once that was erased (a tombstone, core/sql/13-erase.sql), the first id of
    its next generation that is not. So an erased account is never reused and a new sign-up starts empty. Only the generation signed
    in as is ever erased, so the erased ones are a prefix: a binary search finds the first live one in about 17 reads (a sign-in
    deleted again and again, as a fast-delete one is, keeps signing up). The install root is never signed in as (step 72): None.
    None past the bound."""
    if person == S.seedkeys.OPERATOR: return None
    if not S.erased(person): return person
    lo, hi = 1, ERASE_GENERATIONS + 1                 # generation lo is erased; the first live one is in (lo, hi]
    if S.erased(generation(person, hi)): return None
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if S.erased(generation(person, mid)): lo = mid
        else: hi = mid
    return generation(person, hi)


TOKEN_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")


def strict(h):
    """-> None, or (status, error) and the connection is to close: the request target is a path (origin-form, review L1), every
    header name is a token (review2 N1), exactly one Content-Length of digits or none (L2), no Transfer-Encoding at all (L2)"""
    if not h.path.startswith("/") or h.path.startswith("//"): return 400, "the request target must be a path"
    if any(not TOKEN_NAME.match(k) for k in h.headers.keys()): return 400, "a header name that is not a token"
    cls = h.headers.get_all("Content-Length") or []
    if len(cls) > 1 or (cls and not re.fullmatch(r"[0-9]{1,12}", cls[0])): return 400, "at most one Content-Length, of digits"
    if h.headers.get_all("Transfer-Encoding") is not None: return 400, "no Transfer-Encoding"
    return None


def cookies(h):
    """the request's cookies, name -> value (the last of a repeated name, as before). Each "name=value" pair on its own: one cookie this
    site did not set (a sibling app's JSON, a quote, a backslash, a space, a bare word) no longer drops every cookie after it, as
    SimpleCookie.load did silently. A browser sends a re-set cookie at its first creation's place and a new one last, so the owner
    stash (set at /api/auth/test/new) came after such a cookie and was lost while the session cookie before it was read: "back"
    answered 401 inside a test account. Values are never trusted here: every cookie this module reads is a seal (unseal)"""
    out = {}
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, eq, v = part.strip().partition("=")
        if eq and TOKEN_NAME.match(k): out[k] = v.strip()
    return out


def same_site_write(cfg, h):
    """a write carrying the cookie: this site's own Origin (browsers send it on every same-origin POST, PUT, DELETE fetch) and not
    marked cross-site. A missing Origin, "null" (an opaque-origin frame or bytes) or any other origin is refused"""
    return h.headers.get("Origin") == cfg["origin"] and h.headers.get("Sec-Fetch-Site") != "cross-site"


# ---- step 72: the operator's role holds its rights only stepped up ---------------------------------------------------------------
STEP_AUTH_AGE = 300   # the provider's proof of a re-authentication (auth_time, else iat: step_proof) at most this old when the step-up's code comes back
STEP_SKEW = 60        # seconds of clock difference with the provider allowed in a proof's time


def _when(c, k):
    v = c.get(k)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def step_proof(c, el=False, since=None):
    """the verified id token proves a re-authentication just now -> (True, "ok", facts) or (False, why, facts). facts: the presence
    and age of auth_time and iat, in seconds (no personal data), for the log line callback writes when a step-up is refused.

    1. auth_time present (OIDC Core 3.1.2.1, requested with max_age): it alone decides, as before: an integer of the last
       STEP_AUTH_AGE seconds, at most STEP_SKEW in the future. A stale auth_time is a refusal, never a fall back to iat.
    2. auth_time absent: the declared provider's id tokens do not carry it (its discovery document lists no auth_time in
       claims_supported and its auth door documents no max_age; 14 Dec 2026, a real password re-authentication gave no
       step-up), so with it case 1 never held and no step-up ever worked. Then iat stands for the sign-in, only when
       `el`: the callback's state was sealed by this server at start() with el=1, and start() sends every such sign-in with
       prompt=login and max_age=0 (the state is sealed server-side and bound to the callback's state parameter, so a browser cannot
       add el to a plain sign-in); iat of the last STEP_AUTH_AGE seconds, at most STEP_SKEW in the future, and not before the
       step-up began (`since`, the state's t, less STEP_SKEW). A token minted before the step-up began is never its proof.

    What case 2 proves, and what it does not. iat says the provider minted this token for our client just now, for this account, at
    the end of a sign-in this server began as a step-up; prompt=login is what has the provider require the password, and prompt
    travels in the browser's URL. So a thief holding the session cookie elsewhere still cannot step up (it needs the account's live
    provider session as well), but someone at the same browser with a live provider session could take prompt=login off the URL
    and step up without typing the password. auth_time (case 1) would close that, and nothing weaker than it is accepted where the
    provider sends it. That provider puts no signed re-authentication proof in its id token (no auth_time, amr or acr), so with it the
    choice is iat or no step-up at all; iat bounded to STEP_AUTH_AGE, after the step-up began, for a stamp that lasts
    FRESH_SECONDS and is never renewed, is chosen. No el (a plain sign-in) and no auth_time: no step-up."""
    if not isinstance(c, dict): return False, "no claims", {}
    now = int(time.time()); at, ia = _when(c, "auth_time"), _when(c, "iat")
    facts = {"auth_time": "absent" if at is None else "age %ds" % (now - at), "iat": "absent" if ia is None else "age %ds" % (now - ia)}
    if "auth_time" in c:
        if at is None: return False, "auth_time not an integer", facts
        return (True, "ok", facts) if now - STEP_AUTH_AGE <= at <= now + STEP_SKEW else (False, "auth_time stale", facts)
    if not el: return False, "no auth_time", facts
    if ia is None: return False, "no auth_time, no iat", facts
    if ia > now + STEP_SKEW: return False, "no auth_time, iat in the future", facts
    if ia < now - STEP_AUTH_AGE: return False, "no auth_time, iat stale", facts
    if isinstance(since, int) and not isinstance(since, bool) and ia < since - STEP_SKEW: return False, "no auth_time, iat before the step-up began", facts
    return True, "ok", facts


def stepped_up(c, el=False, since=None):
    """step_proof's verdict alone"""
    return step_proof(c, el, since)[0]


class StepState(list):
    """callback's `fresh` for provider_admit: a list (provider_admit appends stepped_up's verdict) that also carries what the state
    sealed (el: el in the state; since: its t) and, after provider_admit, step_proof's why and facts for the log"""
    def __init__(s, el, since): super().__init__(); s.el, s.since, s.why, s.facts = el, since, None, {}


def step_refused(fresh, mode, may):
    """the one log line of a step-up begun (el in the state) and not given: why, with no personal data (no address, subject or
    person): the provider's proof (step_proof's why, the presence and age of auth_time and iat), or the person's standing (an open
    session off the invite list, or not holding the operator's role: role_holder)"""
    if fresh != [True]: why = getattr(fresh, "why", None) or "no fresh re-authentication"
    elif mode == "c": why = may
    else: why = "mode %s may not step up" % mode
    f = getattr(fresh, "facts", {}) or {}
    print("signin: step-up begun, not given: %s (auth_time %s, iat %s, mode %s)" % (why, f.get("auth_time", "unknown"), f.get("iat", "unknown"), mode), flush=True)


def elevated(d, me):
    """server.H.caller: the sealed session fields d of this request's cookie (already live for me: session_caller) carry a live step-up
    stamp: a session of me, signed in directly (never a test person's, never paired with a code), whose sign-in at
    signin_path()?elevate=1 got the provider's fresh re-authentication (stepped_up) and sealed el = that sign-in + FRESH_SECONDS. The
    stamp is never renewed: a later request past it acts as a normal person; a new step-up is a new sign-in. The session is an
    allow-list one (m "a"), or (step 72.3) an open one (m "c") that may step up (open_may_step_up: on the operator's invite list and a
    member of its group, both read again on every request, so taking either away ends the step-up at once). The database decides
    the rest: core_is_operator holds only for a member of operator:group (step 72)"""
    if not isinstance(d, dict) or d.get("m") not in ("a", "c") or d.get("pp") or d.get("t") or d.get("i") or d.get("p") != me: return False
    el, x = d.get("el"), d.get("x")
    if not isinstance(el, int) or isinstance(el, bool) or not isinstance(x, int) or isinstance(x, bool) or not CFG: return False
    signed = x - CFG["seconds"]                                        # when this session was signed in (callback: x = then + seconds)
    if not time.time() < el <= signed + FRESH_SECONDS: return False
    return d["m"] == "a" or open_may_step_up(me, d.get("e"), d.get("u"))   # the open checks read the database: only for a live stamp


def open_may_step_up(p, addr, sub):
    """step 72.3: an open person p may step up only when the operator put its own address or subject on the invite list (listed), or its settings name p (named_stepup, 72.4b), and
    it is a member of the operator's group at any depth (role_holder). A self-signed-up person, not invited or not in the group, never
    does. Any fault: False (each check fails closed)"""
    return open_why(p, addr, sub) is None


def open_why(p, addr, sub):
    """open_may_step_up's checks in its order: None when it may, else which one refused (for step_refused's log line)"""
    if not isinstance(p, str): return "open_may_step_up false: no person"
    if not (named_stepup(p) or listed(addr, sub)): return "open_may_step_up false: not on the invite list or named"
    if not role_holder(p): return "open_may_step_up false: role_holder (not in the operator's group)"
    return None


def named_stepup(p):
    """step 72.4b: person p is one the operator's own settings name (cfg stepup, signin_config.cfg_stepup). Any fault: False"""
    return isinstance(p, str) and bool(CFG) and p.strip().lower() in (CFG.get("stepup") or [])


# ---- the session, read by server.H.caller ---------------------------------------------------------------------------------------
OPEN = threading.local(); OPEN.v = False   # session(): the last session read on this thread was an open person's


def session(cfg, h):
    """the live session behind the request's cookie, or None"""
    return session_value(cfg, cookies(h).get(cfg["session_cookie"]))


def session_value(cfg, v):
    """the live session a sealed cookie value carries, or None"""
    OPEN.v = False
    if not v: return None
    s = unseal(cfg["k_session"], v)
    if not s or s.get("g") != cfg["gen"] or not isinstance(s.get("x"), int) or isinstance(s.get("x"), bool) or s["x"] < time.time(): return None
    with LOCK:
        if s.get("s") in REVOKED: return None
    op, m = S.seedkeys.OPERATOR, s.get("m", "a")                       # a cookie from before open sign-in: the allow-list
    if not signin_session.mode_live(cfg, s, m, op): return None
    if s.get("pp") and pair_revoked(s.get("os")): return None           # signed in with a code: over once the approver signs out
    try: p = str(uuid.UUID(s.get("p")))
    except Exception: return None
    if S.erased(p): return None                                         # an erased account's cookies stop at once
    if s.get("k") and not credential_live(s.get("k"), p): return None   # C17: an added sign-in stops with its record
    OPEN.v = m in ("c", "t")                                            # a test person runs on an open person's budget
    return p


def session_caller(h):
    """server.H.caller, a /v1 door whose auth is "required", no Authorization header: -> the session's person, or None (no cookie or
    a dead one: the door answers 401). A request carrying a live cookie is parsed strictly; a write must come from this site."""
    cfg = CFG
    if not cfg or cfg["session_cookie"] not in (h.headers.get("Cookie") or ""): return None
    bad = strict(h)
    if bad: h.close_connection = True; raise S.Fail(*bad)
    me = session(cfg, h)
    S.AGENT.limited = me if me and OPEN.v else None   # server.budget: this open person's own nodes count, or are refused;
    # `limited` is the role-neutral mark of the same session: the broker doors read it (allow-list only), never a product word
    if me and h.command != "GET" and not same_site_write(cfg, h): raise S.Fail(403, "a write with the sign-in cookie needs this site's own Origin")
    return me


# ---- the four paths -------------------------------------------------------------------------------------------------------------


def answer(h, m, p, q):
    """server.H.auth: /api/auth/providers, signin_path(), callback_path(), /api/auth/signout"""
    cfg = CFG
    bad = strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=OWN + [("Connection", "close")])
    n = int(h.headers.get("Content-Length") or 0)
    if n > BODY_CAP: h.close_connection = True; return h.send(413, {"error": "too large"}, headers=OWN + [("Connection", "close")])
    if n: h.rfile.read(n)                                              # no path here reads a body
    want = {"/api/auth/signout": "POST", "/api/auth/test/new": "POST", "/api/auth/test/switch": "POST",
            "/api/auth/test/back": "POST", "/api/auth/test/delete": "POST", "/api/auth/delete/cancel": "POST"}.get(p, "GET")
    if p in ("/api/auth/test/enter", "/api/auth/delete") and m in ("GET", "POST"): want = m   # enter's page, then its press; delete: its state, then its start
    if m != want: return h.send(405, {"error": "%s only" % want}, headers=OWN + [("Allow", want)])
    if p == "/api/auth/test/enter" and m == "GET": return test_redeem(cfg, h, q)
    if p == "/api/auth/providers":
        return h.send(200, {x.id: {"id": x.id, "name": x.name, "type": x.type, "signinUrl": cfg["origin"] + signin_path(x),
                                   "callbackUrl": cfg["origin"] + callback_path(x)} for x in map(doors, every(cfg))}, headers=OWN)
    for v in every(cfg):
        if p == signin_path(doors(v)): return start(v, h, q)
        if p == callback_path(doors(v)): return callback(v, h, q)
    if p == "/api/auth/delete" and m == "GET": return own_delete_door(cfg, h, p, q, m)
    if not same_site_write(cfg, h): return h.send(403, {"error": "this needs this site's own Origin"}, headers=OWN)
    if p.startswith("/api/auth/test/"): return test_door(cfg, h, p, q)
    if p in ("/api/auth/delete", "/api/auth/delete/cancel"): return own_delete_door(cfg, h, p, q, m)
    return signin_session.signout(cfg, h)


# ---- test accounts ----------------------------------------------------------------------------------------------------------
TEST_SECONDS = 3600
TEST_MAKE_WRITES = 9               # the ops one make writes, counted on the owner's write rate (writes_ok)
TEST_SOURCE = "signin"
TEST_ENTER_SECONDS = 120           # a one-time enter link's life
# An owner's test people are found from the owner's own claim facts (every make claims n on the owner's node first), then those
# people's own facts, both read by node id. A read by fact kind alone scanned every fact under the read policy (~26 s at 6.4M facts),
# which timed out the make between its claim and its person.
CLAIMS_OF = ("SELECT body->>'n', at > now() - interval '2 minutes' FROM fact WHERE node = %(me)s::uuid AND source = %(src)s "
               "AND by = %(me)s::uuid AND body->>'kind' = 'test-account-claim'")
MADE_OF = ("SELECT f.node::text, f.body->>'n', f.at, EXISTS (SELECT 1 FROM fact e WHERE e.node = f.node AND e.source = 'erase') "
             "FROM fact f WHERE f.node = ANY(%(ids)s::uuid[]) AND f.source = %(src)s AND f.by = f.node "
             "AND f.body->>'kind' = 'test-account' AND f.body->>'owner' = %(me)s ORDER BY f.id")


def made_of(c, me):
    """-> (claims [(n, within the last 2 minutes)], made [(person, n, at, erased)]) of the owner `me`, through the cursor c"""
    claims = [(n, bool(fresh)) for n, fresh in c.execute(CLAIMS_OF, {"me": me, "src": TEST_SOURCE}).fetchall() if isinstance(n, str)]
    op = S.seedkeys.OPERATOR
    ids = sorted({test_id(op, me, n) for n, _ in claims})
    made = c.execute(MADE_OF, {"ids": ids, "src": TEST_SOURCE, "me": me}).fetchall() if ids else []
    return claims, [(str(p), n, a, bool(e)) for p, n, a, e in made]


def live_of(c, me):
    """live test people of an owner: each made one not erased, plus each claim of the last 2 minutes whose test person is not made yet"""
    claims, made = made_of(c, me)
    made_n = {n for _, n, _, _ in made}
    return len({n for _, n, _, e in made if not e} | {n for n, fresh in claims if fresh and n not in made_n})


def test_id(operator, owner, n):
    """a test person's id: uuid5 of "test:<owner>:<n>" in the open namespace. the provider's subjects are digits, so no account of it maps to
    it, and the switch recomputes it from the owner: nobody enters a person that was not made from their own id"""
    return open_id(operator, "test:%s:%s" % (owner, n))


def owner_session(cfg, h):
    """(owner, raw cookie, sealed fields) for a live session of the provider's sign-in (mode a or c), never a test person's (none of them owns test
    people); else (None, None, None)"""
    raw = cookies(h).get(cfg["session_cookie"])
    me = session_value(cfg, raw)
    d = unseal(cfg["k_session"], raw or "") if me else None
    if not me or not d or d.get("m") not in ("a", "c") or d.get("pp"): return None, None, None   # never a session signed in with a code
    return me, raw, d


def test_cookies(cfg, owner, owner_raw, owner_x, person, n, owner_s, sid=None):
    sess = seal(cfg["k_session"], {"g": cfg["gen"], "p": person, "e": "test+%s@test.invalid" % n, "hd": "", "m": "t", "t": owner, "n": n,
                                   "os": owner_s, "x": min(int(time.time()) + TEST_SECONDS, int(owner_x)), "s": sid or secrets.token_urlsafe(16)})
    return [cookie(cfg, cfg["session_cookie"], sess, TEST_SECONDS, "Strict"),
            cookie(cfg, cfg["owner_cookie"], owner_raw, max(0, int(owner_x - time.time())), "Strict")]


def test_door(cfg, h, p, q):
    """POST /api/auth/test/new: a fresh test person made by the signed-in owner, through the same writes a real sign-up makes
    (own_nodes, budget_nodes), with a test fact and change for its owner; the browser is switched into it.
    POST /api/auth/test/switch?person=<id>: back into a test person this owner made. POST /api/auth/test/back: the owner again.
    The owner's own session is stashed in a second cookie while inside; every entry is a fact on the test person."""
    if p == "/api/auth/test/back":
        raw = cookies(h).get(cfg["owner_cookie"])
        me = session_value(cfg, raw); d = unseal(cfg["k_session"], raw or "") if me else None
        if not me or not d or d.get("m") not in ("a", "c"):              # nothing to go back to: leave the test account anyway (both
            return h.send(401, {"error": "no owner session to go back to: sign in again", "url": cfg["origin"] + LANDING},   # cookies
                          headers=OWN + [cookie(cfg, cfg["session_cookie"], "", 0, "Strict"), cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])   # dropped), never stuck inside
        return h.send(200, {"person": me, "url": cfg["origin"] + LANDING}, headers=OWN + [
            cookie(cfg, cfg["session_cookie"], raw, max(0, int(d["x"] - time.time())), "Strict"), cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])
    if p == "/api/auth/test/enter": return test_redeem(cfg, h, q)
    me, raw, d = owner_session(cfg, h)
    if not me: return h.send(401, {"error": "sign in as yourself first: test accounts are made and entered from your own session"}, headers=OWN)
    if p == "/api/auth/test/new":
        st, tp, n = test_make(cfg, me, {"kind": "test-account-entered", "by": me, "made": True})
        if st != 201: return h.send(st, {"error": tp}, headers=OWN)
        name = first(q, "landing")
        if name: landing_kept(tp, name, door=True)                                 # as a new person's first sign-in keeps its name
        sid = secrets.token_urlsafe(16)                                  # the test person's session, the broker asked within it
        if test_e2e.qualifies(cfg, me, d): test_e2e.start(me, tp, n, sid)   # the operator's press only: its end-to-end account (test_e2e.py)
        return h.send(201, {"person": tp, "url": cfg["origin"] + LANDING}, headers=OWN + test_cookies(cfg, me, raw, d["x"], tp, n, d["s"], sid))
    if p == "/api/auth/test/switch":
        tp = first(q, "person")
        try: tp = str(uuid.UUID(tp or ""))
        except ValueError: return h.send(400, {"error": "person: a test account's id"}, headers=OWN)
        n = test_of(me, tp)
        if not n: return h.send(404, {"error": "no test account of yours with this id"}, headers=OWN)
        try: S.write(me, [{"op": "fact", "node": tp, "body": {"kind": "test-account-entered", "by": me}, "source": TEST_SOURCE}])
        except S.Fail: return h.send(503, {"error": "the entry could not be recorded"}, headers=OWN)
        account_nodes(tp, grant=False)                                   # as every sign-in: what a new account gets, the keys still missing (sandbox roll, 1 Dec 2026)
        return h.send(200, {"person": tp, "url": cfg["origin"] + LANDING}, headers=OWN + test_cookies(cfg, me, raw, d["x"], tp, n, d["s"]))
    if p == "/api/auth/test/delete": return test_delete(h, me, first(q, "person"))
    return h.send(404, {"error": "no such path"}, headers=OWN)


def test_delete(h, me, tp):
    """POST /api/auth/test/delete?person=<id>: one press from
    the owner's own session erases ONE test person that owner made, through the same core_erase_self a person's signed erase runs, as
    that test person. Only a live test person of this owner (test_of: its id recomputes from the owner and its n; a real person, the
    operator, someone else's test person or an erased one is 404). It leaves the erase receipt (source erase), so the test person's
    cookies and tokens stop at once and its slot under the Limits record's made_people is free. The act hash names the owner, the test person and the door;
    the owner's own node keeps a fact of it (the test person's own facts go with the erase). Never a real account's erase: that one
    stays signed by the person themselves (doors.erase)."""
    try: tp = str(uuid.UUID(tp or ""))
    except ValueError: return h.send(400, {"error": "person: a test account's id"}, headers=OWN)
    st, a = erase_test(me, tp, "test-delete")
    return h.send(st, a, headers=OWN)


def erase_test(me, tp, door):
    """the delete button's erase of the test person tp its owner `me` made (test_delete), and the hour's (test_e2e.sweep_once,
    door test-e2e-hour) -> (status, answer). An end-to-end test person's account ends first (test_e2e.end: its key
    now, the account's deletion asked; best effort, the hour ends both anyway)"""
    if not test_of(me, tp): return 404, {"error": "no test account of yours with this id"}
    act = json.dumps({"v": 1, "act": "erase", "who": tp, "by": me, "door": door, "at": int(time.time())}, sort_keys=True, separators=(",", ":"))
    ah = hashlib.sha256(act.encode()).hexdigest()
    try: S.write(me, [{"op": "fact", "node": me, "body": {"kind": "test-account-deleted", "person": tp, "hash": ah}, "source": TEST_SOURCE}])
    except S.Fail: return 503, {"error": "the delete could not be recorded"}
    test_e2e.end(me, tp)
    try:
        S.connections.erase_hooks(tp)                                    # as doors.erase_signed: no hook outlives its maker
        S.connections.erase_connections(tp)                              # nor a connection its holder
        with S.tx(tp) as c: r = c.execute("SELECT core_erase_self(%s)", (ah,)).fetchone()[0]
    except Exception: return 503, {"error": "the test account could not be deleted"}
    return 200, {"person": tp, "deleted": True, "receipt": r}


def start_sweep():
    """server.main, once CFG is set: the hour's sweep of end-to-end test people, when this deployment names the operator; and, while
    sign-in is on, the sweep of own deletes that are due (own_delete.py)"""
    test_e2e.S = S; own_delete.S = S
    if CFG: own_delete.sweeper(CFG)
    return test_e2e.sweeper(CFG)


def own_delete_door(cfg, h, p, q, m):
    """GET /api/auth/delete: this session's own delete, its state. POST /api/auth/delete?confirm=delete: start it. POST
    /api/auth/delete/cancel: cancel it while it is pending (own_delete.py: what may start it, and what then happens)"""
    own_delete.S = S
    raw = cookies(h).get(cfg["session_cookie"])
    me = session_value(cfg, raw)
    if not me: return h.send(401, {"error": "sign in first"}, headers=OWN)
    try:
        if m == "GET":
            st, due, quick, _ = own_delete.own_state(me)
            return h.send(200, dict(own_delete.answer(st, due, quick, me), person=me), headers=OWN)
        # Bind the confirmation to the original session person. A different
        # tab can replace the cookie between reading the state and posting.
        if "expect" in q and q["expect"] != [me]:
            return h.send(409, {"error": "session changed, reload before confirming"}, headers=OWN)
        why = own_delete.may(cfg, unseal(cfg["k_session"], raw or ""), me)
        if why: return h.send(why[0], {"error": why[1]}, headers=OWN)
        if p == "/api/auth/delete/cancel": st, a = own_delete.cancel(me)
        elif first(q, "confirm") != "delete": return h.send(400, {"error": "confirm=delete starts it"}, headers=OWN)
        else: st, a = own_delete.start(cfg, me, cfg["delete_delay"])
        return h.send(st, a, headers=OWN)
    except Exception as e:
        print("own-delete: the door failed (%s)" % type(e).__name__, flush=True)
        return h.send(503, {"error": "the delete could not be recorded; nothing was deleted"}, headers=OWN)


def test_make(cfg, me, made, rid=None, sent=None):
    """a fresh test person of the owner `me`, through the same writes a real sign-up makes (own_nodes, budget_nodes), with its test
    fact, change for its owner, and `made` (a fact the owner writes on it: how it was made). The cap (made_people live, from the Limits record, counted and
    claimed in one transaction under a per-owner lock, so parallel makes cannot pass it) and the owner's write rate are the one
    check of every door that makes one (the cookie door, POST /v1/test-account, the MCP tool). Both caps follow the operator's limits
    flag, as the open sign-in's do: in count mode (cfg count_only, the default: limits ship switched off) the Limits record is not
    read, every make is claimed and counted the same, and neither cap refuses; limit mode refuses past both, as before.
    -> (201, person, n), or (status, why, None)"""
    op, n = S.seedkeys.OPERATOR, secrets.token_hex(8)
    cnt, most = cfg["count_only"], None                                 # count mode: no cap (the operator's flag switches it on)
    if not cnt:
        try: most = S.limits.get("made_people")                        # the operator's Limits record; missing or invalid: refused
        except (S.limits.Missing, S.Fail) as e: return 503, "refused while the operator's limits are unreadable (%s)" % e, None
    try:      # count and claim in one transaction, under a per-owner lock (review T1 LOW a)
        with S.tx(me) as c:                                             # the owner sees every test person it made (it holds change)
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("test-new:" + me,))
            live = live_of(c, me)
            if most is None or live < most:   # the claim: a fact on the owner's own node, counted until its test person is made (or 2 minutes)
                c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)",
                          (me, json.dumps({"kind": "test-account-claim", "n": n}), TEST_SOURCE))
    except Exception: return 503, "busy, retry", None
    if most is not None and live >= most: return 429, "at most %d test accounts at once: delete one first" % most, None
    if not writes_ok(cfg, me, TEST_MAKE_WRITES, count=cnt): return 429, "too many test accounts made this minute", None
    tp = test_id(op, me, n)
    if not own_nodes(tp) or not budget_nodes(cfg, tp): return 503, "the test account could not be made", None
    account_nodes(tp, grant=False)                                       # what a new account gets (step 1a), as a sign-up; no Grant
    try:
        S.write(tp, [{"op": "fact", "node": tp, "body": {"kind": "test-account", "test": True, "owner": me, "n": n}, "source": TEST_SOURCE},
                     {"op": "link", "src": me, "dst": tp, "kind": "change"}])
        S.write(me, [{"op": "fact", "node": tp, "body": made, "source": TEST_SOURCE}], rid=rid, sent=sent)   # the receipt names the person
    except S.Fail: return 503, "the test account could not be made", None
    return 201, tp, n


def test_fact(reader, tp):
    """the first fact the person tp wrote on itself with this module's source, read as `reader`: its test-account fact, if tp is one"""
    try:
        with S.tx(reader) as c:
            r = c.execute("SELECT body FROM fact WHERE node = %s AND source = %s AND by = %s ORDER BY id LIMIT 1", (tp, TEST_SOURCE, tp)).fetchone()
    except Exception: return None
    b = r[0] if r else None
    b = json.loads(b) if isinstance(b, str) else b
    return b if isinstance(b, dict) and b.get("kind") == "test-account" and isinstance(b.get("owner"), str) and isinstance(b.get("n"), str) else None


def test_of(me, tp):
    """n of the live test person tp when `me` made it, else None. Its id recomputes from the owner (test_id): a test-account fact
    copied onto anyone else names no one"""
    b = test_fact(me, tp)
    if not b or b["owner"] != me or tp != test_id(S.seedkeys.OPERATOR, me, b["n"]) or S.erased(tp): return None
    return b["n"]


def test_list(me):
    """the owner's live test people, oldest first: [{person, n, at}]"""
    with S.tx(me) as c:
        _, made = made_of(c, me)
    rows = [(p, n, a) for p, n, a, e in made if not e]
    op = S.seedkeys.OPERATOR
    return [{"person": str(p), "n": n, "at": a.isoformat() if hasattr(a, "isoformat") else a} for p, n, a in rows
            if isinstance(n, str) and str(p) == test_id(op, me, n) and not S.erased(str(p))]


# ---- test people for a subagent, from the owner's own credential (POST /v1/test-account..., the MCP tools) ----------------
def owner_cred():
    """(owner, its credential) for this request's caller when it may make test people: a live session of the provider's sign-in, mode a or c
    (("s", the session's sealed fields)) or a connector access token ("c", its claims). Never a test person's credential (no test
    people of test people, no tokens or links from a test token), never a signed bearer (it has no id that can be revoked).
    Anything else: Fail 403"""
    k, d = getattr(S.AGENT, "cred", None) or (None, None)
    if k == "s" and isinstance(d, dict) and d.get("m") in ("a", "c") and not d.get("pp") and isinstance(d.get("s"), str) and isinstance(d.get("x"), int):
        return d["p"], ("s", d)
    if k == "c" and isinstance(d, dict) and d.get("m") is None and isinstance(d.get("gi"), str) and isinstance(d.get("x"), int):
        return d["p"], ("c", d)
    raise S.Fail(403, "test accounts are made from your own sign-in: your browser session or your connector token (never a test "
                      "account's credential, never a signed bearer)")


def owner_bound(o):
    """the owner credential a test token is sealed with, still live, from its ids alone (review LOW-1: no address, hd or subject in a
    token): a session not signed out (on any replica, pair_revoked) and of this release's generation (MED-1), an open person's only while open
    sign-in is on; a connector token's grant not revoked. The owner not erased, the credential not expired. An owner taken off the
    allow-list or the invite list is not seen here: its test tokens end at their expiry, 1 h at most (mcpauth.TEST_TOKEN_SECONDS)"""
    if not isinstance(o, dict) or not isinstance(o.get("x"), int) or o["x"] < time.time() or not isinstance(o.get("p"), str) or S.erased(o["p"]): return False
    if o.get("k") == "s":
        with LOCK:
            if o.get("s") in REVOKED: return False
        if not isinstance(o.get("s"), str) or pair_revoked(o["s"]): return False
        cfg = CFG
        if not cfg or o.get("g") != cfg["gen"]: return False           # review MED-1: a release ends it with every session
        return o.get("m") == "a" or (o.get("m") == "c" and (through(cfg, o.get("i")) or {}).get("open") and o["p"] != S.seedkeys.OPERATOR)
    if o.get("k") == "c":
        m = S.mcpauth
        return bool(m.CFG) and isinstance(o.get("gi"), str) and not m.revoked(o["gi"])
    return False


def owner_seal(kind, d):
    """what a test token keeps of its owner's credential: ids only, enough for owner_bound (review LOW-1), never the credential"""
    if kind == "s": return dict({"k": "s", "p": d["p"], "s": d["s"], "g": d["g"], "m": d["m"], "x": d["x"]}, **({"i": d["i"]} if d.get("i") else {}))
    return {"k": "c", "p": d["p"], "gi": d["gi"], "x": d["x"]}


def test_new(args, rid=None):
    """POST /v1/test-account and the MCP tool test_account_new: a fresh test person (the cookie door's cap, rate and id) and a test
    token for it; with args.person, a fresh token for one of the caller's own live test people instead (no person made). The
    token is sealed with the owner's credential: it ends with it (mcpauth.test_token)"""
    me, (kind, d) = owner_cred()
    cfg = CFG
    if not cfg or not S.mcpauth.CFG: raise S.Fail(503, "test accounts need sign-in")
    rid, _, sent = S.request(rid, False, args)                        # C3a: a resend under its id names the person it made
    k = None
    if rid:
        with S.tx(me) as c: k = S.replayed(c, rid, sent)
    tp = k[0]["node"] if k else args.get("person")
    if tp is not None:
        try: tp = str(uuid.UUID(tp))
        except (ValueError, TypeError, AttributeError) as exc: raise S.Fail(400, "person: a test account's id") from exc
        n = test_of(me, tp)
        if not n: raise S.Fail(404, "no test account of yours with this id")
        if test_e2e.marked(me, tp): raise S.Fail(403, "this test account is its owner's end-to-end one: only the owner's own browser enters it")
        made = False
    else:
        # the make's writes are this module's own fixed ones (the operator's budget limit among them), written exactly as the cookie
        # door writes them: outside the caller's agent claim and open mark, which are put back at once
        saved = (S.AGENT.v, S.AGENT.limited, getattr(S.AGENT, "rid", None))
        S.AGENT.v = S.AGENT.limited = S.AGENT.rid = None                  # the make's own writes take no id: only its last one, below
        try: st, tp, n = test_make(cfg, me, {"kind": "test-account-token", "by": me, "made": True}, rid, sent)
        finally: S.AGENT.v, S.AGENT.limited, S.AGENT.rid = saved
        if st != 201: raise S.Fail(st, tp)
        made = True
    tok, x = S.mcpauth.test_token(S.mcpauth.CFG, tp, me, n, owner_seal(kind, d))
    if not made:
        try: S.write(me, [{"op": "fact", "node": tp, "body": {"kind": "test-account-token", "by": me}, "source": TEST_SOURCE}], rid=rid, sent=sent)
        except S.Fail as exc: raise S.Fail(503, "the token could not be recorded") from exc
    return dict({"person": tp, "token": tok, "expires": x}, **({"replayed": True} if k else {}))


def test_accounts():
    """GET /v1/test-accounts and the MCP tool test_accounts: the caller's own live test people (from its own credential)"""
    me, _ = owner_cred()
    return {"accounts": test_list(me)}


def k_enter(cfg): return hmac.new(cfg["k_session"], b"test-enter", hashlib.sha256).digest()   # its own key: never a session's seal


def test_enter(person, rid=None):
    """POST /v1/test-account/<id>/enter and the MCP tool test_account_enter: a one-time link on this site that puts a browser
    already signed in as this owner inside its test person (test_redeem). TEST_ENTER_SECONDS, one use, never past the owner's
    credential"""
    me, (kind, d) = owner_cred()
    S.request(rid, False, None)                                         # the id is checked; nothing is written here, so nothing is kept
    cfg = CFG
    if not cfg: raise S.Fail(503, "test accounts need sign-in")
    try: tp = str(uuid.UUID(person))
    except (ValueError, TypeError, AttributeError) as exc: raise S.Fail(400, "person: a test account's id") from exc
    n = test_of(me, tp)
    if not n: raise S.Fail(404, "no test account of yours with this id")
    if test_e2e.marked(me, tp): raise S.Fail(403, "this test account is its owner's end-to-end one: only the owner's own browser enters it")
    x = min(int(time.time()) + TEST_ENTER_SECONDS, d["x"])
    t = seal(k_enter(cfg), {"g": cfg["gen"], "o": me, "p": tp, "n": n, "x": x, "j": secrets.token_urlsafe(16)})
    return {"person": tp, "url": cfg["origin"] + "/api/auth/test/enter?" + urllib.parse.urlencode({"t": t}), "expires": x}


def test_redeem(cfg, h, q):
    """/api/auth/test/enter?t=<link>: GET answers this site's page with one press (a POST of the same link from this site, so the
    browser's Strict session goes with it whatever page the link was opened from); POST (this site's Origin: answer() checked it)
    redeems it, once: only in a browser signed in as the link's owner (its session, or the owner session it stashed while inside a
    test account), it sets the test session exactly as /api/auth/test/switch does and lands on the panel. Not this owner: 403;
    used or expired: 410; not a link of ours: 403"""
    t = signin_redeem.redeem_link(cfg, q)
    if not t:
        return h.send(403, {"error": "not an enter link of this site"}, headers=OWN)
    gone = lambda: h.send(410, {"error": "this enter link was used or has expired: ask for a new one"}, headers=OWN)
    if t["x"] < time.time(): return gone()
    if h.command == "GET":
        if test_used(t): return gone()
        body = ("<!doctype html><meta charset=utf-8><title>Test account</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
                "<h1>Test account</h1><form method=post><button type=submit>Enter</button></form><p><a href='%s'>Back</a></p></body>" % LANDING)
        return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8", headers=OWN)
    me, raw, d = signin_redeem.redeem_owner(cfg, h)
    if not me or me != t["o"]: return h.send(403, {"error": "open this link in a browser signed in as the account that asked for it"}, headers=OWN)
    if test_of(me, t["p"]) != t["n"]: return h.send(404, {"error": "no test account of yours with this id"}, headers=OWN)
    if test_e2e.marked(me, t["p"]): return h.send(403, {"error": "this test account is its owner's end-to-end one: only the owner's own browser enters it"}, headers=OWN)
    try: used = signin_redeem.redeem_use(me, t)
    except Exception: return h.send(503, {"error": "busy, retry"}, headers=OWN)
    if used: return gone()
    account_nodes(t["p"], grant=False)                                   # as every sign-in: what a new account gets, the keys still missing
    return h.send(303, raw=b"", ctype="text/plain", headers=OWN + [("Location", cfg["origin"] + LANDING)] + test_cookies(cfg, me, raw, d["x"], t["p"], t["n"], d["s"]))


USED_SQL = "SELECT 1 FROM fact WHERE node = %s AND source = %s AND body->>'kind' = 'test-account-entered' AND body->>'j' = %s"


def test_used(t):
    """the link was redeemed already (read as its owner, who sees the entry facts on its test person)"""
    try:
        with S.tx(t["o"]) as c: return c.execute(USED_SQL, (t["p"], TEST_SOURCE, t["j"])).fetchone() is not None
    except Exception: return False


def cookie(cfg, name, value, age, same):
    """host-only (review L4: __Host- outside loopback), HttpOnly, Path=/, Secure outside loopback. The session is SameSite=Strict (no
    cross-site request carries it, top-level navigations included); the sign-in state is Lax (it must come back on the provider's redirect)"""
    return ("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=%s%s" % (name, value, age, same, "; Secure" if cfg["secure"] else ""))


def first(q, k):
    v = q.get(k) or [None]
    return v[0] if len(v) == 1 else None                                 # a repeated parameter counts as absent


def auth_request(cfg, state, nonce, verifier, prompt=None, max_age=None):
    """the provider's auth door, asked for a code to our callback_path(): its scope, our state and nonce, PKCE S256 of the verifier;
    prompt (the MCP connector's account chooser; "login" for a step-up) and max_age (a step-up: OIDC Core 3.1.2.1, the id token then
    carries auth_time where the provider honours it; not every one does: step_proof) after the nonce when given; the domain hint only with one domain and open sign-in off"""
    p = doors(cfg)
    q = {"client_id": cfg["client_id"], "redirect_uri": cfg["origin"] + callback_path(p), "response_type": "code",
         "scope": p.scope, "state": state, "nonce": nonce}
    if prompt: q["prompt"] = prompt
    if max_age is not None: q["max_age"] = str(int(max_age))
    q |= {"code_challenge": b64e(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
    if p.domain_hint and len(cfg["hd"]) == 1 and not cfg.get("open"): q[p.domain_hint] = cfg["hd"][0]
    return p.auth_url + "?" + urllib.parse.urlencode(q)


def start(cfg, h, q):
    state, verifier, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    add = {"a": 1} if first(q, "attach") == "1" else {}                     # C17: a sign-in to add, not to sign in with
    if not add and first(q, "elevate") == "1": add = {"el": 1}              # step 72: a step-up, the provider asked to re-authenticate
    if cfg.get("tag"):                                                      # an added provider: its state names it; no sign-in to add, no step-up
        if add.get("a"): return refuse(cfg, h, "This sign-in cannot be added to a person.")
        add = {"i": cfg["tag"]}
    to = auth_request(cfg, state, nonce, verifier, **({"prompt": "login", "max_age": 0} if add.get("el") else {}))
    st = seal(cfg["k_state"], {"g": cfg["gen"], "s": state, "v": verifier, "n": nonce, "cb": safe_callback(first(q, "callbackUrl")), "t": int(time.time())} | add)
    return h.send(302, raw=b"", ctype="text/plain", headers=OWN + [("Location", to), cookie(cfg, cfg["state_cookie"], st, STATE_SECONDS, "Lax")])


def refuse(cfg, h, why):
    body = ("<!doctype html><meta charset=utf-8><title>Sign-in</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
            "<h1>We could not sign you in</h1><p>%s</p><p><a href='%s'>Back</a></p></body>" % (why, LANDING))
    return h.send(403, raw=body.encode(), ctype="text/html; charset=utf-8", headers=OWN + [cookie(cfg, cfg["state_cookie"], "", 0, "Lax")])


def exchange(cfg, code, verifier):
    """the code for tokens at the provider's token door (no proxy, no redirect followed) -> the token answer, or None"""
    with open(cfg["secret_file"]) as f: secret = f.read().strip()          # read at each exchange: a rotated secret needs no restart
    data = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cfg["client_id"], "client_secret": secret,
                                   "code_verifier": verifier, "redirect_uri": cfg["origin"] + callback_path(doors(cfg))}).encode()
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k): return None
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    r = urllib.request.Request(cfg["token_url"], data=data, method="POST", headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with op.open(r, timeout=10) as f:
            if f.status != 200: return None
            d = json.loads(f.read(BODY_CAP + 1)[:BODY_CAP])
            return d if isinstance(d, dict) else None
    except (urllib.error.URLError, OSError, ValueError): return None


def step_stamp(fresh, mode, person, addr, sub, now):
    """the step-up stamp of a sign-in that asked for one (an open person may too): {"el": until}, or {} with the reason logged"""
    may = None if fresh != [True] or mode != "c" else open_why(person, addr, sub)
    if fresh == [True] and (mode == "a" or (mode == "c" and may is None)): return {"el": now + FRESH_SECONDS}
    step_refused(fresh, mode, may)
    return {}


def callback(cfg, h, q):
    again = "The sign-in was not completed. Please try again."
    st = unseal(cfg["k_state"], cookies(h).get(cfg["state_cookie"]) or "")
    state, code = first(q, "state"), first(q, "code")
    if signin_callback.state_bad(cfg, st, state, code, q) or signin_callback.state_used(st): return refuse(cfg, h, again)
    fresh = StepState(bool(st.get("el")), st.get("t"))
    person, addr, hd, mode, sub, k = provider_admit(cfg, code, st.get("v") or "", st.get("n") or "", open_signin=True, attach=bool(st.get("a")), fresh=fresh,
                                                    landing=landing_name(st.get("cb")))
    if st.get("a"): return attach_back(cfg, h, st, addr, hd, mode, sub, k)   # C17: nothing written for a sign-in to add
    if not person: return refuse(cfg, h, addr or again)
    now = int(time.time()); exp, sid = now + cfg["seconds"], secrets.token_urlsafe(16)
    el = step_stamp(fresh, mode, person, addr, sub, now) if st.get("el") else {}
    sess = seal(cfg["k_session"], dict({"g": cfg["gen"], "p": person, "e": addr, "hd": hd, "m": mode, "x": exp, "s": sid},
                                       **({"u": sub} if mode == "c" else {}), **({"k": k} if k else {}), **el, **({"i": cfg["tag"]} if cfg.get("tag") else {})))
    go = None if cfg.get("tag") else connect_next(person, sid, addr, hd, mode, sub)   # sign-in step 2: a Grant that waits is connected first, at the declared provider's own door
    return h.send(302, raw=b"", ctype="text/plain", headers=OWN + [("Location", go[0] if go else cfg["origin"] + (st.get("cb") if safe_callback(st.get("cb")) else LANDING)),
                  cookie(cfg, cfg["session_cookie"], sess, cfg["seconds"], "Strict"), cookie(cfg, cfg["state_cookie"], "", 0, "Lax")] + ([go[1]] if go else []))


def provider_person(cfg, code, verifier, nonce):
    """the provider's code -> (person, address, hd, k, mode, subject) for an admitted account, as signin.callback admits: the allow-list ("a"), or an
    open person ("c") while open sign-in is on (and, "invited", on the invite list); its own nodes made once; else (None, why or None,
    None, None, None). The MCP connector's sign-in (mcpauth.callback): it seals mode and subject, so mcpauth.person_ok re-checks the
    person the way session_caller re-checks a cookie."""
    r = provider_admit(cfg, code, verifier, nonce, open_signin=True)
    return r[:3] + r[5:] + r[3:5]


def provider_admit(cfg, code, verifier, nonce, open_signin, attach=False, fresh=None, landing=None):
    """the provider's code -> (person, address, hd, mode, subject) for an admitted account, its own nodes made once; else (None, why or
    None, None, None, None). Shared by the panel's sign-in (callback, open_signin=True) and the MCP connector's (provider_person): one set of checks,
    nothing written before the account is admitted. fresh: a list, given by the panel's callback only; stepped_up(claims) is appended."""
    c = signin_callback.id_claims(cfg, code, verifier, nonce)
    if c is None: return None, None, None, None, None, None
    if fresh is not None:
        ok, why, facts = step_proof(c, getattr(fresh, "el", False), getattr(fresh, "since", None))
        fresh.append(ok)
        if isinstance(fresh, StepState): fresh.why, fresh.facts = why, facts
    dc = doors(cfg).domain_claim                                          # the claim that proves the Workspace domain (review C4)
    addr, hd = c.get("email"), c.get(dc) if isinstance(c.get(dc), str) else ""
    if c.get("email_verified") is not True or not isinstance(addr, str): return None, "%s did not confirm this address." % doors(cfg).name, None, None, None, None
    mode = mode_of(cfg, addr, hd, open_signin)
    if mode == "c" and not invited(cfg, addr, c["sub"]): mode = None     # "invited" and not on the list: the same refusal as mode off
    if not mode: return None, "This account is not admitted.", None, None, None, None   # before anything is written
    addr = addr.lower()
    got = signin_callback.admit_person(cfg, c, addr, mode, attach)
    if got is None: return None, None, None, None, None, None
    person, k, bound = got
    if attach:                                                            # C17: a sign-in to add: checked as any, nothing written
        if not unused(cfg, mode, addr, c["sub"], k): return None, "This sign-in already has a person here.", None, None, None, None
        return None, addr, hd, mode, c["sub"], k
    return signin_callback.admit_written(cfg, c, person, addr, hd, mode, k, bound, landing=landing)


CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
EMAIL_OK = re.compile(r"[^@\s\x00-\x1f\x7f]{1,64}@[A-Za-z0-9.-]{1,253}")


def claims_profile(c):
    """the verified id token's `name`, `picture` (scope "profile") and verified `email` (scope "email"), each only in a plain shape: a name of 1-200 characters with no
    control character; a picture only as an https address on the provider's own image host (its picture_host). Anything else is left out."""
    out = {}
    n = c.get("name")
    if isinstance(n, str):
        n = " ".join(CONTROL.sub(" ", n).split())
        if 0 < len(n) <= 200: out["name"] = n
    u = c.get("picture")
    if isinstance(u, str) and len(u) <= 2048 and PICTURE.match(u): out["picture"] = u
    e = c.get("email")                                                   # 1 Dec 2026: the address the provider verified (scope "email"), lower-case
    if c.get("email_verified") is True and isinstance(e, str) and len(e) <= 254 and EMAIL_OK.fullmatch(e): out["email"] = e.lower()
    return out


def profile(person, c, fill=None):
    """the Person node's `name`, `picture` and `email`, from the verified id token, written as that Person: one merge edit of only the fields
    that are missing or differ, at the revision read (so a sign-in made it, and a later sign-in with a new name or picture changes it).
    Nothing when they already match, when the node is not a Person, or on any fault: it never refuses a sign-in and admits no one.
    fill: the sign-in was added to this person (C17): only fields that are missing are filled, so two sign-ins never undo each other."""
    want = claims_profile(c)
    if not want: return
    try:
        with S.tx(person) as x:
            r = x.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_change(id)", (person,)).fetchone()
        if not r: return
        b = json.loads(r[0])
        if not isinstance(b, dict) or b.get("kind") != "Person": return
        st = {k: v for k, v in want.items() if (not b.get(k) if fill else b.get(k) != v)}
        if st: S.write(person, [{"op": "edit", "id": person, "rev": r[1], "set": st}])
    except Exception: pass


def own_nodes(person):
    """a Person's own nodes, written as that Person, each only when missing: its Person node, then its own Group (keyed by the
    Person, the Person its first member) in one write. -> True when both exist. A Person node that is there
    answers 409; a group key that is there applies nothing (server.Existing), so no second member link is ever written."""
    for ops in ([{"op": "node", "id": person, "body": {"kind": "Person"}}],
                [{"op": "node", "key": "account-group:" + person, "body": {"kind": "Group", "name": "Account"}, "as": "g"},
                 {"op": "link", "src": person, "dst": "g", "kind": "member"}]):
        try: S.write(person, ops)
        except S.Fail as f:
            if f.status != 409: return False
    return True


def group_id(person):
    """the Person's own group, at its key in the Person's namespace"""
    return S.seedkeys.key_id(person, "account-group:" + person)


def operator_keyed(key):
    """the record the operator keyed `key` (its id; it may not be there). Keys are made here, not in the door (connections.py,
    binding.py name no key maker)"""
    return S.seedkeys.sid(key)


def grant_id(person, d):
    """the Person's Grant on the Connection the settings name: the key the worker reads (worker.grant_of), in the Person's namespace"""
    return S.seedkeys.key_id(person, "grant:%s:%s" % (d["connection"], d["automation"]))


def account_nodes(person, grant=True):
    """sign-in, at every sign-in, written as the Person, each write only when its key is missing (a key that is there applies nothing
    for its whole write: server.Existing). Step 1a: one write for each account.new declaration landed on "all" (connections.new_account): the
    node at the entry's key in the Person's own account group's key space, the rights the entry names, and its `in` links (file_in). Step 1:
    the Person's Grant on the Connection account.first_grant names (connections.first_grant), `change` on it for the broker's identity (it
    writes `active`), `see` on it and on the account group for the operator, and `see` on the Person node for the identity the Grant
    names (a declared Automation links the account record `about` the Person). Nothing declared, nothing written. A fault never refuses the
    sign-in: the next sign-in writes what is missing. grant=False: step 1a only (a test person: its Grant is its connect,
    which waits for slice C)."""
    import connections
    if not connections.CFG: return
    group = group_id(person)
    try: entries = connections.new_account()
    except Exception: entries = ()
    new_entries(person, entries)
    if not grant: return
    try:
        d = connections.first_grant()
        if not d:                                         # DoD A3: never silent; the sign-in itself still goes on
            print("signin: no Grant written for %s: first_grant unavailable (account.first_grant, broker_identity or core_broker_ok)" % person, flush=True)
            return
        exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + d["days"] * 86400))
        S.write(person, [{"op": "node", "key": "grant:%s:%s" % (d["connection"], d["automation"]), "as": "t",
                          "body": {"kind": "Grant", "connection": d["connection"], "person": person, "automation": d["automation"], "expires": exp}},
                         {"op": "link", "src": d["broker"], "dst": "t", "kind": "change"},
                         {"op": "link", "src": S.seedkeys.OPERATOR, "dst": "t", "kind": "see"},
                         {"op": "link", "src": S.seedkeys.OPERATOR, "dst": group, "kind": "see"},
                         {"op": "link", "src": d["automation"], "dst": person, "kind": "see"}])   # the account record's `about` link needs sight of the Person
        connections.grant_sight(person, d["connection"], d["automation"])   # its holder sees what it is a Grant on, while live
    except Exception: pass


def missing_entries(person, entries):
    """the entries whose node is missing for this Person, in one read as the Person: () unless its own node is a Person and its own
    group (key account-group:<person>, which sign-in writes) is there, and then only the entries whose keyed id is not a node yet
    (one `= ANY`). The worker's declared pass writes only these (new_entries). A fault reads as ()."""
    try:
        g = group_id(person)
        ids = {S.seedkeys.space_key_id(g, e["key"]): e for e in entries}
        with S.tx(person) as c:
            r = c.execute("SELECT body FROM node WHERE id = %s", (person,)).fetchone()
            there = {str(x[0]) for x in c.execute("SELECT id FROM node WHERE id = ANY(%s::uuid[])", ([g] + list(ids),)).fetchall()}
        b = json.loads(r[0]) if r else None
        if not (isinstance(b, dict) and b.get("kind") == "Person" and g in there): return ()
        return [e for i, e in ids.items() if i not in there]
    except Exception: return ()


def new_entries(person, entries):
    """step 1a for one Person, as that Person: each entry's node at its key in the Person's own group's key space, the rights it
    names and its `in` links (connections.filer), one write each, create-only (a key that is there applies nothing: server.Existing).
    Sign-in and the worker's declared pass (connections.rights_all) both go through this. A refused write is skipped; the next
    entry is still written. -> (made, failed): how many nodes were made, how many writes were refused"""
    import connections
    group, made, failed = group_id(person), 0, 0
    for e in entries:
        try:
            r = S.write(person, [{"op": "node", "space": group, "key": e["key"], "body": e["body"], "as": "c"}] +   # a group id
                                [{"op": "link", "src": r["group"], "dst": "c", "kind": r["kind"]} for r in e["rights"]], post=connections.filer(person, e))
            made += not (r and isinstance(r[0], dict) and r[0].get("existing"))
        except Exception: failed += 1
    return made, failed


def connect_next(person, sid, addr, hd, mode, sub):
    """sign-in step 2: (the provider's address, the binding cookie) when the Person's Grant waits for its connect, else None (any fault)"""
    try:
        import connections
        d = connections.first_grant() if connections.CFG else None       # the operator's Person connects like any account
        if not d: return None
        return connections.sign_in_next((person, sid, addr, hd), grant_id(person, d), (sub,) if mode == "c" else None)
    except Exception: return None


def open_nodes(cfg, person, addr, hd):
    """an open person's first sign-in, one write as the person: its person node and its private group (key account-group:<person>) with
    the person its only member; then its node budget, made by the operator (budget_nodes). A returning open person: rate-limited per
    address only; its budget made if it is missing."""
    try:
        with S.tx(person) as c: new = not c.execute("SELECT 1 FROM node WHERE id = %s", (person,)).fetchone()
    except Exception: return None, None, None, None
    if not rate_ok(cfg, addr, new): return None, "Too many sign-ins. Please try again in a minute.", None, None
    if not own_nodes(person): return None, None, None, None               # the same writes an allow-list Person gets
    if not budget_nodes(cfg, person): return None, None, None, None
    account_nodes(person)                                                 # after the budget, so its nodes count there
    return person, addr, hd, "c"


LANDING_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def landing_name(cb):
    """a sign-in's sealed callback (a path on this site, safe_callback) -> the one name it carries: its only path segment (/<name>) or its
    ws query value (/?ws=<name>), when that is a name (LANDING_NAME); else None. What a name means is not the core's: no list of names."""
    v = safe_callback(cb)
    if not v: return None
    path, _, query = v.partition("?")
    segs = [x for x in path.split("/") if x]
    if len(segs) == 1: name = segs[0]
    elif not segs: name = (urllib.parse.parse_qs(query).get("ws") or [None])[0]
    else: return None
    return name if isinstance(name, str) and LANDING_NAME.fullmatch(name) else None


def new_person(person):
    """True when no node of this id is there yet, read before a sign-in writes its own nodes (as open_nodes reads). A failed read: False"""
    try:
        with S.tx(person) as c: return not c.execute("SELECT 1 FROM node WHERE id = %s", (person,)).fetchone()
    except Exception: return False


def landing_kept(person, name, door=False):
    """the name (landing_name) a new person's first sign-in started from, kept once as the operator's node landing:<person> {kind: Landing,
    of, name, at, and a true flag when it came by the owner's door}, `see` for the person and for the operator's group: its own node, so reading it needs
    no sight of identity:<person>. What a name means is not the core's. Only from admit_written (a person new at this sign-in) and
    the owner's door, written by the core alone: a person keeps its first, and a repeat writes nothing. A fault is logged, and the sign-in
    goes on. -> the name kept, or None."""
    if not isinstance(name, str) or not LANDING_NAME.fullmatch(name): return None
    op = S.seedkeys.OPERATOR
    body = {"kind": "Landing", "of": person, "name": name, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if door: body["test"] = True
    try:
        S.write(op, [{"op": "node", "key": "landing:" + person, "body": body, "as": "l"},
                     {"op": "link", "src": person, "dst": "l", "kind": "see"},
                     {"op": "link", "src": S.seedkeys.sid("operator:group"), "dst": "l", "kind": "see"}])
        return name
    except S.Existing: return None                                        # kept before: the first counts
    except Exception as e:
        print("signin: no landing kept for %s: %s" % (person, type(e).__name__), flush=True)
        return None


def verified_email(person, c):
    """1 Dec 2026 (a node the system acts on is the system's, the person only sees it): the address the provider verified at this sign-in,
    kept as a fact {kind: verified_email, email, iss, at} (source signin) on the operator's node identity:<person> (kind PersonIdentity,
    `see` for the person), the Budget node's shape. The mail broker trusts only this, never the Person's own editable `email`. Written when
    the newest such fact names another address (or there is none); never refuses a sign-in. -> the address written, or None."""
    addr = claims_profile(c).get("email")
    if not addr or not isinstance(c.get("iss"), str) or not isinstance(c.get("sub"), str): return None
    op, k = S.seedkeys.OPERATOR, credential_key(c["iss"], c["sub"])       # C17: one fact per sign-in, so two that alternate write nothing
    try:
        try: S.write(op, [{"op": "node", "key": "identity:" + person, "body": {"kind": "PersonIdentity", "of": person}, "as": "i"},
                          {"op": "link", "src": person, "dst": "i", "kind": "see"}])
        except (S.Fail, S.Existing): pass                                 # made before: a repeat writes nothing
        nid = S.seedkeys.key_id(op, "identity:" + person)
        with S.tx(op) as x:
            r = x.execute("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s AND body->>'kind' = 'verified_email' AND body->>'k' = %s ORDER BY id DESC LIMIT 1",
                          (nid, op, k)).fetchone()
        last = (json.loads(r[0]) if isinstance(r[0], str) else r[0]) if r else None
        if isinstance(last, dict) and last.get("email") == addr: return None
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        S.write(op, [{"op": "fact", "node": nid, "body": {"kind": "verified_email", "email": addr, "iss": c["iss"], "k": k, "at": at}, "source": "signin"}])
        return addr
    except Exception: return None


def budget_nodes(cfg, person):
    """the open person's node budget, written by the operator (only the operator writes a limit: 27-filing.sql fact_reserved): a node
    keyed node-budget:<person> in the operator's namespace, its "nodes" limit (server.budget lifts it in count mode), and `see` on it for the person (review #1: never
    change, which would let the person end the operator's change). Made once: a repeat finds the key and writes nothing.
    -> True when it exists."""
    try:
        S.write(S.seedkeys.OPERATOR, [{"op": "node", "key": "node-budget:" + person, "body": {"kind": "Budget", "of": person}, "as": "b"},
                                      {"op": "fact", "node": "b", "body": {"meter": S.NODE_BUDGET, "limit": cfg["open_nodes"]}, "source": "signin"},
                                      {"op": "link", "src": person, "dst": "b", "kind": "see"}])
        return True
    except S.Fail: return False


# ---- C17: one person, several sign-ins ---------------------------------------------------------------------------------------
# A sign-in is a credential of a person: the issuer's subject (iss, sub). A credential with no record signs in as before (person_of,
# open_id, after_erase). A record sends it to one person instead: written only by the operator, once, when that person approved the code
# of a browser with the issuer's fresh proof of the credential. A record never names the operator, is never inferred from what two
# sign-ins have in common, and stops counting when the operator sets `ended` on it or its person is erased.
def credential_key(iss, sub):
    """C17: a sign-in's key: the sha256, in hex, of its issuer (with or without https://: one issuer) and its subject"""
    return hashlib.sha256((str(iss).split("://")[-1] + "\0" + str(sub)).encode()).hexdigest()


def credential_read(k):
    """C17: (body, by) of the record of sign-in k, read as the operator, or None. A fault raises"""
    with S.tx(S.seedkeys.OPERATOR) as c:
        r = c.execute("SELECT body, by FROM node WHERE id = %s AND core_may_see(id)", (S.seedkeys.sid(CREDENTIAL + k),)).fetchone()
    b = (json.loads(r[0]) if isinstance(r[0], str) else r[0]) if r else None
    return (b, r[1]) if isinstance(b, dict) else None


def credential_of(k, mode, quiet=True):
    """C17: the person sign-in k was added to, or None: its record's current revision is the operator's (server.op_writer, as the invite
    list), it is not ended, its kind of sign-in is `mode` (None: any), and its person is neither the operator nor erased. quiet=False:
    a fault raises (credential_live tells a database away from a record that is gone)"""
    try: r = credential_read(k) if isinstance(k, str) else None
    except Exception:
        if quiet: return None
        raise
    if not r or not S.op_writer(r[1]) or r[0].get("ended") or (mode and r[0].get("m") != mode): return None
    try: p = str(uuid.UUID(r[0].get("person")))
    except Exception: return None
    return None if p == S.seedkeys.OPERATOR or S.erased(p) else p


def credential_live(k, p):
    """C17: a seal of an added sign-in (a session, or mcpauth's) still names person p: credential_of, read at most every PAIR_REVOKE_TTL
    seconds per (k, p). The database away: the last answer (none: live), as pair_revoked"""
    now = time.time()
    with LOCK:
        hit = CLIVE.get((k, p))
        if hit and now - hit[0] < PAIR_REVOKE_TTL: return hit[1]
    try: live = credential_of(k, None, quiet=False) == p
    except Exception: live = bool(not hit or hit[1])
    with LOCK:
        if len(CLIVE) > 20000:
            for x in [x for x, v in CLIVE.items() if now - v[0] > PAIR_REVOKE_TTL]: del CLIVE[x]
        CLIVE[(k, p)] = (now, live)
    return live


def credential_bind(k, p, mode, via=None):
    """C17: the record of sign-in k for person p, written by the operator once, `see` on it for p (the person sees its sign-ins, the
    system acts on them); `via`: the record key of the sign-in that approved it (None: the person's first, unrecorded one), so a
    sign-in added against the person's will is followed to every sign-in it added in turn. A record there before is never rewritten
    here. -> True when the record names p"""
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try: S.write(S.seedkeys.OPERATOR, [{"op": "node", "key": CREDENTIAL + k, "body": {"kind": "Credential", "person": p, "m": mode, "via": via, "at": at}, "as": "r"},
                                       {"op": "link", "src": p, "dst": "r", "kind": "see"}])
    except (S.Fail, S.Existing): pass                                     # there before: read back below
    return credential_of(k, mode) == p


def unused(cfg, mode, e, sub, k):
    """C17: a sign-in that may be added: no record of it at all (an ended one included: adding it again is the operator's edit), and the
    person it would sign in as on its own (person_of or open_id, then after_erase) is not the operator and has no node yet"""
    op = S.seedkeys.OPERATOR
    try:
        if credential_read(k): return False
        p = person_of(cfg, e, sub, op) if mode == "a" else open_id(op, sub)
        p = after_erase(p) if p else None
        if not p or p == op: return False
        with S.tx(p) as c: return not c.execute("SELECT 1 FROM node WHERE id = %s", (p,)).fetchone()
    except Exception: return False


# ---- sign in with a code (the hosted app's "sign in with code", brought to this core) ------------------------
# The front end already draws the button and the code screen (it reads GET /api/auth/instance for `pair` and `pair_approve`); these are the
# core's doors behind them, the contract the hosted app serves:
#   GET  /api/auth/instance       -> {pair: true, pair_approve: <origin> + the approve door, ...}
#   POST /api/auth/pair/start     -> {code: "XXXX-XXXX", expires_at}; the new browser's own sealed cookie keeps its secret
#   GET  /api/auth/pair/wait      -> {status: pending|approved|expired[, where to go]}; approved: sets that browser's session, once
#   POST /api/auth/pair/look      -> {code, who it signs in as, lasts_hours, approved}: what approving it would do
#   POST /api/auth/pair/approve   -> {that same who}: a browser signed in directly (mode a or c, not paired) confirms as itself
#   GET|POST the approve door     -> the same as plain HTML with no script (type the code, see, approve)
# The code alone gives nothing: only the browser with the cookie sealed with it can take the session, and only after a person
# signed in elsewhere typed it and pressed Approve. Starting a code writes nothing (review 1: the fact table is append-only, so
# an anonymous door must not write): the pending request lives only in its browser's sealed cookie. Only an approval writes (one
# fact, by a signed-in person, limited per minute), and taking it writes one more; both on one operator node (key signin:pairs) under a
# per-code advisory lock, so every replica sees the same pair and each is used once. The cost: the approver is not shown which
# browser started it (nothing about it is stored before approval), so the form says so and wants that browser in front of them.
# The paired session is the approver's (same person, mode and admission, re-checked on every request), marked paired (pp): it cannot
# approve a code, use the doors (made people, their keys, enter links) or start an outside credential flow (review 2); it stops at the approver's
# session's expiry at the latest, and the approver's sign-out stops it on every replica (review 3: a pair-revoked fact, written at
# sign-out only when that session approved a code, read by session_value at most every PAIR_REVOKE_TTL seconds per session).
# C17: adding a sign-in to a person rides on these doors. The sign-in door with attach=1 runs every check of a sign-in and writes
# nothing: the issuer's claims go back sealed (attach_back). POST /api/auth/pair/start with {"attach": true} then writes one fact,
# attach-start (who it is, sealed), so pair/look and pair/approve show the person approving whose sign-in it adds, and refuse the
# operator, another kind of sign-in and an approver whose own sign-in is older than FRESH_SECONDS. Taking the code writes the record
# (credential_bind) under the code's lock, then gives the person's own session, not a paired one.
PAIR_KEY = "signin:pairs"
PAIR_SECONDS = 300                       # the code's life: "It works once and expires in 5 minutes" (the front end's words)
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I: read off one screen, typed on another
PAIR_CAP_NET, PAIR_CAP_TRY = 20, 10      # codes a minute per caller (writes nothing); looks and approvals a minute per approver
PAIR_REVOKE_TTL = 15
REVOKE_LIFE = 90 * 86400   # the longest anything pair_revoked guards can live: an OAuth grant (mcpauth.MAX_SECONDS); a cookie session
                           # lives 12 h at most (BRAIN_SESSION_SECONDS). An older fact names nothing still live, so the lookup reads
                           # only this window: fact_kind_newest (node, kind, at, id) serves it as a range on at
PAIR_CODE = re.compile(r"[A-Z0-9]{8}\Z")
CREDENTIAL = "credential:"   # C17: a sign-in's record: this prefix and the sha256 of its issuer and subject, a key in the operator's namespace
ATTACH_SECONDS = 600         # C17: how long the sealed proof of a sign-in to add stays good after the issuer's answer
FRESH_SECONDS = 600          # C17: approving an add needs the approving person's own sign-in of the last 10 minutes
CLIVE: dict = {}                   # C17: (k, person) -> (checked, live): credential_live's answers, kept PAIR_REVOKE_TTL seconds
PRATE, PTRY, PREVOKED = {}, {}, {}  # type: ignore[var-annotated]                 # this file's own minute windows (review 4: never the shared table); os -> (checked, revoked)


def k_pair(cfg): return hmac.new(cfg["k_session"], b"pair", hashlib.sha256).digest()   # its own key: never a session's seal
def pair_cookie_name(cfg): return "__Host-brain-pair" if cfg["secure"] else "brain-pair"


def pair_norm(v):
    """a typed code -> its 8 characters (upper case, dashes and spaces dropped), or None"""
    if not isinstance(v, str) or len(v) > 32: return None
    c = re.sub(r"[\s-]", "", v.upper())
    return c if PAIR_CODE.match(c) else None


def pair_hash(cfg, code): return hmac.new(k_pair(cfg), code.encode(), hashlib.sha256).hexdigest()


def pair_addr(h):
    """the caller for the start window: Cloudflare's own header when present (it overwrites any value a client sends), else the socket;
    never X-Forwarded-For (review 4). Spoofing it only buys codes that are cookies: start writes nothing"""
    v = (h.headers.get("CF-Connecting-IP") or "").strip()[:64]
    a = getattr(h, "client_address", None); return v or (a[0] if a else "")


def pair_window(key, lim, d=None):
    """a minute's window for key in d (PRATE: anonymous starts; PTRY: signed-in people who approve, so starts never crowd them out)"""
    d = PRATE if d is None else d
    with LOCK:
        now = time.time()
        if len(d) > 20000:
            for k in [k for k, v in d.items() if not v or now - v[-1] > 60]: del d[k]
            if len(d) > 20000: return False                             # full of live windows: refuse, never clear others' limits
        v = [t for t in d.get(key, []) if now - t < 60]
        if len(v) >= lim: d[key] = v; return False
        d[key] = v + [now]
        return True


def pair_id(): return S.seedkeys.key_id(S.seedkeys.OPERATOR, PAIR_KEY)


def pair_node():
    """the operator node the approvals live on, made at the first approval (only the operator reads it: no grant)"""
    try: S.write(S.seedkeys.OPERATOR, [{"op": "node", "key": PAIR_KEY, "body": {"kind": "SigninPairs"}}])
    except (S.Fail, S.Existing): pass
    return pair_id()


PAIR_FACT = "SELECT body FROM fact WHERE node = %s AND source = 'signin' AND body->>'kind' = %s AND body->>'h' = %s ORDER BY id LIMIT 1"


def pair_read(c, nid, kind, hh):
    r = c.execute(PAIR_FACT, (nid, kind, hh)).fetchone()
    b = (json.loads(r[0]) if isinstance(r[0], str) else r[0]) if r else None
    return b if isinstance(b, dict) else None


def pair_revoked(os_, here=True):
    """the session (or OAuth grant) `os_` ended on any replica: a signed-out, grant-revoked or pair-revoked fact, read at most
    every PAIR_REVOKE_TTL s"""
    if not isinstance(os_, str) or not os_: return True
    now = time.time()
    with LOCK:
        if here and os_ in REVOKED: return True                        # here=False: the fact only (sign-out's once-per-session check)
        hit = PREVOKED.get(os_)
        if hit and now - hit[0] < PAIR_REVOKE_TTL: return hit[1]
    try:
        with S.tx(S.seedkeys.OPERATOR) as c:
            r = c.execute("SELECT 1 FROM fact WHERE node = %s AND source = 'signin' AND body->>'kind' IN ('signed-out', 'grant-revoked', 'pair-revoked')"
                          " AND at > now() - make_interval(secs => %s) AND body->>'os' = %s LIMIT 1", (pair_id(), REVOKE_LIFE, os_)).fetchone()
        rev = r is not None
    except Exception: return bool(hit and hit[1])                       # the database away or busy: the last answer (none: still live),
                                                                        # not cached, so the next request reads again
    with LOCK:
        if len(PREVOKED) > 20000:
            for k in [k for k, v in PREVOKED.items() if not v[1] or now - v[0] > PAIR_REVOKE_TTL]: del PREVOKED[k]
        PREVOKED[os_] = (now, rev)
    return rev


def pair_signout(s_, kind="signed-out"):
    """at sign-out (or an OAuth grant's revoke, kind grant-revoked): a fact naming it, so every replica stops the session, what it
    approved with a code, and the sessions made under it, within PAIR_REVOKE_TTL s (pair_revoked).
    -> False when that could not be written (twice): the sign-out then answers 503 instead of claiming success (re-review 2)"""
    if not CFG or not isinstance(s_, str) or not s_: return True
    for _ in range(2):
        try:
            nid = pair_node()                                           # made at the first sign-out when no code was ever approved
            with S.tx(S.seedkeys.OPERATOR) as c:
                c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (nid, json.dumps({"kind": kind, "os": s_})))
            with LOCK: PREVOKED[s_] = (time.time(), True)               # a replay within the cache's 15 s reads it, not a stale "live"
            return True
        except Exception: time.sleep(0.2)
    return False


def k_attach(cfg): return hmac.new(cfg["k_session"], b"attach", hashlib.sha256).digest()   # its own key: never another seal's
def attach_cookie_name(cfg): return "__Host-brain-attach" if cfg["secure"] else "brain-attach"


def attach_back(cfg, h, st, e, hd, mode, sub, k):
    """C17: the issuer's answer for a sign-in to add. Nothing is written: its claims, sealed with their own key for ATTACH_SECONDS, go to
    this browser, which then shows a code (pair_start) for its person to approve where that person is signed in"""
    if not k: return refuse(cfg, h, e or "The sign-in was not completed. Please try again.")
    v = seal(k_attach(cfg), {"g": cfg["gen"], "e": e, "hd": hd, "m": mode, "u": sub, "k": k, "x": int(time.time()) + ATTACH_SECONDS})
    to = cfg["origin"] + (st.get("cb") if safe_callback(st.get("cb")) else LANDING)
    return h.send(302, raw=b"", ctype="text/plain", headers=OWN + [("Location", to), cookie(cfg, attach_cookie_name(cfg), v, ATTACH_SECONDS, "Strict"),
                                                                   cookie(cfg, cfg["state_cookie"], "", 0, "Lax")])


def attach_proof(cfg, h):
    """C17: the sealed claims attach_back gave this browser, while good, or None"""
    a = unseal(k_attach(cfg), cookies(h).get(attach_cookie_name(cfg)) or "")
    if not a or a.get("g") != cfg["gen"] or not isinstance(a.get("x"), int) or a["x"] < time.time() or a.get("m") not in ("a", "c") \
            or not isinstance(a.get("hd"), str) or not all(isinstance(a.get(f), str) and a[f] for f in ("e", "u", "k")): return None
    return {f: a[f] for f in ("e", "hd", "m", "u", "k")}


def attach_start(cfg, hh, add):
    """C17: the fact that code hh adds sign-in add["k"]: {kind attach-start, h, k, m, s: who it is, sealed with k_attach} on signin:pairs.
    The table never keeps who in clear; only this core shows it, to the person approving. -> True when written"""
    try:
        nid = pair_node()
        with S.tx(S.seedkeys.OPERATOR) as c:
            c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (nid, json.dumps(
                {"kind": "attach-start", "h": hh, "k": add["k"], "m": add["m"], "s": seal(k_attach(cfg), {"e": add["e"]}), "at": int(time.time())})))
        return True
    except Exception: return False


def kind_ok(d, m):
    """C17: a sign-in of kind m may be added to the person of session d: the same kind; or (step 72) an allow-list sign-in added to an
    open person whose own address or subject the operator put on its invite list (listed), so the person who holds the operator's
    role keeps the personal account it signed up with and also signs in as itself through its team address. Never the other way
    (an open sign-in never joins an allow-list person), never a test or paired session (pair_approver refuses those first). The open
    person must also be a member of the operator's group (role_holder): the invite list alone lifts no invitee's open fence.
    Never to a person of an added provider: its person is reached through its own issuer alone"""
    if d.get("i"): return False
    if d.get("m") == m: return True
    return d.get("m") == "c" and m == "a" and listed(d.get("e"), d.get("u")) and role_holder(d.get("p"))


def role_holder(p):
    """step 72: person p holds the operator's role (a live member of its group, at any depth), read as the install root. Any fault: False"""
    try:
        if not isinstance(p, str) or p == S.seedkeys.OPERATOR: return False
        with S.tx(S.seedkeys.OPERATOR) as c:
            return c.execute("SELECT core_operator_member(%s::uuid)", (p,)).fetchone()[0] is True
    except Exception: return False


def attach_seen(cfg, w, me, d):
    """C17: for a code that adds a sign-in (its attach-start fact w): {e, k, m} when the approving person me may add it, else {status,
    error}; None for a plain code. Never to the install root; the same kind of sign-in, or an allow-list one to an open person on the
    operator's invite list (kind_ok); the approver's own sign-in of the last FRESH_SECONDS, so a cookie left open or taken cannot give
    a lasting sign-in"""
    if not w: return None
    s = unseal(k_attach(cfg), w.get("s") or "")
    if not s or not isinstance(s.get("e"), str) or w.get("m") not in ("a", "c") or not isinstance(w.get("k"), str): return {"status": 404, "error": "not_found"}
    if me == S.seedkeys.OPERATOR: return {"status": 403, "error": "attach_operator"}
    if not kind_ok(d, w["m"]): return {"status": 403, "error": "attach_kind"}
    if int(d.get("x") or 0) - cfg["seconds"] < time.time() - FRESH_SECONDS: return {"status": 403, "error": "fresh_required"}
    return {"e": s["e"], "k": w["k"], "m": w["m"]}


def attach_bind(cfg, add, a):
    """C17: under the code's lock, sign-in `add` becomes a credential of the approving person (the approval a): that person is neither the
    operator nor erased, of the same kind of sign-in, and the sign-in is still unused, or already this person's (a retry). -> True"""
    d = a.get("d") if isinstance(a.get("d"), dict) else {}
    p = d.get("p")
    if not isinstance(p, str) or p == S.seedkeys.OPERATOR or S.erased(p) or not kind_ok(d, add["m"]): return False
    if credential_of(add["k"], add["m"]) == p: return True
    return unused(cfg, add["m"], add["e"], add["u"], add["k"]) and credential_bind(add["k"], p, add["m"], d.get("k"))


def pair_start(cfg, h, body):
    """a new code for this browser, held only in its sealed cookie (its secret, the code's keyed hash, the expiry, where it was)"""
    if not pair_window(("pn", pair_addr(h)), PAIR_CAP_NET): return h.send(429, {"error": "Too many codes asked for. Wait a minute."}, headers=OWN)
    code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
    x = int(time.time()) + PAIR_SECONDS
    nxt = body.get("next") if isinstance(body, dict) else None
    nxt = nxt if safe_callback(nxt) and (nxt == LANDING or nxt.startswith(LANDING + "/") or nxt.startswith(LANDING + "?")) else LANDING
    add = attach_proof(cfg, h) if body.get("attach") is True else None    # C17: a code to add a sign-in: one per proof
    if add and not attach_start(cfg, pair_hash(cfg, code), add): return h.send(503, {"error": "busy"}, headers=OWN)
    ck = seal(k_pair(cfg), dict({"g": cfg["gen"], "h": pair_hash(cfg, code), "w": secrets.token_urlsafe(24), "x": x, "n": nxt}, **({"a": add} if add else {})))
    return h.send(200, {"code": code[:4] + "-" + code[4:], "expires_at": x, "attach": bool(add)},
                  headers=OWN + [cookie(cfg, pair_cookie_name(cfg), ck, PAIR_SECONDS, "Strict")] + ([cookie(cfg, attach_cookie_name(cfg), "", 0, "Strict")] if add else []))


def pair_wait(cfg, h):
    """the new browser polls: pending, expired, or approved, and then (once) its session is set and it is sent to where it was"""
    t = unseal(k_pair(cfg), cookies(h).get(pair_cookie_name(cfg)) or "")
    gone = [cookie(cfg, pair_cookie_name(cfg), "", 0, "Strict")]
    if not t or t.get("g") != cfg["gen"] or not isinstance(t.get("h"), str) or not isinstance(t.get("w"), str) or not isinstance(t.get("x"), int) \
            or t["x"] < time.time():
        return h.send(200, {"status": "expired"}, headers=OWN + gone)
    taken = signin_pair.pair_take(cfg, h, t, gone)
    if taken is None: return None
    got = signin_pair.pair_session(cfg, t, *taken)
    if got is None: return h.send(200, {"status": "expired"}, headers=OWN + gone)
    sess, x = got
    return h.send(200, {"status": "approved", "url": cfg["origin"] + (t.get("n") if safe_callback(t.get("n")) else LANDING)},
                  headers=OWN + gone + [cookie(cfg, cfg["session_cookie"], seal(cfg["k_session"], sess), x - int(time.time()), "Strict")])


def pair_approver(cfg, h):
    """(person, sealed session fields) of a browser signed in directly (mode a or c, not itself paired), or (None, error)"""
    raw = cookies(h).get(cfg["session_cookie"])
    me = session_value(cfg, raw)
    if not me: return None, "not_authenticated"
    d = unseal(cfg["k_session"], raw or "")
    if not d or d.get("m") not in ("a", "c"): return None, "press_required"
    if d.get("pp"): return None, "paired_browser"
    return me, d


def pair_look(cfg, h, code, me, d):
    """-> (200, what approving the code does) or (status, error). Nothing is known of the new browser before approval"""
    if not pair_window(("pt", me), PAIR_CAP_TRY, PTRY): return 429, "too_many"
    c8 = pair_norm(code)
    if not c8: return 404, "not_found"
    try:
        with S.tx(S.seedkeys.OPERATOR) as c: hh = pair_hash(cfg, c8); a, w = pair_read(c, pair_id(), "pair-approved", hh), pair_read(c, pair_id(), "attach-start", hh)
    except Exception: return 503, "busy"
    add = attach_seen(cfg, w, me, d)
    if add and "error" in add: return add["status"], add["error"]
    lasts = max(0, min(cfg["seconds"], int(d.get("x") or 0) - int(time.time())))
    return 200, dict({"code": c8[:4] + "-" + c8[4:], "account": d.get("e") or me, "browser": None, "opened_at": None, "same_network": None,
                 "lasts_hours": None if add else (max(1, round(lasts / 3600)) if lasts else None), "approved": bool(a)}, **({"attach": add["e"]} if add else {}))


def pair_approve(cfg, h, code, me, d):
    """-> (200, {who it signs in as}) or (status, error): the approval carries the approver's session fields the paired session needs (never the
    cookie itself); its `os` is the approver's session id, which sign-out revokes"""
    st, seen = pair_look(cfg, h, code, me, d)
    if st != 200: return st, seen
    if seen["approved"]: return 409, "already_approved"
    hh = pair_hash(cfg, pair_norm(code))
    keep = {k: d[k] for k in ("p", "e", "hd", "m", "u", "k", "i", "x", "g") if k in d}
    try:
        nid = pair_node()
        with S.tx(S.seedkeys.OPERATOR) as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("pair:" + hh,))
            if pair_read(c, nid, "pair-approved", hh): return 409, "already_approved"
            w = pair_read(c, nid, "attach-start", hh)                    # C17: the approval names the sign-in it adds
            c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')",
                      (nid, json.dumps(dict({"kind": "pair-approved", "h": hh, "os": d.get("s"), "d": keep, "at": int(time.time())}, **({"k": w["k"]} if w else {})))))
    except Exception: return 503, "busy"
    return 200, dict({"account": seen["account"]}, **({"attach": seen["attach"]} if "attach" in seen else {}))


ATTACH_SAY = ("<p data-testid=attach-confirm><strong>This adds a sign-in to you: %s.</strong> From now on it signs in as you, from any browser, "
              "until the operator removes it. Approve only if that sign-in is yours and in front of you now.</p>")
PAIR_ERRORS = {"not_found": "That is not a code. A code is 8 letters and digits, like ABCD-EF23.",
               "attach_operator": "This is the install's own identity, which nobody signs in as, so no sign-in can be added to it.",
               "attach_kind": "That sign-in is of another kind than yours (open sign-up and the allow-list stay apart), so it cannot be added.",
               "fresh_required": "Adding a sign-in needs a fresh sign-in here. Sign in again, then type the code.",
               "already_approved": "This code was already approved.", "press_required": "This browser cannot approve a code. Sign in here first.",
               "paired_browser": "This browser was itself signed in with a code, so it cannot approve another. Use a browser you signed in to directly.",
               "not_authenticated": "Sign in here first.", "too_many": "Too many tries. Wait a few minutes.", "busy": "Could not do that right now. Try again in a moment."}


def pair_doc(cfg, h, inner, status=200):
    body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Sign in another browser</title>"
            "<body style='font-family:system-ui;max-width:26rem;margin:4rem auto;padding:0 1rem;line-height:1.45'>"
            "<h1 style='font-size:1.3rem'>Sign in another browser</h1>%s<p style='margin-top:2rem'><a href='%s'>Back</a></p></body>" % (inner, LANDING))
    # Referrer-Policy same-origin, not OWN's no-referrer: under no-referrer a browser sends "Origin: null" on this form's own
    # post, and same_site_write refuses it (seen in Chromium on the stand, 3 Dec)
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8",
                  headers=[(k, "same-origin" if k == "Referrer-Policy" else v) for k, v in OWN])


def pair_form(err=None, code=""):
    import html as _h
    return ("<p>Type the code the other browser shows. Do not use a code someone sent you.</p>%s"
            "<form method=post><input type=hidden name=step value=look><input name=code required autocomplete=off spellcheck=false "
            "autocapitalize=characters placeholder='XXXX-XXXX' aria-label=Code value='%s' style='font:1.2rem ui-monospace,monospace;padding:.4rem;width:12rem'> "
            "<button type=submit>Continue</button></form>" % (("<p role=alert style='color:#b00'>%s</p>" % _h.escape(err)) if err else "", _h.escape(code)))


def pair_html(cfg, h, m, body):
    """the approve door with no script: GET the form (never filled from the link: review 5), POST step=look shows what approving does,
    POST step=approve gives the approval"""
    import html as _h
    me, d = pair_approver(cfg, h)
    back = cfg["origin"] + signin_path() + "?" + urllib.parse.urlencode({"callbackUrl": "/panel/approve"})
    if not me:
        ways = "".join("<p><a href='%s'>Sign in with %s</a></p>" % (_h.escape(back.replace(signin_path(), signin_path(x), 1)), _h.escape(x.name)) for x in map(doors, every(cfg)))
        return pair_doc(cfg, h, "<p>%s</p>%s" % (_h.escape(PAIR_ERRORS.get(d, PAIR_ERRORS["press_required"])), ways))
    if m == "GET": return pair_doc(cfg, h, pair_form())
    code, step = (body.get("code") or [""])[0], (body.get("step") or [""])[0]
    if step == "approve":
        st, r = pair_approve(cfg, h, code, me, d)
        if st != 200: return pair_doc(cfg, h, pair_form(PAIR_ERRORS.get(r, PAIR_ERRORS["busy"])))
        return pair_doc(cfg, h, "<p data-testid=pair-approved>Approved. The browser showing that code is signing in as <strong>%s</strong>.</p>"
                                 "<p><a href='/panel/approve'>Approve another</a></p>" % _h.escape(str(r["account"])))
    st, s = pair_look(cfg, h, code, me, d)
    if st != 200: return pair_doc(cfg, h, pair_form(PAIR_ERRORS.get(s, PAIR_ERRORS["busy"]), code) + ("<p><a href='%s'>Sign in again</a></p>" % _h.escape(back) if s == "fresh_required" else ""))
    if s["approved"]: return pair_doc(cfg, h, pair_form(PAIR_ERRORS["already_approved"]))
    hours = s.get("lasts_hours")
    return pair_doc(cfg, h, (
        "%s<p data-testid=pair-confirm>The browser showing code <strong style='font-family:ui-monospace,monospace'>%s</strong> will be signed in here as <strong>%s</strong>.</p>"
        "<p style='font-size:.9rem;color:#555'>It will open your panel and can do there what you can%s. This page cannot see that browser: "
        "approve only if it is in front of you, showing this code now. If someone sent you this code or asked you to approve it, do not.</p>"
        "<form method=post style='display:inline'><input type=hidden name=step value=approve><input type=hidden name=code value='%s'><button type=submit>Approve</button></form> "
        "<a href='/panel/approve'>Cancel</a>") % (ATTACH_SAY % _h.escape(s["attach"]) if s.get("attach") else "", _h.escape(s["code"]), _h.escape(str(s["account"])),
                                                  ", and stays signed in for %d hour%s at most" % (hours, "" if hours == 1 else "s") if hours else "", _h.escape(s["code"])))


def pair_answer(h, m, p, q):
    """server.H.pair: the doors above. Off (outside sign-in off): as before (the declared-route door, or the static front end for the approve door)"""
    cfg = CFG
    bad = strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=OWN + [("Connection", "close")])
    n = int(h.headers.get("Content-Length") or 0)
    if n > 4096: h.close_connection = True; return h.send(413, {"error": "too large"}, headers=OWN + [("Connection", "close")])
    raw = h.rfile.read(n) if n else b""
    want = {"/api/auth/instance": ("GET",), "/api/auth/pair/wait": ("GET",), "/panel/approve": ("GET", "POST")}.get(p, ("POST",))
    if m not in want: return h.send(405, {"error": "%s only" % "/".join(want)}, headers=OWN + [("Allow", ", ".join(want))])
    if p == "/api/auth/instance":
        return h.send(200, {"admin_exists": True, "email_link": False, "mail_captured": False, "pair": True, "pair_approve": cfg["origin"] + "/panel/approve"}, headers=OWN)
    if p == "/api/auth/pair/wait": return pair_wait(cfg, h)
    return _pair_route(cfg, h, m, p, raw)


def _pair_route(cfg, h, m, p, raw):
    if m == "POST" and not same_site_write(cfg, h): return h.send(403, {"error": "this needs this site's own Origin"}, headers=OWN)
    if p == "/panel/approve":
        if m == "GET": return pair_html(cfg, h, m, {})
        try: form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), max_num_fields=8)
        except ValueError: return h.send(400, {"error": "a form of at most 8 fields"}, headers=OWN)
        return pair_html(cfg, h, m, form)
    try: body = json.loads(raw) if raw else {}
    except ValueError: body = None
    if not isinstance(body, dict): return h.send(400, {"error": "a JSON object"}, headers=OWN)
    if p == "/api/auth/pair/start": return pair_start(cfg, h, body)
    me, d = pair_approver(cfg, h)
    if not me: return h.send(401 if d == "not_authenticated" else 403, {"error": d}, headers=OWN)
    st, r = (pair_look if p == "/api/auth/pair/look" else pair_approve)(cfg, h, body.get("code"), me, d)
    return h.send(st, r if st == 200 else {"error": r}, headers=OWN)


google_admit, google_person = provider_admit, provider_person   # the old names, until mcpauth, connections and server read the new ones
