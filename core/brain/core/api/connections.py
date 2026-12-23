"""connections.py · the core stands in for the signed-in person at the credential broker (the core signs connect and grant ONLY for whoever is signed in, and one Google callback serves sign-in and connections). The broker is the credential broker (credential-broker.v1). The broker keeps every credential; the core never sees one, and nothing here returns one.

What it adds to the core, and nothing else:
  * the doors under /api/connections (server.ROUTES), each mapped to ONE broker route (DOORS below; anything else is 404):
      human role, the browser's sign-in session only (never a bearer token; a write needs this site's Origin, as signin.py):
        GET  /api/connections                      -> GET  /api/connections
        POST /api/connections/setup                -> POST /api/setup                       (a provider a declared press names)
        POST /api/connections/<cid>/authorize      -> POST /api/connections/<cid>/authorize (answers Google's consent URL)
        POST /api/connections/<cid>/disconnect     -> POST /api/connections/<cid>/disconnect
        POST /api/connections/<cid>/delete         -> POST /api/connections/<cid>/delete
        GET  /api/connections/grants               -> GET  /api/sensor-grants
        POST /api/connections/grants               -> POST /api/sensor-grants               (the person lets their sensors read)
        POST /api/connections/grants/<gid>/revoke  -> POST /api/sensor-grants/<gid>/revoke
        POST /api/connections/hooks                -> POST /api/hooks          (a webhook the person receives at /hooks/<hook_id>;
             the scheme is the broker's; the signing secret goes to the broker's store and never comes back, except a secret the
             broker generated, answered once)
        POST /api/connections/hooks/<hid>/revoke   -> POST /api/hooks/<hid>/revoke
        POST /api/connections/broker-grants/<grant id>/connect -> POST /api/broker-grants/<grant id>/authorize (a
             Grant's sign-in, started by the person's press; here an open person's browser session gets in too, and Google's
             screen is still required)
      a GROUP's hook (automations run as a group's members and cannot sign in; no person-owned
      hooks): the same two doors and hook-events, with {"owner": <a Group node id>} in the body. "owner" is taken out of the body
      before it is forwarded; without it every door answers exactly as before.
        make: only an OPERATOR'S Group (kind Group, its current revision written by core_operator(): a group a person made or
          re-kinded themselves never qualifies, so nobody multiplies the per-person cap or makes a hook from a token through a
          group of their own; review group-hooks-1125 #1), by the operator or a holder of live change on it. From the sign-in
          session only (this site's Origin; its declared agent claim, signin.AGENT), as a person's own hook: never a bearer token,
          with an agent claim or without one (review #2, and its re-review 25 Nov: the broker's human role is a person's hand in
          the browser, not code with nobody in the loop). Each hook made is recorded on the group as a fact by its maker (source
          "connections", {"kind": "group-hook", "hook_id"}); a hook that cannot be recorded is revoked at once and the make refused.
        revoke: the operator or a holder of live change on that node, whatever its kind is now (a re-kinded group's hooks are
          never stranded); a token with any agent claim may revoke too (revoking only narrows, as at the broker).
        read (hook-events): the group's members (closure kind 1); owner = the caller itself reads its own hooks, as before;
          any other owner is refused (before this change it was silently replaced by the caller).
      The broker sees the group as the actor "group:<id>", a namespace no person's id is in (person ids are bare uuids), so the
      broker's 20-hook cap counts per group and a group's door never reaches a person's hooks, nor a person's door a group's.
      Only operator Groups ever get a hook in that namespace, so the read needs membership alone. The secret is made or set as for
      a person's hook and answered only to the caller; a broker refusal of the body (422) is answered in fixed words, never echoed.
      Erase (doors.erase_signed, before core_erase_self): every group hook the erase would leave live is revoked first, from those
      records: the hooks the erased person made, and every hook of each group the erase removes (one the person alone holds
      lasting change on, as 13-erase.sql picks them); a revoke the broker does not confirm refuses the erase, nothing erased.
        GET  /api/connections/<name>/connect       -> a press declared on "all" (connect:<name>):
             do "setup": POST /api/setup for its provider, POST .../authorize, then 302 to the provider's consent: the person's ONE click;
             do "hook": POST /api/hooks with its label and scheme, then the declared page shows the hook's URL and secret ONCE.
             The core names no provider, label or page: they are the declaring package's data (a link, nothing else needed). A GET that writes, so it runs only for a top-level navigation the person made on
             this origin (Sec-Fetch-Mode navigate, Dest document, Site same-origin, User ?1; no prefetch or prerender); any other
             navigation gets this origin's page with one Connect press (confirm()), and writes nothing; Google's consent must prompt: SameSite=Strict alone would let any
             sibling-domain page send him here signed in (review 1123 #1). After his consent the callback also issues the sensor grant
             (90 days), so the brain may read what he just connected for it; any other consent is not granted by itself.
      sensors role, any caller of the core (bearer token or session), for the CALLER's own data only:
        POST /api/connections/<sensor>             -> POST /api/internal/sensor/<sensor> (owner := the caller: its own data only;
             the broker decides which sensors exist; hook-events: its own hooks' verified events after a cursor)
    The sensors read still needs the person's live grant at the broker (routes_sensors.py): the sensors key alone reads nobody.
  * Google's redirect after a connection consent: GET /api/auth/callback/google with a broker state (`vxc_` prefix) goes here
    instead of the sign-in (server.H.auth). It is bound to the browser that started it by a Lax cookie this module set at
    authorize (sealed: the person, their session id, the state's sha256, the time; 600 s, one use), then forwarded to the broker
    as that person; the broker checks the same person and session it recorded at authorize.
  * sign-in's part (signin.account_nodes writes, as the person): what a new account gets (new_account: the declaration
    the settings name), the person's Grant (first_grant), and right after sign-in the Grant's connect (sign_in_next), the one
    connect that may skip Google's screen, only when Google is asked for identity alone. Its return admits an open person.
Every assertion's actor is the caller's identity id and its session the sign-in session id (sensors: "core"). Keys: the broker's
human and sensors role keys (BRAIN_BROKER_HUMAN_KEY_FILE, BRAIN_BROKER_SENSORS_KEY_FILE), and the server presses' key
(BRAIN_BROKER_PRESS_KEY_FILE, optional: the role the operator's declaration names; see "server presses" below), read once at start; the signer is the
broker's own, vendored byte for byte (broker_assertion.py = credential-broker assertion.py, sha256 869839f1…). Off (BRAIN_BROKER
unset): the paths answer exactly as before this change (the declared-route door). Nothing here logs a code, state, token or body.
"""
import contextlib, hashlib, hmac, html, json, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request

import broker_assertion as BA
import signin
import connections_setup
import connections_bytes
import connections_doors
import connections_hooks
import connections_press

S = None     # the server module (server.py sets it)
CFG = None   # configure()'s answer; None: off
BODY_CAP = 16384
ANSWER_CAP = 1 << 20
STATE_SECONDS = 600
CID = r"[a-f0-9]{32}"
GID = r"[A-Za-z0-9_-]{1,64}"
HID = r"hk_[0-9a-f]{32}"     # a hook id (broker routes_hooks: unguessable, its path is /hooks/<id>)
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
# (method, core path pattern, broker path template, role); role human = session only, sensors = any caller, owner forced
DOORS = (
    ("GET", r"/api/connections", "/api/connections", "human"),
    ("POST", r"/api/connections/setup", "/api/setup", "human"),
    ("POST", r"/api/connections/(%s)/authorize" % CID, "/api/connections/{0}/authorize", "human"),
    ("POST", r"/api/connections/(%s)/disconnect" % CID, "/api/connections/{0}/disconnect", "human"),
    ("POST", r"/api/connections/(%s)/delete" % CID, "/api/connections/{0}/delete", "human"),
    ("GET", r"/api/connections/grants", "/api/sensor-grants", "human"),
    ("POST", r"/api/connections/grants", "/api/sensor-grants", "human"),
    ("POST", r"/api/connections/grants/(%s)/revoke" % GID, "/api/sensor-grants/{0}/revoke", "human"),
    # incoming webhooks (broker routes_hooks, credential-broker.v1): made and revoked by the signed-in person only (review
    # broker-hooks-1123 #2: a token alone, a worker's included, never makes one); read by the caller, its own only
    ("POST", r"/api/connections/hooks", "/api/hooks", "human"),
    ("POST", r"/api/connections/hooks/(%s)/revoke" % HID, "/api/hooks/{0}/revoke", "human"),
    # a Grant's sign-in, started by the person's press: the broker answers the sign-in page's address for exactly
    # that Grant; it refuses a Grant whose writer is not the person who presses. An open person's browser session gets in here too.
    ("POST", r"/api/connections/broker-grants/(%s)/connect" % UUID, "/api/broker-grants/{0}/authorize", "human"),
    ("POST", r"/api/connections/(?!setup$|grants$|hooks$)([a-z][a-z0-9-]{0,40})", "/api/internal/sensor/{0}", "sensors"),
)
GROUP = "group:"                      # a group-owned hook's actor at the broker: never a person's id (those are bare uuids)
HOOK_MAKE, HOOK_REVOKE, HOOK_READ = "/api/hooks", r"/api/hooks/hk_[0-9a-f]{32}/revoke", "/api/internal/sensor/hook-events"
NAME = r"[a-z][a-z0-9-]{0,31}"        # a declared press's name (connect:<name>)
GRANT_CONNECT = re.compile(r"/api/broker-grants/%s/authorize" % UUID)   # a human door an open person's session may use
OWN_CONNECT = re.compile(r"/api/setup|/api/connections|/api/connections/%s/(?:authorize|disconnect|delete)" % CID)  # a person's own connections: set up, authorize, list, disconnect, delete (each kept by its owner at the far side: the session's person)
LOCK = threading.Lock()
USED: dict = {}    # connect states already used (15 min): this process only


def configure(env=None):
    """-> the settings, or None when BRAIN_BROKER is unset. Any unsafe or incomplete setting raises SystemExit (start refused)."""
    import os
    E = (env if env is not None else os.environ).get
    url = (E("BRAIN_BROKER") or "").strip().rstrip("/")
    if not url:
        for k in ("BRAIN_BROKER_HUMAN_KEY_FILE", "BRAIN_BROKER_SENSORS_KEY_FILE", "BRAIN_BROKER_PRESS_KEY_FILE"):
            if E(k): raise SystemExit("refused: %s is set but BRAIN_BROKER is not (connections are off without it)" % k)
        return None
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.path or u.query or u.fragment or "@" in u.netloc:
        raise SystemExit("refused: BRAIN_BROKER is the broker's origin (scheme://host[:port], nothing after it)")
    if not signin.CFG: raise SystemExit("refused: connections need Google sign-in (BRAIN_GOOGLE_CLIENT_ID): the human role is the signed-in person")
    keys = {}
    for role, k in (("human", "BRAIN_BROKER_HUMAN_KEY_FILE"), ("sensors", "BRAIN_BROKER_SENSORS_KEY_FILE")):
        try: keys[role] = BA.load_key(E(k) or "")
        except BA.KeyUnavailable as e: raise SystemExit("refused: %s: %s" % (k, e)) from e
    if keys["human"] == keys["sensors"]: raise SystemExit("refused: the human and sensors keys must differ (one role, one key)")
    connections_setup.press_key(E, keys)
    sc = signin.CFG
    return {"url": url, "keys": keys, "k": hmac.new(sc["k_state"], b"connect", hashlib.sha256).digest(),
            "k_token": hmac.new(sc["k_state"], b"press-token", hashlib.sha256).digest(),
            "cookie": "__Host-brain-connect" if sc["secure"] else "brain-connect"}


# ---- pure -----------------------------------------------------------------------------------------------------------------------
def door_of(m, p):
    """-> (broker path, role) for an allowed request, or None"""
    for dm, pat, tmpl, role in DOORS:
        g = re.fullmatch(pat, p)
        if g and dm == m: return tmpl.format(*g.groups()), role
    return None


def is_connect(q):
    """Google's redirect carries a broker state (credential-broker routes_connections: "vxc_" + token)"""
    v = signin.first(q, "state")
    return isinstance(v, str) and v.startswith("vxc_")


def state_of(url):
    """the state Google will send back, read from the broker's consent URL (only Google's own auth door)"""
    if not isinstance(url, str) or not url.startswith(signin.AUTH_URL + "?"): return None
    v = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("state") or [None]
    return v[0] if len(v) == 1 and isinstance(v[0], str) and v[0].startswith("vxc_") else None


WHY = {"none": "no_binding", "many": "two_bindings", "shared": "shared_binding"}
RECORDED: dict = {}                         # (person, state) -> when its fact was last recorded (one an hour, in this process)
RECORD_SECONDS = 3600


def bound_user(person, service, named=False):
    """the signed-in person's own record of the service user -> ("one", user id) | ("none", None) | ("many", None) | ("shared", None).
    The policy and its design are binding.py: the `about` link to the person, read as the person; the record's and the link's
    writer must be the one identity first_grant names (a declared Automation, which writes the service user's record once from the broker's
    connect fact:, Security 1b), never the operator or the person; a record a trusted link also ties to
    another person is nobody's. No settings entry: nobody is trusted. No id is built."""
    import binding, brain_tools
    d = first_grant()
    if not d: return "none", None                           # no writer named on this deployment: no record counts
    who = d["automation"]
    def trusted(by): return by is not None and str(by) == who
    try: kind = brain_tools.link_kind(None, binding.LINK)
    except S.Fail: return "none", None                      # the link kind is not declared on this deployment: nobody has one
    with S.tx(str(person)) as c: rows = c.execute(binding.SQL, binding.params(person, kind, service)).fetchall()
    st, uid, rec, writer = binding.pick(rows, trusted, service, person if named else None)   # named: the record names this person
    if st == "one":
        with S.tx(str(writer)) as c: targets = c.execute(binding.SQL_TARGETS, (rec, int(kind))).fetchall()   # as the record's trusted writer
        if binding.shared(targets, trusted, person): return "shared", None
    return st, uid


def record_refusal(person, st):
    """the refusal is recorded, not silent: a fact on the person (as the person), at most one an hour per state in this process.
    -> True when a fact was written now"""
    kind = WHY[st]
    now = time.monotonic()
    with LOCK:
        if now - RECORDED.get((str(person), kind), -RECORD_SECONDS) < RECORD_SECONDS: return False
        RECORDED[(str(person), kind)] = now
        if len(RECORDED) > 10000: RECORDED.clear()
    try: S.write(str(person), [{"op": "fact", "node": str(person), "body": {"kind": kind, "door": "connections"}, "source": "connections"}])
    except Exception:
        with LOCK: RECORDED.pop((str(person), kind), None)
        return False
    return True


def call(cfg, role, actor, session, method, path, body=b"", key=None, timeout=20):
    """one signed request to the broker -> (status, answer). No proxy, no redirect followed. key: the role's key when it is not
    cfg["keys"][role] (a server press signs as the role its declaration names, with the press key); timeout: seconds (sign-in waits less)"""
    h = {BA.HEADER: BA.sign(key or cfg["keys"][role], role=role, actor=actor, session=session, method=method, path=path, body=body),
         "Accept": "application/json"}
    if method == "POST": h["Content-Type"] = "application/json"
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k): return None
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    r = urllib.request.Request(cfg["url"] + path, data=body if method == "POST" else None, method=method, headers=h)
    try:
        with op.open(r, timeout=timeout) as f: st, b = f.status, f.read(ANSWER_CAP + 1)
    except urllib.error.HTTPError as e: st, b = e.code, e.read(ANSWER_CAP + 1)
    except (urllib.error.URLError, OSError): return 502, {"error": "the credential broker did not answer"}
    if len(b) > ANSWER_CAP: return 502, {"error": "the credential broker's answer is too large"}
    try: return st, json.loads(b or b"null")
    except ValueError: return 502, {"error": "the credential broker's answer is not JSON"}


def the_session(h):
    """(person, session id, address, hd) of the live sign-in session on this request, or None (signin.session is the check)"""
    sc = signin.CFG
    me = signin.session(sc, h)
    if not me or signin.OPEN.v: return None                           # the allow-list only: never an open session
    s = signin.unseal(sc["k_session"], signin.cookies(h).get(sc["session_cookie"]) or "")
    if s and s.get("pp"): return None                                  # a session signed in with a code starts no connection
    return (me, s["s"], s.get("e"), s.get("hd")) if s and isinstance(s.get("s"), str) and s["s"] else None


def door_session(h):
    """(person, session id, address, hd, opened) of the browser session on this request, the allow-list's or an open person's, or
    None: presser's check (never a token; signin.session_caller refuses a malformed request or a cross-site write). opened:
    (its subject,) for an open person, and the added provider it came by when it is one's (bind), else None (step 4's door takes its
    session the same way)"""
    if h.headers.get("Authorization") is not None: return None
    me = signin.session_caller(h)
    if not me: return None
    s = signin.unseal(signin.CFG["k_session"], signin.cookies(h).get(signin.CFG["session_cookie"]) or "")
    if not (s and isinstance(s.get("s"), str) and s["s"]) or s.get("pp"): return None   # never a session signed in with a code
    return str(me), s["s"], s.get("e"), s.get("hd"), ((s.get("u"),) + ((s["i"],) if s.get("i") else ()) if s.get("m") == "c" else None)


def opened_ok(sc, c):
    """an open person's return that this core started (bind(opened)): admitted while open sign-in admits that address and subject,
    exactly as signin.session checks an open session"""
    v = signin.through(sc, c.get("i"))
    return c.get("o") is True and v is not None and signin.open_person(v, c.get("e"), c.get("hd")) and signin.invited(v, c.get("e"), c.get("u"))


# ---- sign-in: what a new account gets, its Grant, and the Grant's connect -------------------------
ENTRY_KEY = r"[a-z][a-z0-9_-]{0,63}"  # a key in the account group's own key space
ENTRY_BODY_CAP, RIGHTS_MAX = 4096, 4
RIGHTS_BATCH = 8                      # entries in one core_account_rights call (the size its list takes, core/sql/64-declarations.sql): a batch, not a limit
CONNECTION = r"[a-z0-9][a-z0-9_.-]{0,63}"    # broker.v1's connection name (automations.NAME)
ID_ONLY = {"openid", "email", "profile"}     # a Google sign-in that asks for who the person is and nothing else
EVERYONE = "00000000-0000-0000-0000-000000000001"   # "all": the reader a public fact is read as
SIGNIN_BROKER_S = 5                          # sign-in waits on the broker at most this long, then lands on the panel


def _operator():
    with S.tx(S.ALL) as c:
        return c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]


def declared():
    """the declarations landed on "all" (server.declared, core_declarations(); step 54): {} when none, or when they cannot be read"""
    try: d = signin.S.declared()
    except Exception: return {}
    return d if isinstance(d, dict) else {}


def broker_identity():
    """the broker's identity: the core's own setting broker_identity (core_setting; never the operator's), or None"""
    try: b = signin.S.core_setting("broker_identity")
    except Exception: return None
    return b if isinstance(b, str) and re.fullmatch(UUID, b) and broker_ok(b) else None


def broker_ok(b):
    """the broker's identity holds no operator rights (core_broker_ok: never the operator, nor a member of the operator's group or of a
    group that holds change on "all"), read again at every use, so a later membership stops it; any fault reading it: not ok"""
    try:
        with S.tx(S.ALL) as c:
            r = c.execute("SELECT CASE WHEN to_regprocedure('core_broker_ok(uuid)') IS NULL THEN NULL ELSE core_broker_ok(%s::uuid) END", (b,)).fetchone()
        return r is not None and r[0] is True
    except Exception: return False


def new_account():
    """step 1a: what a new account gets, from the declarations landed on "all": each account.new:<key> {body, rights} or
    {body, rights, in}, plus each account.right:<key>:<group> {kind} another setup granted on that key (one whose key is not declared
    writes nothing) -> the well-formed entries sorted by key, each {key, body, rights: [{group: <a Group's id>, kind: see|change}],
    in: [<a collection's id>]}; or (). `in` (at most RIGHTS_MAX ids, [] when absent) names the collections the new node is
    filed in; a target the core would refuse (in_judged: core_account_in_why) is left out and logged. Declarations are public: keys,
    a kind and node ids, nothing private. A malformed entry is left out; there is no cap on how many: only the
    operator lands a Setup on "all", and only the operator ends one landed there or brings it back (b2_decl_end, schema step 76),
    so only the operator has declarations copied here. This file names no package, Group or key;
    sign-in (signin.account_nodes) writes them."""
    d = declared()
    ks = sorted(k for k in d if k.startswith("account.new:"))
    out = []
    for dk in ks:
        k, e = dk[len("account.new:"):], d[dk]
        one = connections_setup.new_entry(d, k, e)
        if one: out.append(one)
    return in_judged(tuple(out))


IN_LOGGED: set = set()                    # (key, target, why) already logged by this process


def in_said(key, t, why):
    """a target left out, logged once per process (no person's id in the log)"""
    if (key, t, why) in IN_LOGGED: return
    IN_LOGGED.add((key, t, why)); print("new account key %s: in %s left out: %s" % (key, t, why), flush=True)


def in_judged(entries):
    """the declaration's half of the core's filing check (core_account_in_why with no person): each `in` target the core would refuse is
    left out and logged, judged again at the write (core_account_in) in the write's own transaction. Any fault reading it, or a core
    before the step that has the function: every target is left out (fail closed); the rest of the entry stands."""
    if not any(e["in"] for e in entries): return entries
    try:
        with S.tx(S.ALL) as c:
            if not c.execute("SELECT to_regprocedure('core_account_in_why(uuid,text,uuid)') IS NOT NULL").fetchone()[0]: raise LookupError("step")
            why = {(e["key"], t): c.execute("SELECT core_account_in_why(NULL, %s, %s)", (e["key"], t)).fetchone()[0] for e in entries for t in e["in"]}
    except Exception as x:
        why = {(e["key"], t): "unread (%s)" % type(x).__name__ for e in entries for t in e["in"]}
    for (k, t), y in why.items():
        if y is not None: in_said(k, t, y)
    return tuple(dict(e, **{"in": [t for t in e["in"] if why.get((e["key"], t)) is None]}) for e in entries)


def filer(person, e):
    """sign-in's post for the entry's write (signin.account_nodes): its `in` links, same transaction, as the Person; None without"""
    return (lambda c, out: file_in(c, person, e) and None) if e.get("in") else None


def file_in(c, person, e):
    """the entry's `in` links for the Person's node at its key, in the caller's transaction c (the Person's at sign-in, the operator's in
    rights_all): core_account_in judges each target again and writes it as the Person, or answers why not. Each in its own savepoint, so
    a fault leaves the rest of the transaction as it was. -> how many were filed"""
    n = 0
    for t in e.get("in") or ():
        try:
            with c.transaction():
                r = c.execute("SELECT core_account_in(%s, %s, %s)", (person, e["key"], t)).fetchone()[0]
        except Exception as x: r = "fault (%s)" % type(x).__name__
        if r == "filed": n += 1
        elif r != "there": in_said(e["key"], t, r)
    return n


# ---- sight that follows a Grant (13 Dec 2026) ---------------------------------------------------------------------------------
# A Grant's holder sees what it is a Grant on, while it is live: the record the operator keyed connection:<the Grant's connection>
# (the one record a package's connection seeds; a copy at another id is not it). One `see` link from the Person's own group onto
# it, until the Grant's expiry: the walls end it then by themselves. Written right after the Grant is written, through the core's
# own link and fact writes (the change record keeps link.add and link.end), as the operator, under as_root. Only this code's own
# links: each write leaves a SIGHT_SOURCE fact on the record naming the group and the Grant, and a see link without that mark
# (a share by hand, with or without an until) is never renewed nor removed. A Grant ended before its expiry: sight_net, one
# statement a pass, finds the marked links whose Grant is no longer live and removes them. No schema step.
SIGHT_SOURCE = "grant-sight"   # also each mark's body kind: the sight reads probe fact_kind_newest by it (sight-kind, 17 Dec: a connection record's hook facts made a source scan time out)
CONNECTION_KEY = "connection:"      # the service contract (v1): the record a connection named N declares is at the operator's key connection:N
SIGHT_S = 300                       # sight_net at most once in this long
NEXT_SIGHT = [0.0]
# sight-bound (15 Dec 2026, stage worker stall): sight_net runs on the worker's tick, so a pass writes at most SIGHT_BATCH rows and
# stops starting rows after SIGHT_BUDGET_S (tuning, not a limit: the rest goes on at the next connections pass, CLAIM_S later, not
# SIGHT_S). A row that failed is skipped for SIGHT_S (never retried first, never every pass). SIGHT_SEEN: the last pass, for /readyz.
SIGHT_BATCH = 20
SIGHT_BUDGET_S = 1.0
SIGHT_FAILED: dict = {}                   # (group, record) -> monotonic time before which the net skips it
SIGHT_SEEN = {"at": None, "found": 0, "dropped": 0, "failed": 0, "skipped": 0, "left": 0, "ms": None}


def _root():
    """as_root() where the core has it (the elevated gate, step 71); before it, the operator's own rights are enough"""
    r = getattr(S, "as_root", None)
    return r() if r else contextlib.nullcontext()


def _obj(v):
    try: return json.loads(v) if isinstance(v, str) else v
    except ValueError: return None


REVOKED_SQL = "SELECT 1 FROM fact WHERE node = %s AND body->>'kind' = 'grant' AND body->>'state' IN ('revoked', 'expired') LIMIT 1"


def _grant_expires(c, gid, person, connection):
    """the Grant at gid -> its expiry while it is live (written by its person, naming them and this connection, unexpired, not
    ended, not revoked), else None"""
    g = c.execute("SELECT by, body, core_ended_at(id) FROM node WHERE id = %s", (gid,)).fetchone()
    b = _obj(g[1]) if g else None
    if not (g and str(g[0]) == person and g[2] is None and isinstance(b, dict) and b.get("kind") == "Grant"): return None
    if b.get("person") != person or b.get("connection") != connection: return None
    e = _when(b.get("expires"))
    if not e or e <= time.time() or c.execute(REVOKED_SQL, (gid,)).fetchone(): return None
    return b["expires"]


def _sight_target(c, connection):
    """the record a Grant on this connection is on: the operator's key connection:<it>, when it is there, not ended, and not a
    Person or a Group -> its id, else None"""
    target = signin.operator_keyed(CONNECTION_KEY + connection)
    t = c.execute("SELECT body FROM node WHERE id = %s AND core_ended_at(id) IS NULL", (target,)).fetchone()
    tb = _obj(t[0]) if t else None
    return target if isinstance(tb, dict) and tb.get("kind") not in ("Person", "Group") else None


def sight_state(c, person, connection, automation):
    """in the operator's transaction c -> {target (None: not a record to see), group, grant, expires (None: the Grant is not live),
    held (the group has a see link on it), ours (that link carries this code's mark), until (the mark's)}"""
    group, gid = signin.group_id(person), signin.grant_id(person, {"connection": connection, "automation": automation})
    target, mark, held = _sight_target(c, connection), None, False
    if target:
        f = c.execute("SELECT body FROM fact WHERE node = %s AND body->>'kind' = %s AND source = %s AND body->>'group' = %s ORDER BY id DESC LIMIT 1",
                      (target, SIGHT_SOURCE, SIGHT_SOURCE, group)).fetchone()   # kind: fact_kind_newest, not every fact of the record
        mark = _obj(f[0]) if f else None
        held = bool(c.execute("SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 2", (group, target)).fetchone())
    ours = bool(held and isinstance(mark, dict) and not mark.get("dropped"))
    return {"target": target, "group": group, "grant": gid, "expires": _grant_expires(c, gid, person, connection),
            "ours": ours, "held": held, "until": mark.get("until") if ours else None}


def sight_ops(st):
    """pure: the state -> the writes (the core's own link and fact ops), [] when nothing is to change"""
    t, g, exp = st["target"], st["group"], st["expires"]
    if not t: return []
    mark = {"kind": SIGHT_SOURCE, "group": g, "grant": st["grant"]}
    if exp and not st["held"]:
        return [{"op": "link", "src": g, "dst": t, "kind": "see", "until": exp}, {"op": "fact", "node": t, "body": dict(mark, until=exp), "source": SIGHT_SOURCE}]
    if exp and st["ours"] and st.get("until") != exp:
        return [{"op": "unlink", "src": g, "dst": t, "kind": "see"}, {"op": "link", "src": g, "dst": t, "kind": "see", "until": exp},
                {"op": "fact", "node": t, "body": dict(mark, until=exp), "source": SIGHT_SOURCE}]
    if not exp and st["ours"]:
        return [{"op": "unlink", "src": g, "dst": t, "kind": "see"}, {"op": "fact", "node": t, "body": dict(mark, dropped=True), "source": SIGHT_SOURCE}]
    return []


def grant_sight(person, connection, automation, dry=False):
    """right after a Grant is written (or renewed): its holder's sight of what it is a Grant on, as the operator. A fault never
    refuses the caller. -> the ops written (dry: that would be), or None"""
    try:
        op = _operator()
        if not op: return None
        with _root(), S.tx(str(op)) as c: st = sight_state(c, str(person), connection, automation)
        ops = sight_ops(st)
        if ops and not dry:
            with _root(): S.write(str(op), ops)
        return ops
    except Exception as e:
        print("grant sight: %s not done (%s); its next Grant write tries again" % (person, type(e).__name__), flush=True)
        return None


# the net starts from the see links on the records (few) and calls core_sight_gone (core/sql/93-sight-gone.sql) once per link: the
# newest mark of this code, and its Grant's end, judged in the core with the caller's access once per node (sight-gone, 17 Dec: read
# as core_app every probe walked all the record's facts through fact_see and the net ran to the statement timeout). Same
# answer as before: a see link with no mark of this code is not its own
NET_SQL = ("SELECT l.dst::text, l.src::text, s.g::text FROM link l CROSS JOIN LATERAL (SELECT core_sight_gone(l.dst, l.src, %s) AS g) s "
           "WHERE l.dst = ANY(%s::uuid[]) AND l.kind = 2 AND s.g IS NOT NULL")


def sight_targets():
    """the records sight can be on: connection:<N> for each N a landed Grant declaration names (any declaration naming a connection
    and an automation, as first_grant reads one). A declaration removed later leaves no target here: its links' until still
    lapses them by the walls, and a Grant written again finds nothing to renew"""
    out = []
    for _, d in sorted(declared().items()):
        if isinstance(d, dict) and isinstance(d.get("connection"), str) and re.fullmatch(CONNECTION, d["connection"]) \
                and isinstance(d.get("automation"), str) and re.fullmatch(UUID, d["automation"]):
            t = signin.operator_keyed(CONNECTION_KEY + d["connection"])
            if t not in out: out.append(t)
    return out


def sight_net(dry=False):
    """the worker's net, at most once in SIGHT_S: ONE statement finds this code's marked links whose Grant was ended before its
    expiry, then each is removed with its fact, at most SIGHT_BATCH a pass and none started after SIGHT_BUDGET_S (sight-bound); with
    rows left the next pass is due at once (the worker's next connections pass). A row that failed is skipped for SIGHT_S.
    -> {"dropped": n, "failed": n, "left": n, "links": [...]}, or None when not due"""
    if not dry and time.monotonic() < NEXT_SIGHT[0]: return None
    t0 = time.monotonic(); NEXT_SIGHT[0] = t0 + SIGHT_S
    op = _operator()
    if not op: return None
    ids = sight_targets()
    if not ids: return {"dropped": 0, "failed": 0, "left": 0, "links": []}
    with _root(), S.tx(str(op)) as c: rows = c.execute(NET_SQL, (SIGHT_SOURCE, ids)).fetchall()   # per see link, one core_sight_gone call
    out = {"dropped": 0, "failed": 0, "left": 0, "links": [(g, t) for t, g, _ in rows]}
    if dry: out["dropped"] = len(rows); return out
    for k in [k for k, u in SIGHT_FAILED.items() if u <= t0]: del SIGHT_FAILED[k]
    todo = [r for r in rows if (r[1], r[0]) not in SIGHT_FAILED]
    done, t1 = 0, time.monotonic()          # the budget runs from here: a slow find never stops the first row (security review, 15 Dec)
    for t, g, gid in todo:
        if done >= SIGHT_BATCH or (done and time.monotonic() - t1 >= SIGHT_BUDGET_S): break
        done += 1
        ops = [{"op": "unlink", "src": g, "dst": t, "kind": "see"},
               {"op": "fact", "node": t, "body": {"kind": SIGHT_SOURCE, "group": g, "grant": gid, "dropped": True}, "source": SIGHT_SOURCE}]
        try:
            with _root(): S.write(str(op), ops)
            out["dropped"] += 1
        except Exception as e:
            SIGHT_FAILED[(g, t)] = time.monotonic() + SIGHT_S; out["failed"] += 1
            print("grant sight net: %s not removed (%s); skipped for %d s" % (g, type(e).__name__, SIGHT_S), flush=True)
    out["left"] = len(todo) - done
    if out["left"]: NEXT_SIGHT[0] = 0.0                          # more to do: due at the worker's next connections pass
    SIGHT_SEEN.update(at=time.time(), found=len(rows), dropped=out["dropped"], failed=out["failed"], skipped=len(rows) - len(todo),
                      left=out["left"], ms=round((time.monotonic() - t0) * 1000))
    return out


def _when(t):
    try: return time.mktime(time.strptime(t, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone if isinstance(t, str) else None
    except (ValueError, OverflowError): return None


DECLARED = [None]                    # the declaration last applied to every Person (declared_pass)


def rights_all(entries):
    """schema step 32 (core/sql/44-account-rights.sql): the rights the account.new and account.right declarations name, added where missing on every Person's
    own nodes, each Person in its own transaction, as the operator calling core_account_rights (which writes as that Person). Only
    added. A declared node missing for a Person (a Person node with its own group; signin.missing_entries, one read) is written first,
    as at sign-in (signin.new_entries: same body, rights and `in`, keyed, create-only), so an existing node is untouched and a rerun writes nothing;
    an identity that is not a Person, or has no own group, gets no node. Step 67 (core/sql/71-account-in.sql): in the same transaction,
    each entry's `in` links missing on that Person's node (core_account_in, as that Person; one already there writes nothing); a link
    whose target a later declaration no longer names stays. A link a Person removed is filed again only by the next pass: the next
    declaration revision or a process restart (declared_pass, DECLARED[0]); there is no daily re-key. -> {people, made, added, filed, failed}"""
    each = [{"key": e["key"], "rights": e["rights"]} for e in entries]
    rights = [json.dumps(each[i:i + RIGHTS_BATCH], separators=(",", ":")) for i in range(0, len(each), RIGHTS_BATCH)]
    op = str(_operator())
    with signin.S.tx(op) as c: people = [str(r[0]) for r in c.execute("SELECT core_identities()").fetchall()]
    made = added = filed = failed = 0
    ins = [e for e in entries if e.get("in")]
    for p in people:
        if p == op: continue                                     # the install root only (step 72): a role holder is a Person like any
        try:
            miss = signin.missing_entries(p, entries)            # one read; a Person with nothing missing writes nothing
            if miss:
                m, f = signin.new_entries(p, miss); made += m; failed += f   # a refused write is seen, and the pass runs again
            with signin.S.tx(op) as c:
                for r in rights: added += c.execute("SELECT core_account_rights(%s, %s::jsonb)", (p, r)).fetchone()[0] or 0
                for e in ins: filed += file_in(c, p, e)
        except Exception as e:
            failed += 1; print("declared rights: %s refused (%s); the next pass tries again" % (p, type(e).__name__), flush=True)
    return {"people": len(people), "made": made, "added": added, "filed": filed, "failed": failed}


def declared_pass():
    """the worker calls this every CLAIM_S: when the account.new declarations differ from the declaration last applied (or none was yet, as
    after a start), rights_all() -> its result, else None. A revision so reaches every Person within a minute, with no sign-in."""
    es = new_account()
    if not es: return None
    k = json.dumps([[e["key"], e["rights"], e.get("in") or []] for e in es], sort_keys=True)
    if k == DECLARED[0]: return None
    r = rights_all(es)
    if not r["failed"]: DECLARED[0] = k              # a pass with a refused identity is run again on the next tick
    print("declared rights: %d people, %d made, %d added, %d filed" % (r["people"], r.get("made", 0), r["added"], r.get("filed", 0)), flush=True)
    return r


def first_grant():
    """step 1: the Grant sign-in writes, the declaration account.first_grant ({connection, automation, days}) and the broker's
    identity (the core setting broker_identity, the one the worker counts `active` from) -> {connection, automation, days,
    broker}, or None (nothing is written). The broker is never the operator."""
    d, b = declared().get("account.first_grant"), broker_identity()
    if not isinstance(d, dict): return None
    c, a, n = d.get("connection"), d.get("automation"), d.get("days")
    if not (isinstance(c, str) and re.fullmatch(CONNECTION, c) and isinstance(a, str) and re.fullmatch(UUID, a)
            and type(n) is int and 1 <= n <= 365 and isinstance(b, str) and re.fullmatch(UUID, b)): return None
    if not broker_ok(b): return None
    return {"connection": c, "automation": a, "days": n, "broker": b}


def account_grant(provider):
    """the Grant a person's account of `provider` needs (the declaration account.grant:<provider>: {connection, automation, days})
    and the broker's identity -> {connection, automation, days, broker}, or None: that provider feeds no automation"""
    d, b = declared().get("account.grant:%s" % provider) if isinstance(provider, str) else None, broker_identity()
    if not isinstance(d, dict): return None
    c, a, n = d.get("connection"), d.get("automation"), d.get("days")
    if not (isinstance(c, str) and re.fullmatch(CONNECTION, c) and isinstance(a, str) and re.fullmatch(UUID, a)
            and type(n) is int and 1 <= n <= 365 and isinstance(b, str) and re.fullmatch(UUID, b)): return None
    return {"connection": c, "automation": a, "days": n, "broker": b}


def account_grant_write(cfg, person, session, provider, cid):
    """after the consent of one of the person's accounts: their Grant on the Connection that provider's accounts key (written once, as the
    Person, at their own key grant:<connection>:<automation>; `change` for the broker, which writes `active`, `see` for the operator),
    then the broker makes it active for this account. -> True when active (or the provider feeds nothing), False on any fault."""
    d = account_grant(provider)
    if not d: return True
    try:
        op = _operator()
        if not op: return False
        exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + d["days"] * 86400))
        key = "grant:%s:%s" % (d["connection"], d["automation"])
        # a repeat of the same key is an "existing" answer (the first write's links stand): its id is the Grant's id
        gid = str(S.write(person, [{"op": "node", "key": key, "as": "t",
                                    "body": {"kind": "Grant", "connection": d["connection"], "person": person, "automation": d["automation"], "expires": exp}},
                                   {"op": "link", "src": d["broker"], "dst": "t", "kind": "change"},
                                   {"op": "link", "src": str(op), "dst": "t", "kind": "see"}])[0]["id"])
        grant_sight(person, d["connection"], d["automation"])   # the Grant's holder sees what it is a Grant on, while it is live
        st, a = call(cfg, "human", person, session, "POST", "/api/connections/%s/grant" % cid,
                     json.dumps({"grant": gid}, separators=(",", ":")).encode())
        return st == 200 and isinstance(a, dict) and a.get("state") == "active"
    except Exception:
        return False


def grant_states(person, gid, broker):
    """-> None when the person sees no Grant at gid, else the set of states the broker's identity wrote on it (read as the person)"""
    with S.tx(str(person)) as c:
        if not c.execute("SELECT 1 FROM node WHERE id = %s AND core_may_see(id)", (gid,)).fetchone(): return None
        return {r[0] for r in c.execute("SELECT body->>'state' FROM fact WHERE node = %s AND by = %s AND body->>'kind' = 'grant'",
                                        (gid, broker)).fetchall()}


def identity_only(url):
    """Google's own sign-in address asking for who the person is and nothing else (scopes within openid, email, profile; no
    offline access): the one connect that may skip Google's screen"""
    if not isinstance(url, str) or not url.startswith(signin.AUTH_URL + "?"): return False
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    sc = q.get("scope") or []
    if len(sc) != 1 or not sc[0].split() or not set(sc[0].split()) <= ID_ONLY: return False
    return (q.get("access_type") or ["online"]) == ["online"]


def sign_in_next(ss, gid, opened=None):
    """step 2, right after sign-in: the person's Grant at gid when it has no `active` by the broker -> (Google's address, the binding
    cookie), else None. The broker is asked as the person (human role, their new session) to start that Grant's sign-in (no login_hint:
); its answer must be Google's own and ask for identity only. Any fault, a broker that does not answer,
    a Grant that ended or is active: None, and sign-in lands on the panel. Nothing logs the address, state or answer."""
    cfg, d = CFG, first_grant()
    if not cfg or not d or not gid: return None
    try:
        st = grant_states(ss[0], gid, d["broker"])
        if st is None or st & {"active", "revoked", "expired"}: return None
        code, a = call(cfg, "human", ss[0], ss[1], "POST", "/api/broker-grants/%s/authorize" % gid,
                       b"{}", timeout=SIGNIN_BROKER_S)   # no login_hint: the broker takes the Person from the signed call
        url = a.get("authorize_url") if code == 200 and isinstance(a, dict) else None
        state = state_of(url)
        if not state or not identity_only(url): return None
        return url, bind(cfg, ss, state, False, opened)
    except Exception: return None


# ---- the door for a named Connection -------------------------------------------------------------
# POST /api/connections/<connection>         {call, args?, node?}                one broker.v1 request (step 5)
# POST /api/connections/<connection>/stream  {call, args?, node, after?}         one held feed for readers (step 6)
# The browser's own session only, an allow-list or an open Person's, never a token; a write from this site's own Origin (step 4).
# Without `node` the caller is the owner and the request goes under their own Grant. With it, the node must be one the caller may
# see, of the kind the settings name, written (its current revision) by a member of the group the settings name; its owner is the
# Person whose account group holds change on the Collection the node's writer filed it in, and whose one service user record
# (bound_user: found by its `about` link, written by the identity first_grant names) names the node's user id. A reader makes only the calls the
# settings name as a reader's, and each is bound to that one node (security review 28 Nov, HIGH): its args are taken from the node's own
# body by the settings' binding {arg: field}, never from the reader; a reader who sends any other arg or value is refused. A call that
# binds nothing (a list over all the owner has) is never a reader's. Whatever fails answers "not found" and sends nothing to the
# broker. This file builds no key: the owner's Grant is found and checked by worker.door_grant.
DOOR_CALL = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
DOOR_PRESS = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")   # one press (door_body)
DOOR_ARG = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
DOOR_PATH = re.compile(r"/api/connections/(%s)(/stream)?" % CONNECTION)
FEED_RECHECK_S, FEED_KEEP = 15.0, 500


def door_settings():
    """the door's part of the declaration account.first_grant: {service, kind, writers, reader_calls, collection} beside first_grant's -> one dict, or
    None (the door answers "no such path"). collection: the key, in an account group's own key space, of the Collection those
    nodes are filed in. service: the service name binding.field reads (<service>_user); writers: the id of the Group whose
    members write the nodes a reader reads (of the kind `kind`); reader_calls: the calls a reader who is not the owner may make (at most 16),
    each {call: {arg: field}} with 1 to 8 bindings: the call's args, all of them, are the node's own body fields (reader_args). A list of
    names, or a call that binds nothing, is not a door setting."""
    import binding
    d = first_grant()
    if not d: return None
    v = declared().get("account.first_grant") or {}
    svc, wr, rc, kd, ck = v.get("service"), v.get("writers"), v.get("reader_calls"), v.get("kind"), v.get("collection")
    if not (isinstance(ck, str) and re.fullmatch(ENTRY_KEY, ck) and isinstance(kd, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", kd) and isinstance(svc, str) and binding.SERVICE.fullmatch(svc) and isinstance(wr, str) and re.fullmatch(UUID, wr)
            and connections_doors.reader_calls_ok(rc)): return None
    return dict(d, service=svc, kind=kd, writers=wr, reader_calls={x: dict(bd) for x, bd in rc.items()}, collection=ck,
                bytes_calls=bytes_settings(v.get("bytes_calls")), bytes_limits=bytes_limits(v.get("bytes_limits")))


# ---- the bytes door: a declared call whose answer is bytes, read by the browser itself (playback, 29 Nov 2026) ----------------
# GET /api/connections/<connection>/<call>/<node>/<value>. A media element's request: the owner's own browser session (no token),
# the same site only (Sec-Fetch-Site: same-origin, refused when absent), ids only in the path. The node is the owner's own
# (node_owner; a reader is refused: there is no shared reader). The call's args are the node's own fields by the settings'
# binding plus the one value in the path, checked on the far side against the call's declared bind, which carries the
# bytes (broker.v1 /bytes). Limits are settings: open reads per person and per process, the seconds one read may last, the most
# bytes one read may carry. One fact on the node for a person's first read of a value within PLAY_SECONDS: who, the call; no bytes.
BYTES_PATH = re.compile(r"/api/connections/(%s)/(%s)/(%s)/([A-Za-z0-9_-]{1,64})" % (CONNECTION, DOOR_CALL.pattern, UUID))
BYTES_LIMITS = {"per_person": 2, "per_process": 8, "read_seconds": 600, "ceiling": 536870912}
BYTES_CHUNK, PLAY_SECONDS = 65536, 600
BYTES_OPEN, BYTES_LK, PLAYED = {}, threading.Lock(), {}  # type: ignore[var-annotated]


def bytes_settings(v):
    """account.first_grant.bytes_calls -> {call: {"bind": {arg: field}, "value": arg}}, at most 8 calls; anything else -> {}"""
    if not isinstance(v, dict) or len(v) > 8: return {}
    out = {}
    for c, s in v.items():
        if not (isinstance(c, str) and DOOR_CALL.fullmatch(c) and isinstance(s, dict) and set(s) == {"bind", "value"}): return {}
        b, a = s["bind"], s["value"]
        if not (isinstance(b, dict) and 1 <= len(b) <= 8 and all(isinstance(x, str) and DOOR_ARG.fullmatch(x) and isinstance(f, str)
                and DOOR_ARG.fullmatch(f) for x, f in b.items()) and isinstance(a, str) and DOOR_ARG.fullmatch(a) and a not in b): return {}
        out[c] = {"bind": dict(b), "value": a}
    return out


def bytes_limits(v):
    """account.first_grant.bytes_limits over BYTES_LIMITS: whole numbers, each at least 1; the ceiling at most 512 MiB"""
    out = dict(BYTES_LIMITS)
    if isinstance(v, dict):
        for k, x in v.items():
            if k in out and isinstance(x, int) and not isinstance(x, bool) and x >= 1: out[k] = min(x, BYTES_LIMITS["ceiling"]) if k == "ceiling" else x
    return out


def bytes_door(h, m, conn, call, tid, value):
    """the bytes door (see above): every refusal answers before anything is sent on"""
    import worker
    d = door_settings()
    if connections_bytes.bytes_refused(h, m, d, conn, call): return
    ds = door_session(h)
    if not ds: return h.send(401, {"error": "sign in first"})
    me, spec, lim = ds[0], d["bytes_calls"][call], d["bytes_limits"]
    got = node_owner(me, tid, d, want_body=True)
    if not got[0]:
        record_refusal(me, got[1])
        return h.send(404, {"error": "not found"})
    if got[0] != me: return h.send(404, {"error": "not found"})          # owner-only: there is no shared reader
    args = connections_bytes.bytes_args(got, spec, value)
    if args is None: return h.send(404, {"error": "not found"})
    rng = h.headers.get("Range")
    if rng is not None and not re.fullmatch(A_RANGE, rng): return h.send(416, {"error": "one byte range"})
    with BYTES_LK:
        mine, alln = BYTES_OPEN.get(me, 0), sum(BYTES_OPEN.values())
        if mine >= lim["per_person"] or alln >= lim["per_process"]:
            return h.send(429, {"error": "too many open reads", "limit": "per_person" if mine >= lim["per_person"] else "per_process"},
                          headers=[("Retry-After", "5")])
        BYTES_OPEN[me] = mine + 1
    try:
        st, r = worker.door_bytes(me, d["connection"], call, args, rng, d["automation"], d["broker"])
        if st != 200: return h.send(st, r)
        played(me, tid, call, value)
        connections_bytes.bytes_pipe(h, r, lim)
    finally:
        with BYTES_LK:
            BYTES_OPEN[me] = BYTES_OPEN.get(me, 1) - 1
            if BYTES_OPEN[me] <= 0: BYTES_OPEN.pop(me, None)


A_RANGE = r"bytes=[0-9]{1,12}-([0-9]{1,12})?"


def played(me, tid, call, value):
    """one fact on the node for a person's first read of a value within PLAY_SECONDS (a seek back to the start inside that window
    is the same play); a failed write is not retried. -> True when a fact was written now"""
    k, now = (str(me), str(tid), call, value), time.monotonic()
    with BYTES_LK:
        if now - PLAYED.get(k, -PLAY_SECONDS) < PLAY_SECONDS: return False
        PLAYED[k] = now
        if len(PLAYED) > 10000: PLAYED.clear()
    try: S.write(str(me), [{"op": "fact", "node": str(tid), "body": {"kind": "read", "door": "connections", "call": call}, "source": "connections"}])
    except Exception: return False
    return True


def reader_args(body, bind, sent):
    """a reader's call bound to its one node (security review 28 Nov, HIGH): the args are {arg: body[field]} for each binding, a
    non-empty string or a whole number from the node's own body; the reader may send none of them or exactly those values, nothing
    else -> the args, or None (not found)"""
    if not isinstance(body, dict) or not isinstance(sent, dict): return None
    out = {}
    for a, f in bind.items():
        v = body.get(f)
        if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and v)): return None
        out[a] = v
    if any(k not in out or isinstance(sent[k], bool) or type(sent[k]) is not type(out[k]) or sent[k] != out[k] for k in sent): return None
    return out


def node_owner(reader, tid, d, want_body=False):
    """step 4 -> (owner, the node's user id), or (None, why) with why "none" (not found) or "many" (more than one match). The
    review's three conditions (27 Nov): (a) the account group is the Group whose own key space the Collection sits in (the
    Person's own key account-group:<person>; worker.account_group_of / in_key_space), never just any holder of change, so the
    writers' group and any other group given change never resolve; (b) the record counts only from the identity first_grant names,
    for its revision and its link (bound_user), and it must name that same Person; (c) exactly one match: two filings by the
    writer, a second member of the group, or two records answer not found. Reads: the node as the reader; its filing (filed_in,
    each link's writer) as its writer; the group as the operator; its members as the Person; the record by bound_user.
    want_body: the answer is (owner, user id, the node's body as read here), the body a reader's args are bound to."""
    if not (isinstance(tid, str) and re.fullmatch(UUID, tid)): return None, "none"
    got = connections_doors.owner_node(reader, tid, d)
    if got is None: return None, "none"
    b, uid, w = got
    with S.tx(w) as c:                                         # filed_in with each link's writer: only the writer's own filing counts
        cs = c.execute("SELECT dst::text FROM link WHERE src = %s AND kind = 5 AND by = %s", (tid, w)).fetchall()
        if len(cs) != 1: return None, ("many" if cs else "none")
        coll = cs[0][0]
        gs = [x[0] for x in c.execute("SELECT src::text FROM link WHERE dst = %s AND kind = 3 AND (until IS NULL OR until > now()) "
                                      "ORDER BY src LIMIT 16", (coll,)).fetchall()]
    owners = connections_doors.group_owners(gs, coll, d, uid)
    if owners is None or len(owners) > 1: return None, "many"
    if not owners: return None, "none"
    return (owners.pop(), uid, b) if want_body else (owners.pop(), uid)


def door_body(raw, stream):
    """the door's body -> (call, args, node, after, press) or a refusal text. press: the caller's one id for one press (a uuid), so a re-sent
    request is the same call (worker.door_request); a stream call has none"""
    try: b = json.loads(raw) if raw else {}
    except ValueError: return "body is not JSON"
    if not isinstance(b, dict) or set(b) - {"call", "args", "node"} - ({"after"} if stream else {"press"}): return "the body is {call, args, node}"
    why = connections_doors.door_refusal(b, stream)
    if why: return why
    a = b.get("args") if b.get("args") is not None else {}
    af, pr = b.get("after"), b.get("press")
    return b["call"], a, b.get("node"), af, (pr.lower() if pr else None)


def door(h, m, p, conn, stream):
    """the door for a named Connection (steps 4, 5, 6); conn: the path's connection name"""
    import worker
    d = door_settings()
    if not d or conn != d["connection"]: return h.send(404, {"error": "no such path"})
    if m != "POST": return h.send(405, {"error": "POST only"}, headers=[("Allow", "POST")])
    ds = door_session(h)                                       # step 4: the browser's session, an open Person's too; never a token
    if not ds: return h.send(401, {"error": "sign in first"})
    if not signin.same_site_write(signin.CFG, h): return h.send(403, {"error": "a write needs this site's own Origin"})
    n = int(h.headers.get("Content-Length") or 0)
    if n > BODY_CAP: h.close_connection = True; return h.send(413, {"error": "too large"}, headers=[("Connection", "close")])
    got = door_body(h.rfile.read(n) if n else b"", stream)
    if isinstance(got, str): return h.send(400, {"error": got})
    call, args, tid, after, press = got
    me = ds[0]
    if tid is None: owner = me
    else:
        got = node_owner(me, tid, d, want_body=True)
        if not got[0]:
            record_refusal(me, got[1])                         # recorded, at most one an hour (review condition c)
            return h.send(404, {"error": "not found"})
        owner = got[0]
        if owner != me:                                        # a reader: only a reader's call, its args the node's own (review 28 Nov, HIGH)
            if call not in d["reader_calls"]: return h.send(404, {"error": "not found"})
            args = reader_args(got[2], d["reader_calls"][call], args)
            if args is None: return h.send(404, {"error": "not found"})
    if not stream:
        st, a = worker.door_request(owner, d["connection"], call, args, d["automation"], d["broker"], press=press, by=me)
        return h.send(st, a)
    return feed_join(h, me, owner, tid, d, call, args, after)


def reader_read(me, tid, call, pick=None, after=None, lim=None, args=None):
    """a declared read tool's `connection` step: the door's reader path for one node, with the caller's
    own identity in place of a browser session. The node must be one the caller may see, of the settings' kind, owned as node_owner
    finds it (the review's three conditions); the call must be one of the settings' reader_calls, whoever the caller is (not an
    owner's call that binds nothing: no list over all an owner has, and no write); its args are the node's own body fields by the
    settings' binding (reader_args, the caller sends none); a refusal is recorded (record_refusal) and answers "not found"; the
    request is worker.door_request's, under the owner's Grant, by the caller. pick: a JSON pointer to a list in the answer, then
    after (skip that many) and lim (at most that many, 1..500) slice it; total says how long the list is, next where to go on.
    -> the upstream answer, as the door passes it. A person's own service (a KeyConnection) is own_keys.read's:
    its call and args are the caller's, within what its owner said yes to on the page, which the broker keeps."""
    import worker, own_keys
    if CFG and own_keys.S is not None and own_keys.record(me, tid) is not None: return own_keys.read(me, tid, call, args)
    d = door_settings() if CFG else None
    if not d: raise S.Fail(404, "not found")
    if not (isinstance(call, str) and DOOR_CALL.fullmatch(call) and call in d["reader_calls"]): raise S.Fail(404, "not found", reason="not_a_reader_call")
    if not (isinstance(tid, str) and re.fullmatch(UUID, tid)): raise S.Fail(400, "node is a node's id")
    got = node_owner(me, tid, d, want_body=True)
    if not got[0]:
        record_refusal(me, got[1])
        raise S.Fail(404, "not found")
    args = reader_args(got[2], d["reader_calls"][call], {})
    if args is None: raise S.Fail(404, "not found")
    st, a = worker.door_request(got[0], d["connection"], call, args, d["automation"], d["broker"], by=me)
    if st != 200: raise S.Fail(st, (a or {}).get("error") if isinstance(a, dict) else "the connection refused", reason="connection")
    if pick is None: return a
    return connections_doors.pick_list(a, pick, after, lim)


FEEDS, FEEDS_LK = {}, threading.Lock()  # type: ignore[var-annotated]


class Feed:
    """one upstream stream call for (connection, owner, call, args) in this process; readers join it (step 6)"""
    def __init__(s, key, resp):
        s.key, s.resp, s.lines, s.readers, s.cv, s.over = key, resp, [], 0, threading.Condition(), False
        threading.Thread(target=s.pump, daemon=True, name="feed").start()

    def pump(s):
        try:
            for raw in s.resp:
                try: x = json.loads(raw)
                except ValueError: continue
                if not (isinstance(x, dict) and isinstance(x.get("mark"), int) and isinstance(x.get("line"), str)): continue
                with s.cv:
                    s.lines.append((x["mark"], x["line"])); del s.lines[:-FEED_KEEP]; s.cv.notify_all()
        except Exception: pass
        finally:
            with s.cv: s.over = True; s.cv.notify_all()
            s.end()

    def end(s):
        with FEEDS_LK:
            if FEEDS.get(s.key) is s: del FEEDS[s.key]
        try: s.resp.close()
        except Exception: pass


def feed_join(h, me, owner, tid, d, call, args, after):
    """a reader joins the feed (one upstream for each connection, owner, call and args in this process), as a held answer of
    application/x-ndjson lines {mark, line}; its right to the node is asked again every FEED_RECHECK_S; a reader whose right
    ended is dropped; the last reader leaving ends the upstream call."""
    key = (d["connection"], owner, call, json.dumps(args, sort_keys=True, separators=(",", ":")))
    f, st, r = connections_doors.feed_get(key, owner, d, call, args, after)
    if f is None: return h.send(st, r)
    mark = after if isinstance(after, int) else -1
    try:
        h.send_response(200)
        for k, v in (("Content-Type", "application/x-ndjson"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = 200
        S.long_lived(); S.unheld(h)                  # C3b: an open answer for minutes: each recheck keeps its own bound; a roll does not wait for it
        checked = time.monotonic()
        while True:
            with f.cv:
                new = [x for x in f.lines if x[0] > mark]
                if not new and not f.over: f.cv.wait(FEED_RECHECK_S); new = [x for x in f.lines if x[0] > mark]
                over = f.over
            for mk, line in new:
                h.wfile.write(json.dumps({"mark": mk, "line": line}, separators=(",", ":")).encode() + b"\n"); mark = mk
            if new: h.wfile.flush()
            if over and not new: break
            if time.monotonic() - checked >= FEED_RECHECK_S:
                checked = time.monotonic()
                if not connections_doors.feed_right(me, tid, d, owner, call, args): break   # the reader's right ended, or the node now binds other args: dropped
    except (OSError, ValueError): pass
    finally:
        with FEEDS_LK:
            f.readers -= 1
            last = f.readers <= 0
        if last: f.end()


# ---- the owner's relay doors: a caller's own words from a Connection, passed through and never stored --
# GET /api/connections/<connection>/stream/<call>/<value>/...   text/event-stream: each line of the far side's socket as one event,
#                                                               unchanged (data:), its mark as the event id (Last-Event-ID resumes)
# GET /api/connections/<connection>/call/<call>/<value>/...     one answer (broker.v1 request with relay: the broker keeps no copy)
# GET /api/connections/<connection>/bytes/<call>/<value>/...    the bytes as they arrive; one Range passed through, the far side's
#                                                               Content-Range and status (206) passed back
# The caller is the owner: the browser's own session (the allow-list's or an open person's, who has their own Grant), never a
# token, this site only (Sec-Fetch-Site same-origin), no node bound. The caller's own Grant on the connection is found and checked
# as the worker checks it (worker.door_grant: grant_problem, an ended Grant included) before anything is sent; the broker holds the
# key and allows only the calls its pin lists as relay calls on the pinned host. The values are the call's args in the order the
# settings name (account.first_grant.own_calls: {call: {door: stream|call|bytes, args: [names]}}, at most 8). Nothing is written:
# no node, no fact, no line with a value or a word. Limits (account.first_grant.own_limits over OWN_LIMITS): open streams, calls and
# reads per person and per process, the seconds one stream or read may last.
OWN_PATH = re.compile(r"/api/connections/(%s)/(stream|call|bytes)/(%s)((?:/[A-Za-z0-9_-]{1,128}){1,8})" % (CONNECTION, DOOR_CALL.pattern))
OWN_MEDIA = re.compile(r"(audio|video)/[a-z0-9][a-z0-9.+-]{0,63}")   # the bytes door's Content-Type: a media type, else octet-stream
OWN_LIMITS = {"streams_per_person": 4, "calls_per_person": 4, "bytes_per_person": 2, "per_process": 64,
              "stream_seconds": 14400, "read_seconds": 600, "ceiling": 536870912}
OWN_OPEN, OWN_LK = {}, threading.Lock()  # type: ignore[var-annotated]
OWN_RECHECK_S = 15.0


def own_calls(v):
    """account.first_grant.own_calls -> {call: {"door": stream|call|bytes, "args": [names]}}, at most 8; anything malformed -> {}"""
    if not isinstance(v, dict) or len(v) > 8: return {}
    out = {}
    for c, s in v.items():
        if not (isinstance(c, str) and DOOR_CALL.fullmatch(c) and isinstance(s, dict) and set(s) == {"door", "args"}
                and s["door"] in ("stream", "call", "bytes") and isinstance(s["args"], list) and 1 <= len(s["args"]) <= 8
                and all(isinstance(a, str) and DOOR_ARG.fullmatch(a) for a in s["args"]) and len(set(s["args"])) == len(s["args"])): return {}
        out[c] = {"door": s["door"], "args": list(s["args"])}
    return out


def own_limits(v):
    """account.first_grant.own_limits over OWN_LIMITS: whole numbers, each at least 1; the ceiling at most 512 MiB"""
    out = dict(OWN_LIMITS)
    if isinstance(v, dict):
        for k, x in v.items():
            if k in out and isinstance(x, int) and not isinstance(x, bool) and x >= 1: out[k] = min(x, OWN_LIMITS["ceiling"]) if k == "ceiling" else x
    return out


def own_settings():
    """first_grant plus its own_calls and own_limits, or None (the doors answer "no such path")"""
    d = first_grant()
    if not d: return None
    v = declared().get("account.first_grant") or {}
    return dict(d, own_calls=own_calls(v.get("own_calls")), own_limits=own_limits(v.get("own_limits")))


def own_slot(me, kind, lim):
    """one open stream, call or read for the person -> None, or the limit it would pass"""
    per = {"stream": "streams_per_person", "call": "calls_per_person", "bytes": "bytes_per_person"}[kind]
    with OWN_LK:
        mine, alln = OWN_OPEN.get((me, kind), 0), sum(OWN_OPEN.values())
        if mine >= lim[per]: return per
        if alln >= lim["per_process"]: return "per_process"
        OWN_OPEN[(me, kind)] = mine + 1
    return None


def own_free(me, kind):
    with OWN_LK:
        n = OWN_OPEN.get((me, kind), 1) - 1
        if n <= 0: OWN_OPEN.pop((me, kind), None)
        else: OWN_OPEN[(me, kind)] = n


def own_door(h, m, conn, kind, call, values):
    """the owner's relay doors (see above): every refusal answers before anything is sent on"""
    import worker
    d = own_settings()
    spec = d["own_calls"].get(call) if d and conn == d["connection"] else None
    if not spec or spec["door"] != kind: return h.send(404, {"error": "no such path"})
    vals = values.split("/")[1:]
    if len(vals) != len(spec["args"]): return h.send(404, {"error": "no such path"})
    if m != "GET": return h.send(405, {"error": "GET only"}, headers=[("Allow", "GET")])
    if int(h.headers.get("Content-Length") or 0): return h.send(400, {"error": "no body"})
    if h.headers.get("Authorization") is not None: return h.send(403, {"error": "the browser session only, never a token"})
    if h.headers.get("Sec-Fetch-Site") != "same-origin": return h.send(403, {"error": "this site only"})
    if h.headers.get("Sec-Fetch-Dest") not in ("empty", "audio", "video"): return h.send(403, {"error": "a page's fetch only"})
    ds = door_session(h)
    if not ds: return h.send(401, {"error": "sign in first"})
    me, lim, args = ds[0], d["own_limits"], dict(zip(spec["args"], vals, strict=False))
    rng = h.headers.get("Range") if kind == "bytes" else None
    if rng is not None and not re.fullmatch(A_RANGE, rng): return h.send(416, {"error": "one byte range"})
    full = own_slot(me, kind, lim)
    if full: return h.send(429, {"error": "too many open", "limit": full}, headers=[("Retry-After", "5")])
    try:
        if kind == "call":
            st, a = worker.door_request(me, d["connection"], call, args, d["automation"], d["broker"], relay=True)
            return h.send(st, a, headers=[("Cache-Control", "private, no-store")])
        if kind == "bytes": return own_bytes(h, worker, me, d, call, args, rng, lim)
        return own_stream(h, worker, me, d, call, args, lim)
    finally: own_free(me, kind)


def own_bytes(h, worker, me, d, call, args, rng, lim):
    st, r = worker.door_bytes(me, d["connection"], call, args, rng, d["automation"], d["broker"])
    if st != 200: return h.send(st, r, headers=[("Cache-Control", "private, no-store")])
    try:
        h.send_response(r.status)
        ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()   # media only: the far side never serves a page here
        h.send_header("Content-Type", ct if OWN_MEDIA.fullmatch(ct) else "application/octet-stream")
        for k in ("Content-Length", "Content-Range", "Accept-Ranges"):
            v = r.headers.get(k)
            if v: h.send_header(k, v)
        for k, v in (("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"), ("Content-Disposition", "inline"),
                     ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = r.status
        sent, until = 0, time.monotonic() + lim["read_seconds"]
        while time.monotonic() < until:
            chunk = r.read(BYTES_CHUNK)
            if not chunk: break
            sent += len(chunk)
            if sent > lim["ceiling"]: break
            h.wfile.write(chunk)
    except (OSError, ValueError): pass
    finally:
        try: r.close()
        except Exception: pass


def own_stream(h, worker, me, d, call, args, lim):
    """the far side's lines as server-sent events: each line unchanged (one data: field per line of it), its mark as the id; the
    caller's Grant is checked again every OWN_RECHECK_S and the stream ends when it no longer holds, or after stream_seconds"""
    last = h.headers.get("Last-Event-ID")
    after = int(last) if isinstance(last, str) and last.isdigit() and len(last) <= 15 else None
    st, r = worker.door_stream(me, d["connection"], call, args, d["automation"], d["broker"], after)
    if st != 200: return h.send(st, r, headers=[("Cache-Control", "private, no-store")])
    try:
        h.send_response(200)
        for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("X-Accel-Buffering", "no"), ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = 200
        S.long_lived(); S.unheld(h)
        until, checked = time.monotonic() + lim["stream_seconds"], time.monotonic()
        for raw in r:
            if time.monotonic() >= until: break
            try: x = json.loads(raw)
            except ValueError: continue
            if not (isinstance(x, dict) and isinstance(x.get("mark"), int) and isinstance(x.get("line"), str)): continue
            ev = "id: %d\n" % x["mark"] + "".join("data: %s\n" % part for part in x["line"].split("\n")) + "\n"
            h.wfile.write(ev.encode()); h.wfile.flush()
            if time.monotonic() - checked >= OWN_RECHECK_S:
                checked = time.monotonic()
                if worker.door_grant(me, d["connection"], d["automation"], d["broker"], call)[1]: break   # the Grant ended: so does the stream
    except (OSError, ValueError): pass
    finally:
        try: r.close()
        except Exception: pass


# ---- the doors ----------------------------------------------------------------------------------------------------------------
PRESS = re.compile(r"/api/connections/(%s)/connect" % NAME)


def presses():
    """the declared presses: each connect:<name> {do: setup|hook, title, text, ...} landed on "all"; anything malformed is left out
    (its link 404s)."""
    v = {k[len("connect:"):]: x for k, x in declared().items() if k.startswith("connect:")}
    out = {}
    for n, d in (v.items() if isinstance(v, dict) else ()):
        if connections_press.press_ok(n, d): out[n] = d
    return out


def sensors():
    """the broker sensors this core forwards to: each sensor:<name> declared true on "all"; anything else 404s here, so a new broker
    sensor route is reachable only once it is declared (fails closed: nothing declared, no sensors)"""
    v = [k[len("sensor:"):] for k, x in declared().items() if k.startswith("sensor:") and x is True]
    return {n for n in v if isinstance(n, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,40}", n)} if isinstance(v, list) else set()


def providers():
    """what POST /api/setup may ask for here: the providers of the declared setup presses"""
    return sorted({d["provider"] for d in presses().values() if d["do"] == "setup"})

def bind(cfg, ss, state, grant, opened=None):
    """the binding cookie for a broker state: binds the browser, the person and their session (re-checked at the callback: signed
    out or no longer admitted -> refused), the state. opened: door_session's, of an open person whose return this core started
   , so callback admits that open person for this one return; None: the allow-list only, as before"""
    actor, session, addr, hd = ss[:4]
    b = {"g": signin.CFG["gen"], "p": actor, "s": session, "e": addr, "hd": hd,
         "h": hashlib.sha256(state.encode()).hexdigest(), "t": int(time.time()), "grant": bool(grant)}
    if opened: b["o"], b["u"] = True, opened[0]
    if opened and len(opened) > 1: b["i"] = opened[1]
    return signin.cookie(signin.CFG, cfg["cookie"], signin.seal(cfg["k"], b), STATE_SECONDS, "Lax")


def consent(cfg, ss, a, grant, opened=None):
    """the consent cookie for the broker's answer to authorize -> (header, state) or None: Google's own consent URL that makes
    Google ask him (review connect-confirm-1123 C2), bound by bind()"""
    state = state_of(a.get("authorize_url")) if isinstance(a, dict) else None
    if not state: return None
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(a["authorize_url"]).query)
    if "consent" not in " ".join(q.get("prompt") or []).split(): return None   # Google always asks him (review connect-confirm-1123 C2)
    return bind(cfg, ss, state, grant, opened), state


def gate(h, path, d):
    """the press-link rule (review connect-confirm-1123): True to go on; False when it has answered (refused, or the press page) and
    the caller stops. Never h.send's own return (None): a caller that went on after an answer made the hook or ran setup without
    the press and wrote a second response on the same connection (security triage 26 Nov)"""
    if h.headers.get("Authorization") is not None:
        h.send(403, {"error": "the signed-in person's own: the browser session, never a token"}); return False
    H = h.headers.get
    # a top-level document load the person made (review connect-confirm-1123 C1): never a fetch, an iframe, a prefetch or a prerender
    if H("Sec-Fetch-Mode") != "navigate" or H("Sec-Fetch-Dest") != "document" or H("Sec-Purpose") is not None or H("Purpose") is not None:
        refuse(h, "Open this link from the brain itself.", []); return False
    if H("Sec-Fetch-Site") != "same-origin" or H("Sec-Fetch-User") != "?1":
        # from anywhere else (a chat, an email, a native app, typed, a sandboxed brain page: opaque origin): nothing is set up; this
        # origin's own page asks for his one press, a same-origin user navigation to this link (a
        # page's link was refused; review connect-confirm-1123 #4: typed or native-app links get the press too). Never framed.
        confirm(h, path, d); return False
    return True


def connect(h, cfg, path, d):
    """GET /api/connections/<name>/connect, a declared "setup" press: setup, authorize, then the provider's consent screen (the person's
    one click); after that consent the callback grants the brain a read of what was connected (grant_days, from the Limits record)"""
    if not gate(h, path, d): return None
    ds = door_session(h)                          # the allow-list's or an open person's browser session; never a token
    if not ds: return refuse(h, "Sign in first, then open this link again.", [], 401)
    ss, once = ds[:4], ds[4]
    actor, session = ss[0], ss[1]
    st, a = call(cfg, "human", actor, session, "POST", "/api/setup",
                 json.dumps({"provider": d["provider"], "label": d["label"]}, separators=(",", ":")).encode())
    cid = a.get("connection_id") if st == 200 and isinstance(a, dict) else None
    if not isinstance(cid, str) or not re.fullmatch(CID, cid): return refuse(h, "It could not be set up. Please try again.", [])
    st, a = call(cfg, "human", actor, session, "POST", "/api/connections/%s/authorize" % cid, b"{}")
    c = consent(cfg, ss, a, True, once) if st == 200 else None
    if not c: return refuse(h, "It could not be set up. Please try again.", [])
    return h.send(302, raw=b"", ctype="text/plain", headers=signin.OWN + [("Location", a["authorize_url"]), c[0]])


def hook(h, cfg, path, d):
    """GET /api/connections/<name>/connect, a declared "hook" press: the person's press makes a hook at the broker with the declared label
    scheme and spec (its secret generated there; the broker checks the spec) and shows its URL and secret ONCE on the declared page. Nothing is shown again: a lost
    secret means pressing again (a new hook; at most 20 per person at the broker)."""
    if not gate(h, path, d): return None
    ss = the_session(h)
    if not ss: return refuse(h, "Sign in first, then open this link again.", [], 401)
    st, a = call(cfg, "human", ss[0], ss[1], "POST", "/api/hooks",
                 json.dumps({"label": d["label"], "scheme": d["scheme"], "spec": d["spec"]}, separators=(",", ":")).encode())
    if st == 409: return refuse(h, "You have the most webhooks the brain keeps for one person (20). Remove one before making another.", [], 409)
    hid, sec = (a.get("hook_id"), a.get("secret")) if st == 200 and isinstance(a, dict) else (None, None)
    if not (isinstance(hid, str) and re.fullmatch(HID, hid) and isinstance(sec, str) and re.fullmatch(r"[0-9a-f]{64}", sec)):
        return refuse(h, "The webhook could not be made. Please try again.", [])
    url, pg, e = signin.CFG["origin"] + "/hooks/" + hid, d["page"], html.escape
    body = ("<!doctype html><meta charset=utf-8><title>%s</title><body style='font-family:system-ui;max-width:34rem;margin:4rem auto'>"
            "<h1>%s</h1><p>%s The secret is shown only this once.</p><p>Webhook URL<br><code>%s</code></p><details><summary>Show the"
            " webhook secret</summary><p><code>%s</code></p></details><p>%s</p><p><a href='%s'>Back</a></p></body>"
            % (e(d["label"]), e(pg["h1"]), e(pg["lead"]), url, sec, e(pg["after"]), signin.LANDING))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8",
                  headers=signin.OWN + [("Cross-Origin-Opener-Policy", "same-origin"), ("Cache-Control", "no-store")])

def _answer_doors(h, m, p, cfg):
    pm = PRESS.fullmatch(p)
    if pm:
        d = presses().get(pm.group(1))
        if not d: h.send(404, {"error": "no such path"})
        elif m != "GET": h.send(405, {"error": "GET only"}, headers=[("Allow", "GET")])
        elif int(h.headers.get("Content-Length") or 0): h.send(400, {"error": "no body"})
        else: (connect if d["do"] == "setup" else hook)(h, cfg, p, d)
        return True
    om = OWN_PATH.fullmatch(p)
    os_ = own_settings() if om else None
    if os_ and om.group(1) == os_["connection"] and om.group(3) in os_["own_calls"]:   # the owner's relay doors (8 Dec 2026): a declared call only
        own_door(h, m, om.group(1), om.group(2), om.group(3), om.group(4)); return True
    bm = BYTES_PATH.fullmatch(p)
    if bm and door_settings() and bm.group(1) == door_settings()["connection"]:   # the bytes door (playback, 29 Nov 2026)
        bytes_door(h, m, bm.group(1), bm.group(2), bm.group(3), bm.group(4)); return True
    dm = DOOR_PATH.fullmatch(p)
    if dm and door_settings() and dm.group(1) == door_settings()["connection"]:   # sign-in: the door for a named Connection
        door(h, m, p, dm.group(1), bool(dm.group(2))); return True
    return False


def _session_press(h, m, path, body):
    """-> (actor, session, ss, once, body); None when it answered"""
    if h.headers.get("Authorization") is not None:
        h.send(403, {"error": "connections and grants are the signed-in person's own: the browser session, never a token"}); return None
    once = None
    if GRANT_CONNECT.fullmatch(path) or OWN_CONNECT.fullmatch(path):   # the allow-list's or an open person's browser session (door_session): their own connect only
        ds = door_session(h)
        ss, once = (ds[:4], ds[4]) if ds else (None, None)
    else: ss = the_session(h)
    if not ss: h.send(401, {"error": "sign in first"}); return None
    if m != "GET" and not signin.same_site_write(signin.CFG, h): h.send(403, {"error": "a write needs this site's own Origin"}); return None
    actor, session = ss[0], ss[1]
    if path == "/api/setup" and body.get("provider") not in providers():
        h.send(400, {"error": "a setup here is for: " + (", ".join(providers()) or "nothing declared")}); return None
    body.pop("owner", None)                  # a person's own doors: the actor is the session's, never a body's
    if path == "/api/setup" and once:      # an open person's setup names the declared label only: one pending setup per provider, not one per label
        body = {"provider": body["provider"], "label": next(d["label"] for d in presses().values() if d["do"] == "setup" and d["provider"] == body["provider"])}
    return actor, session, ss, once, body


def answer(h, m, p, q):
    """server.H.connect: the /api/connections doors"""
    cfg = CFG
    bad = signin.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin.OWN + [("Connection", "close")])
    if p.endswith("/") or h.path != p: return h.send(404, {"error": "no such path"})     # no query, no trailing slash: one spelling
    if _answer_doors(h, m, p, cfg): return
    d = door_of(m, p)
    if not d: return h.send(404, {"error": "no such path"})
    path, role = d
    if role == "sensors" and path.rsplit("/", 1)[1] not in sensors():   # only a sensor the operator declared (review clean-core #4)
        return h.send(404, {"error": "no such path"})
    body = connections_hooks.answer_body(h, m)
    if body is None: return
    if m == "POST" and body.get("owner") is not None and (path in (HOOK_MAKE, HOOK_READ) or re.fullmatch(HOOK_REVOKE, path)):
        return group_hook(h, cfg, path, body)
    got = _session_press(h, m, path, body) if role == "human" else connections_hooks.sensor_actor(h, body)
    if got is None: return
    actor, session, ss, once, body = got
    data = json.dumps(body, separators=(",", ":")).encode() if m == "POST" else b""
    st, a = call(cfg, role, actor, session, m, path, data)
    extra = []
    if path.endswith("/authorize") and st == 200:
        c = consent(cfg, ss, a, False, once)
        if not c: return h.send(502, {"error": "the credential broker's consent URL is not Google's"})
        extra = [c[0]]
    return h.send(st, a if isinstance(a, (dict, list)) else {"answer": a}, headers=extra)


def may_own(me, gid, make):
    """True when `me` may make (make=True) or revoke a hook owned by gid, read as `me` itself (a task token's bound narrows it).
    Both: `me` sees gid and holds live change on it (core_may_change: a change link, not past its end, from `me` or a group of
    its) or is a member of the operator's group (core_is_operator). make also: gid is a Group whose current revision a member of
    the operator's group wrote."""
    with S.tx(me) as c:
        r = c.execute("SELECT v.body, v.by, core_may_change(v.id), core_is_operator(%s::uuid), core_operator_member(v.by) FROM node v "
                      "WHERE v.id = %s AND core_may_see(v.id)", (me, gid)).fetchone()
    if not r: return False
    if not (r[2] or r[3] is True): return False
    if not make: return True
    try: kind = json.loads(r[0]).get("kind")
    except (ValueError, AttributeError): return False
    return kind == "Group" and r[4] is True


def member_of(me, gid):
    """True when `me` is a member of gid (closure kind 1, any depth), read as `me` (the walls show a caller its own memberships)"""
    with S.tx(me) as c:
        return c.execute("SELECT 1 FROM closure WHERE kind = 1 AND node = %s AND anc = %s", (me, gid)).fetchone() is not None


def group_hook(h, cfg, path, body):
    """a hook owned by a group (see the module notes): make, revoke or read, the broker signed for the actor 'group:<id>'"""
    gid = body.pop("owner")
    if not isinstance(gid, str) or not re.fullmatch(UUID, gid): return h.send(400, {"error": "owner is a group's node id"})
    token = (h.headers.get("Authorization") or "").startswith("Bearer ")   # else the session authenticates (server.H.caller)
    me = str(h.caller(session=True))     # a bearer token or the sign-in session; neither (or a forged token): 401
    if getattr(signin.S.AGENT, "limited", None): return h.send(403, {"error": "connections are for the allow-list only"})
    got = connections_hooks.hook_read(h, me, gid, body) if path == HOOK_READ else connections_hooks.hook_write(h, path, me, gid, token, body)
    if got is None: return
    role, session, actor, body = got
    data = json.dumps(body, separators=(",", ":")).encode()
    st, a = call(cfg, role, actor, session, "POST", path, data)
    if path == HOOK_MAKE and st == 200 and isinstance(a, dict) and not record_hook(me, gid, a.get("hook_id")):
        st2, _ = call(cfg, role, actor, session, "POST", "/api/hooks/%s/revoke" % a.get("hook_id"), b"{}")
        return h.send(503 if st2 in (200, 404) else 502, {"error": "the group's hook could not be recorded, so it was not kept"})
    if path == HOOK_MAKE and st == 409: a = {"error": "this group has the most webhooks the brain keeps for one owner (20)"}
    if st == 422: a = {"error": "the broker refused the request body (label, scheme or secret)"}   # never echo what was sent
    return h.send(st, a if isinstance(a, (dict, list)) else {"answer": a})


HOOK_RECORD = "connections"           # the source of a group hook's record fact (not reserved: its maker writes it)


def record_hook(me, gid, hid):
    """True once the group hook hid is recorded on gid, written by its maker `me` (who holds change on gid, or is the operator)"""
    if not isinstance(hid, str) or not re.fullmatch(HID, hid): return False
    try:
        with S.tx(me) as c:
            c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)",
                      (gid, json.dumps({"kind": "group-hook", "hook_id": hid}), HOOK_RECORD))
        return True
    except Exception:
        return False


# the group hooks an erase of `me` would leave live: those `me` made (its facts elsewhere go with it), and every hook recorded on a
# group 13-erase.sql removes with `me` (`me` alone holds lasting change on it and it is in no collection). Read as `me`: a link or
# closure row hidden from `me` only widens the set (more revoked, never fewer)
ERASED_HOOKS = """SELECT DISTINCT f.node::text, f.body->>'hook_id' FROM fact f
 WHERE f.source = %(src)s AND f.body->>'kind' = 'group-hook' AND (f.by = %(me)s OR f.node IN (
   SELECT l.dst FROM link l WHERE l.kind = 3 AND l.src = %(me)s AND l.until IS NULL AND l.dst <> %(me)s
      AND NOT EXISTS (SELECT 1 FROM link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> %(me)s)
      AND NOT EXISTS (SELECT 1 FROM closure k WHERE k.node = l.dst AND k.kind = 5)))"""


def erase_hooks(me):
    """doors.erase_signed, before core_erase_self: revoke every group hook the erase of `me` would leave live (see ERASED_HOOKS).
    The broker's 200, or its 404 (no such live hook: revoked already), counts; anything else refuses the erase, nothing erased"""
    with S.tx(me) as c:
        rows = c.execute(ERASED_HOOKS, {"src": HOOK_RECORD, "me": me}).fetchall()
    if not rows: return 0
    if CFG is None: raise S.Fail(503, "this erase would leave a group's webhooks live and the credential broker is not configured")
    for gid, hid in rows:
        if not isinstance(hid, str) or not re.fullmatch(HID, hid): continue
        st, _ = call(CFG, "human", GROUP + gid, "erase:" + me, "POST", "/api/hooks/%s/revoke" % hid, b"{}")
        if st not in (200, 404): raise S.Fail(502, "a group's webhook could not be revoked, so nothing was erased")
    return len(rows)


def erase_connections(me):
    """doors.erase_signed and the own delete, after erase_hooks and before core_erase_self: each connection of `me` at the far
    side is deleted there and its grant revoked at the provider. Its 200 counts; anything else refuses the erase, nothing erased.
    None configured: none there"""
    if CFG is None: return 0
    st, a = call(CFG, "human", me, "erase:" + me, "POST", "/api/connections/erase", b"{}")
    if st != 200: raise S.Fail(502, "this person's connections could not be ended, so nothing was erased")
    return a.get("ended", 0) if isinstance(a, dict) else 0


def callback(h, q):
    """server.H.auth, GET /api/auth/callback/google with a broker state: forwarded, as the person who started it, to the broker"""
    cfg, sc = CFG, signin.CFG
    again = "It was not connected. Please try again."
    bad = signin.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin.OWN + [("Connection", "close")])
    if h.command != "GET": return h.send(405, {"error": "GET only"}, headers=signin.OWN + [("Allow", "GET")])
    c = signin.unseal(cfg["k"], signin.cookies(h).get(cfg["cookie"]) or "")
    state, code, err = signin.first(q, "state"), signin.first(q, "code"), signin.first(q, "error")
    gone = [signin.cookie(sc, cfg["cookie"], "", 0, "Lax")]
    if connections_hooks.state_invalid(c, sc, state): return refuse(h, again, gone)
    with signin.LOCK: out = c["s"] in signin.REVOKED                       # review 1123 #2: signed out since (this process)
    if out or not ((not c.get("i") and signin.admitted(sc, c.get("e"), c.get("hd"))) or opened_ok(sc, c)): return refuse(h, again, gone)   # or no longer admitted
    if connections_hooks.state_reused(c): return refuse(h, again, gone)
    fwd = {"state": state}
    if code: fwd["code"] = code
    if err: fwd["error"] = err
    path = "/api/auth/callback/google?" + urllib.parse.urlencode(fwd)
    st, a = call(cfg, "human", c["p"], c["s"], "GET", path)
    ok = st == 200 and isinstance(a, dict) and a.get("status") == "connected"
    if not ok: return refuse(h, again, gone)
    if a.get("provider") and not account_grant_write(cfg, c["p"], c["s"], a["provider"], a.get("connection_id")):
        return refuse(h, "Connected, but the brain may not use it yet. Please try again.", gone)
    if c.get("grant") is True:                     # started at a setup press: the brain may read what he just connected for it
        cid = a.get("connection_id")
        if not isinstance(cid, str) or not re.fullmatch(CID, cid): return refuse(h, "Connected, but the brain may not read it yet. Please try again.", gone)
        if not connections_hooks.grant_read(cfg, c, cid): return refuse(h, "Connected, but the brain may not read it yet. Please try again.", gone)
    # a same-origin hop, not a 302: after Google's cross-site chain the browser withholds the Strict session from a redirected load,
    # so the panel would look signed out; a navigation this origin's own page starts carries it (review 1123 #3)
    body = ("<!doctype html><meta charset=utf-8><meta http-equiv=refresh content='0;url=%s'><title>Connected</title>"
            "<body style='font-family:system-ui;max-width:26rem;margin:4rem auto'><h1>Connected</h1>"
            "<p><a href='%s'>Continue</a></p></body>" % (signin.LANDING, signin.LANDING))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8", headers=signin.OWN + gone)


def confirm(h, path, d):
    title, what = html.escape(d["title"]), html.escape(d["text"])
    body = ("<!doctype html><meta charset=utf-8><title>%s</title><body style='font-family:system-ui;max-width:26rem;"
            "margin:4rem auto'><h1>%s</h1><p>%s</p>"
            "<style>@keyframes arm{from{pointer-events:none;opacity:.4}to{pointer-events:auto;opacity:1}}"
            ".go{display:inline-block;padding:.6rem 1rem;border-radius:.5rem;background:#1a73e8;color:#fff;text-decoration:none;"
            "animation:arm 0s 1s both}</style>"          # pressable after 1 s: a double-click lure cannot land on it (review #1)
            "<p><a class=go href='%s'>%s</a></p><p><a href='%s'>Back</a></p></body>" % (title, title, what, path, title, signin.LANDING))
    return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8",
                  headers=signin.OWN + [("Cross-Origin-Opener-Policy", "same-origin")])


def refuse(h, why, extra, status=403):
    body = ("<!doctype html><meta charset=utf-8><title>Connections</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
            "<h1>Not connected</h1><p>%s</p><p><a href='%s'>Back</a></p></body>" % (why, signin.LANDING))
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8", headers=signin.OWN + extra)


# ---- server presses: /press/<name> -----------------------------------------------------------
# A signed-in person's press reaches ONE broker call that is declared (press.server), signed as the
# role the declaration names with the press key (BRAIN_BROKER_PRESS_KEY_FILE): server to server, never as the person and never
# with a person's identity header. The core names no call, role, kind or host: they are the operator's data.
#   GET  /press/<name> the press form: the declared title and text, one button (a form POST back here), never a write. Fetched by
#                      this site's own script (Accept: application/json, Sec-Fetch-Site same-origin): {"token"} only.
#   POST /press/<name> the press: the sign-in session (the allow-list or an open person's; never a token), this site's Origin AND
#                      Sec-Fetch-Site same-origin, and the press token (HMAC of the sign-in session id with a key derived from the
#                      sign-in key: another site can neither read nor make it). The target is the ONE node of the
#                      declared kind linked to the presser by the declared link kind, the link and the node's current revision both
#                      written by the declared group (or a member, or a holder of change on it): never a node the request names. One
#                      node per press, written by the presser at its own key <key>:<target>:<name>:<number>:<window>:<nonce>; its
#                      id is the broker call's `request` (its idempotency key). The nonce is one INTENT: each GET here (the form,
#                      or the script's token fetch) carries a fresh one, and the POST sends it back. A double click, a browser
#                      retry or a redelivered POST repeats the nonce, finds the same node and gets the same answer; a fresh load
#                      of the form is a new intent, a new node and a new call (a second same-number press minutes later is never
#                      handed the first one's answer). The window stays in the key only as an upper bound: one nonce is one
#                      request for at most one window. The nonce names nothing and grants nothing: the token is the CSRF check.
#                      The answer is only an https address on a declared host (303 to it; {"url"} for the site's script), a state
#                      ({"status"}), or a refusal's code: never a key, a secret or the broker's own words.
# Off (no press key, no declaration, or an undeclared name): the path answers exactly as before (as before).
SERVER_PRESS = re.compile(r"/press/(%s)" % NAME)   # the path names no product: what a press is called is the declaration's <name>
FORM_CAP = 4096
NONCE = r"[0-9a-f]{32}"
TYPE = r"[A-Z][A-Za-z0-9]{0,40}"
HOST = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
CALL = r"/api/internal/[a-z0-9][a-z0-9-]{0,40}(?:/[a-z0-9][a-z0-9-]{0,40}){0,3}"
FIELD = r"[a-z][a-z0-9_]{0,31}"
VALUE = r"[a-z0-9][a-z0-9_-]{0,63}"
STATE = r"[a-z][a-z0-9_]{0,39}"
TARGETS = """SELECT l.src::text, l.by::text, n.by::text, n.body FROM link l JOIN node n ON n.id = l.src
 WHERE l.dst = %s AND l.kind = %s AND core_may_see(l.src)"""


def server_presses():
    """the declared server presses (the declaration press.server), or None (off): {role, group, link, kind, request,
    key, target, hosts, window?, presses: {name: {call, title, text, label, fixed?, number?}}}; a malformed press is left out (404)"""
    v = declared().get("press.server")
    if not isinstance(v, dict): return None
    role, grp, link, kind, req, key, tf, hosts = (v.get(k) for k in ("role", "group", "link", "kind", "request", "key", "target", "hosts"))
    window = v.get("window", 600)
    if not (isinstance(role, str) and role in BA.ROLES and role not in ("human", "sensors")
            and isinstance(grp, str) and re.fullmatch(UUID, grp)
            and isinstance(link, int) and not isinstance(link, bool) and 100 <= link <= 32767
            and all(isinstance(x, str) and re.fullmatch(TYPE, x) for x in (kind, req))
            and connections_press.server_target_ok(key, tf, hosts, window)): return None
    out, taken = {}, (tf, "request")
    for n, d in (v["presses"].items() if isinstance(v.get("presses"), dict) else ()):
        if not connections_press.server_press_ok(n, d, taken): continue
        out[n] = d
    return dict(v, window=window, presses=out)


def press_token(cfg, session):
    """the press token of one sign-in session: it ends with the session (sign-out, expiry), and only this site's forms carry it"""
    return hmac.new(cfg["k_token"], b"press\0" + session.encode(), hashlib.sha256).hexdigest()


def presser(h):
    """(person, sign-in session id) of the browser session on this request, the allow-list's or an open person's, or None. Never a
    token (a press is a person's own hand). signin.session_caller is the check (and refuses a malformed request or a cross-site write)"""
    if h.headers.get("Authorization") is not None: return None
    me = signin.session_caller(h)
    if not me: return None
    s = signin.unseal(signin.CFG["k_session"], signin.cookies(h).get(signin.CFG["session_cookie"]) or "")
    if not (s and isinstance(s.get("s"), str) and s["s"]): return None
    h._agent = S.AGENT.v = signin.AGENT
    return str(me), s["s"]


def target_of(me, d):
    """the nodes of the declared kind linked to `me` by the declared link kind, the link and the node's current revision both
    written by the declared group (S.holds: the group, a member, or a holder of change on it); read as `me`. Never from the request."""
    with S.tx(me) as c:
        rows = c.execute(TARGETS, (me, d["link"])).fetchall()
    found = []
    for src, lby, nby, body in rows:
        try: k = json.loads(body).get("kind")
        except (ValueError, TypeError, AttributeError): continue
        if k == d["kind"] and S.holds(str(lby), d["group"]) and S.holds(str(nby), d["group"]): found.append(str(src))
    return sorted(set(found))


def request_of(me, d, name, target, number, nonce, now=None):
    """the press's one node, written by `me` at its own key (a repeat of the same nonce inside the window finds it: existing) -> its id"""
    w = int(time.time() if now is None else now) // d["window"]
    body = {"kind": d["request"], "name": d["presses"][name]["title"], "press": name, "target": target, "window": w, "nonce": nonce}
    if number is not None: body["number"] = number
    key = "%s:%s:%s:%s:%d:%s" % (d["key"], target, name, "" if number is None else number, w, nonce)
    return str(S.write(me, [{"op": "node", "key": key, "body": body}])[0]["id"])


def answered(d, st, a):
    """the broker's answer -> (status, what the presser gets): an https address on a declared host, a state, or a refusal's code"""
    if st == 200 and isinstance(a, dict): return connections_press.answered_ok(d, a)
    code = a.get("code") if isinstance(a, dict) else None
    if st in (403, 409, 422, 503): return st, {"status": "refused", "code": code if isinstance(code, str) and re.fullmatch(STATE, code) else "refused"}
    return 502, {"error": a.get("error") if st == 502 and isinstance(a, dict) and isinstance(a.get("error"), str) else "the credential broker refused the call"}


def press(h, m, p, q):
    """server.H.server_press: GET and POST /press/<name>"""
    cfg = CFG
    bad = signin.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=signin.OWN + [("Connection", "close")])
    pm = SERVER_PRESS.fullmatch(p)
    d = server_presses() if cfg and "press" in cfg["keys"] and pm else None
    pr = d["presses"].get(pm.group(1)) if d else None
    if not pr: return h.at_root(m, p, q)                                   # not declared: as before
    name = pm.group(1)
    if h.headers.get("Authorization") is not None:
        return h.send(403, {"error": "a press is the signed-in person's own: the browser session, never a token"}, headers=signin.OWN)
    js = "application/json" in (h.headers.get("Accept") or "")
    if m == "GET": return press_form(h, cfg, d, name, pr, q, js)
    if m != "POST": return h.send(405, {"error": "GET or POST"}, headers=signin.OWN + [("Allow", "GET, POST")])
    if h.path != p: return h.send(400, {"error": "a press takes no query"}, headers=signin.OWN)
    if h.headers.get("Origin") != signin.CFG["origin"] or h.headers.get("Sec-Fetch-Site") != "same-origin":
        return h.send(403, {"error": "a press comes from this site's own form"}, headers=signin.OWN)
    who = presser(h)
    if not who: return h.send(401, {"error": "sign in first"}, headers=signin.OWN)
    got = connections_press.press_input(h, cfg, who[1], pr)
    if got is None: return
    nonce, number = got
    am = pr.get("number")
    t = target_of(who[0], d)
    if len(t) != 1:
        st, obj = (404, {"status": "refused", "code": "not_linked"}) if not t else (409, {"status": "refused", "code": "linked_twice"})
        return pressed(h, js, d, pr, st, obj)
    rid = request_of(who[0], d, name, t[0], number, nonce)
    body = dict(pr.get("fixed") or {}); body[d["target"]] = t[0]; body["request"] = rid
    if number is not None: body[am["field"]] = number
    st, a = call(cfg, d["role"], who[0], who[1], "POST", pr["call"], json.dumps(body, separators=(",", ":"), sort_keys=True).encode(),
                 key=cfg["keys"]["press"])
    st, obj = answered(d, st, a)
    return pressed(h, js, d, pr, st, obj)


def form_csp(d):
    """the press form's own policy: no script; its one form posts here, and the 303 after it may go to a declared host only.
    Referrer-Policy is same-origin, never no-referrer: under no-referrer a browser sends `Origin: null` on the form's own POST, and
    press() (rightly) refuses any Origin but this site's, so every real press would be a 403 (confirm.py). same-origin
    still sends no referrer to the declared host the 303 goes to."""
    return [("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self' %s; frame-ancestors 'none';"
             " base-uri 'none'" % " ".join("https://" + x for x in d["hosts"])), ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "same-origin"), ("Cross-Origin-Opener-Policy", "same-origin"), ("Cache-Control", "no-store")]


def shown(h, d, status, title, inner):
    body = ("<!doctype html><meta charset=utf-8><title>%s</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
            "<h1>%s</h1>%s<p><a href='%s'>Back</a></p></body>" % (html.escape(title), html.escape(title), inner, signin.LANDING))
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8", headers=form_csp(d))


def pressed(h, js, d, pr, st, obj):
    """the press's answer: JSON for this site's script; for the press form a 303 to the address, or a short answer"""
    if js: return h.send(st, obj, headers=[("Cache-Control", "no-store")])
    if st == 200 and obj.get("url"): return h.send(303, raw=b"", ctype="text/plain", headers=form_csp(d) + [("Location", obj["url"])])
    words = ("Done: %s." % obj["status"].replace("_", " ")) if st == 200 else ("Not done: %s." % str(obj.get("code") or obj.get("error") or "refused").replace("_", " "))
    return shown(h, d, st, pr["title"], "<p>%s</p>" % html.escape(words))


def press_form(h, cfg, d, name, pr, q, js):
    """GET /press/<name>: the press form (never a write), or the press token for this site's own script; either way with a fresh
    nonce (one intent: request_of)"""
    if int(h.headers.get("Content-Length") or 0): return h.send(400, {"error": "no body"}, headers=signin.OWN)
    if set(q) - {"number"} or any(len(v) != 1 for v in q.values()): return h.send(400, {"error": "the only query is number"}, headers=signin.OWN)
    if js:
        if h.headers.get("Sec-Fetch-Site") != "same-origin": return h.send(403, {"error": "the press token is for this site's own form"}, headers=signin.OWN)
        who = presser(h)
        if not who: return h.send(401, {"error": "sign in first"}, headers=signin.OWN)
        return h.send(200, {"token": press_token(cfg, who[1]), "nonce": secrets.token_hex(16)}, headers=[("Cache-Control", "no-store")])
    who = presser(h)
    e, here = html.escape, "/press/" + name
    if not who:
        return shown(h, d, 401, pr["title"], "<p>Sign in first, then press again.</p><p><a href='%s'>Sign in</a></p>"
                    % e("/api/auth/signin/google?" + urllib.parse.urlencode({"callbackUrl": here + ("?" + urllib.parse.urlencode({"number": q["number"][0]}) if "number" in q else "")})))
    am, field = pr.get("number"), ""
    if am:
        v = (q.get("number") or [""])[0]
        v = v if re.fullmatch(r"[1-9][0-9]{0,8}", v) and am["min"] <= int(v) <= am["max"] else str(am["min"])
        field = "<p><input name=number type=number required min=%d max=%d step=1 value=%s></p>" % (am["min"], am["max"], v)
    inner = ("<p>%s</p><style>@keyframes arm{from{pointer-events:none;opacity:.4}to{pointer-events:auto;opacity:1}}"
             ".go{padding:.6rem 1rem;border:0;border-radius:.5rem;background:#1a73e8;color:#fff;animation:arm 0s 1s both}</style>"
             "<form method=post action='%s'><input type=hidden name=token value='%s'><input type=hidden name=nonce value='%s'>%s<p><button class=go>%s</button></p></form>"
             % (e(pr["text"]), e(here), press_token(cfg, who[1]), secrets.token_hex(16), field, e(pr["label"])))
    return shown(h, d, 200, pr["title"], inner)
