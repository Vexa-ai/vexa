"""A call to a person's service: whose connection it is, whether it may be used, and the call.
What it adds to the core, and nothing else:
  * the doors under /api/connections (server/routes.py), each mapped to ONE broker route (DOORS below; anything else is 404):
      human role, the browser's sign-in session only (never a bearer token; a write needs this site's Origin, as at sign-in). An open
      person's session gets in only to their own connections (the first five) and their own Grant's connect; the rest is the allow-list's:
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
             Grant's sign-in, started by the person's press; Google's screen is required)
      a GROUP's hook (automations run as a group's members and cannot sign in; no person-owned
      hooks): the same two doors and hook-events, with {"owner": <a Group node id>} in the body. "owner" is taken out of the body
      before it is forwarded; without it every door is the person's own.
        make: only an OPERATOR'S Group (kind Group, its current revision written by a member of the operator's group: a group a person
          made or re-kinded themselves never qualifies, so nobody multiplies the per-person cap or makes a hook from a token through a
          group of their own), by the operator or a holder of live change on it. From the sign-in
          session only (this site's Origin; its own agent claim, context.BROWSER_CLAIM), as a person's own hook: never a bearer token,
          with an agent claim or without one (the broker's human role is a person's hand in
          the browser, not code with nobody in the loop). Each hook made is recorded on the group as a fact by its maker (source
          "connections", {"kind": "group-hook", "hook_id"}); a hook that cannot be recorded is revoked at once and the make refused.
        revoke: the operator or a holder of live change on that node, whatever its kind is by then (a re-kinded group's hooks are
          never stranded); a token with any agent claim may revoke too (revoking only narrows, as at the broker).
        read (hook-events): the group's members (closure kind 1); owner = the caller itself reads its own hooks;
          any other owner is refused.
      The broker sees the group as the actor "group:<id>", a namespace no person's id is in (person ids are bare uuids), so the
      broker's 20-hook cap counts per group and a group's door never reaches a person's hooks, nor a person's door a group's.
      Only operator Groups ever get a hook in that namespace, so the read needs membership alone. The secret is made or set as for
      a person's hook and answered only to the caller; a broker refusal of the body (422) is answered in fixed words, never echoed.
      Erase (hooks.erase_hooks, before core_erase_self): every group hook the erase would leave live is revoked first, from those
      records: the hooks the erased person made, and every hook of each group the erase removes (one the person alone holds
      lasting change on); a revoke the broker does not confirm refuses the erase, nothing erased.
        GET  /api/connections/<name>/connect       -> a press declared on "all" (connect:<name>):
             do "setup": POST /api/setup for its provider, POST .../authorize, then 302 to the provider's consent: the person's ONE click;
             do "hook": POST /api/hooks with its label and scheme, then the declared page shows the hook's URL and secret ONCE.
             The core names no provider, label or page: they are the declaring package's data (a link, nothing else needed). A GET that
             writes, so it runs only for a top-level navigation the person made on this origin (Sec-Fetch-Mode navigate, Dest document,
             Site same-origin, User ?1; no prefetch or prerender); any other navigation gets this origin's page with one Connect press
             (press.confirm), and writes nothing; Google's consent must prompt: SameSite=Strict alone would let any sibling-domain page
             send a signed-in person here. After the consent the callback also issues the sensor grant (for the Limits record's
             grant_days), so the brain may read what was just connected for it; any other consent is not granted by itself.
      sensors role, any caller of the core but an open person (bearer token or session), for the CALLER's own data only:
        POST /api/connections/<sensor>             -> POST /api/internal/sensor/<sensor> (owner := the caller: its own data only;
             a sensor the operator declared; hook-events: its own hooks' verified events after a cursor)
    The sensors read still needs the person's live grant at the broker: the sensors key alone reads nobody.
  * Google's redirect after a connection consent: GET /api/auth/callback/google with a broker state (`vxc_` prefix) goes to
    press.callback instead of the sign-in. It is bound to the browser that started it by a Lax cookie press.bind set at
    authorize (sealed: the person, their session id, the state's sha256, the time; 600 s, one use), then forwarded to the broker
    as that person; the broker checks the same person and session it recorded at authorize.
  * sign-in's part (new_account.account_nodes writes, as the person): what a new account gets (grants.new_account: the declarations),
    the person's Grant (grants.first_grant), and right after sign-in the Grant's connect (grants.sign_in_next), the one
    connect that may skip Google's screen, only when Google is asked for identity alone. Its return admits an open person.
Every assertion's actor is the caller's identity id and its session the sign-in session id (sensors: "core"). Keys: the broker's
human and sensors role keys (BRAIN_BROKER_HUMAN_KEY_FILE, BRAIN_BROKER_SENSORS_KEY_FILE), and the server presses' key
(BRAIN_BROKER_PRESS_KEY_FILE, optional: the role the operator's declaration names; server_press.py), read once at start; the signer is
the contract's code with one role more (assertion.py says which and why). Off (BRAIN_BROKER unset): none of these doors is served, and
their paths are answered as any other path. Nothing here logs a code, state, token or body.
"""

import hashlib
import hmac
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import psycopg

from core.api import ports
from core.api.connections import assertion
from core.api.connections import grants
from core.api.connections import names
from core.api.records import batch
from core.api.records import kinds
from core.api.records import settings
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import binding as signin_binding
from core.api.signin import config
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session as signin_session

CFG = None   # configure()'s answer; None: off
BODY_CAP = 16384
ANSWER_CAP = 1 << 20
STATE_SECONDS = 600
CID = r"[a-f0-9]{32}"
GID = r"[A-Za-z0-9_-]{1,64}"
HID = r"hk_[0-9a-f]{32}"   # a hook id (unguessable; its path is /hooks/<id>)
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
    # incoming webhooks (credential-broker.v1): made and revoked by the signed-in person only
    # (a token alone, a worker's included, never makes one); read by the caller, its own only
    ("POST", r"/api/connections/hooks", "/api/hooks", "human"),
    ("POST", r"/api/connections/hooks/(%s)/revoke" % HID, "/api/hooks/{0}/revoke", "human"),
    # a Grant's sign-in, started by the person's press: the broker answers the sign-in page's address for exactly
    # that Grant; it refuses a Grant whose writer is not the person who presses. An open person's browser session gets in here too.
    ("POST", r"/api/connections/broker-grants/(%s)/connect" % names.UUID, "/api/broker-grants/{0}/authorize", "human"),
    ("POST", r"/api/connections/(?!setup$|grants$|hooks$)([a-z][a-z0-9-]{0,40})", "/api/internal/sensor/{0}", "sensors"),
)
GROUP = "group:"                      # a group-owned hook's actor at the broker: never a person's id (those are bare uuids)
GRANT_CONNECT = re.compile(r"/api/broker-grants/%s/authorize" % names.UUID)   # a human door an open person's session may use
OWN_CONNECT = re.compile(r"/api/setup|/api/connections|/api/connections/%s/(?:authorize|disconnect|delete)" % CID)   # a person's own connections, each kept by its owner at the far side: the session's person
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
    if not config.CFG: raise SystemExit("refused: connections need Google sign-in (BRAIN_GOOGLE_CLIENT_ID): the human role is the signed-in person")
    keys = {}
    for role, k in (("human", "BRAIN_BROKER_HUMAN_KEY_FILE"), ("sensors", "BRAIN_BROKER_SENSORS_KEY_FILE")):
        try: keys[role] = assertion.load_key(E(k) or "")
        except assertion.KeyUnavailable as e: raise SystemExit("refused: %s: %s" % (k, e)) from e
    if keys["human"] == keys["sensors"]: raise SystemExit("refused: the human and sensors keys must differ (one role, one key)")
    grants.press_key(E, keys)
    sc = config.CFG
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
    """Google's redirect carries a broker state ("vxc_" + token)"""
    v = round_trip.first(q, "state")
    return isinstance(v, str) and v.startswith("vxc_")


def state_of(url):
    """the state Google will send back, read from the broker's consent URL (only Google's own auth door)"""
    if not isinstance(url, str) or not url.startswith(config.AUTH_URL + "?"): return None
    v = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("state") or [None]
    return v[0] if len(v) == 1 and isinstance(v[0], str) and v[0].startswith("vxc_") else None


WHY = {"none": "no_binding", "many": "two_bindings", "shared": "shared_binding"}
RECORDED: dict = {}                         # (person, state) -> when its fact was last recorded (one an hour, in this process)
RECORD_SECONDS = 3600


def bound_user(person, service, named=False):
    """the signed-in person's own record of the service user -> ("one", user id) | ("none", None) | ("many", None) | ("shared", None).
    The policy and its design are signin/binding.py: the `about` link to the person, read as the person; the record's and the link's
    writer must be the one identity first_grant names (a declared Automation, which writes the service user's record once from the
    broker's connect fact), never the operator or the person; a record a trusted link also ties to
    another person is nobody's. No settings entry: nobody is trusted. No id is built."""
    d = grants.first_grant()
    if not d: return "none", None                           # no writer named on this deployment: no record counts
    who = d["automation"]
    def trusted(by): return by is not None and str(by) == who
    try: kind = kinds.link_kind(None, signin_binding.LINK)
    except errors.Fail: return "none", None                      # the link kind is not declared on this deployment: nobody has one
    with transaction.tx(str(person)) as c: rows = c.execute(signin_binding.SQL, signin_binding.params(person, kind, service)).fetchall()
    st, uid, rec, writer = signin_binding.pick(rows, trusted, service, person if named else None)   # named: the record names this person
    if st == "one":
        with transaction.tx(str(writer)) as c: targets = c.execute(signin_binding.SQL_TARGETS, (rec, int(kind))).fetchall()   # as the record's trusted writer
        if signin_binding.shared(targets, trusted, person): return "shared", None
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
    try: batch.write(str(person), [{"op": "fact", "node": str(person), "body": {"kind": kind, "door": "connections"}, "source": "connections"}])
    except Exception:
        with LOCK: RECORDED.pop((str(person), kind), None)
        return False
    return True


def call(cfg, role, actor, session, method, path, body=b"", key=None, timeout=20):
    """one signed request to the broker -> (status, answer). No proxy, no redirect followed. key: the role's key when it is not
    cfg["keys"][role] (a server press signs as the role its declaration names, with the press key); timeout: seconds (sign-in waits less)"""
    h = {assertion.HEADER: assertion.sign(key or cfg["keys"][role], role=role, actor=actor, session=session, method=method, path=path, body=body),
         "Accept": "application/json"}
    if method == "POST": h["Content-Type"] = "application/json"
    r = urllib.request.Request(cfg["url"] + path, data=body if method == "POST" else None, method=method, headers=h)
    try:
        with ports.wired().broker.open(r, timeout=timeout) as f: st, b = f.status, f.read(ANSWER_CAP + 1)
    except urllib.error.HTTPError as e: st, b = e.code, e.read(ANSWER_CAP + 1)
    except (urllib.error.URLError, OSError): return 502, {"error": "the credential broker did not answer"}
    if len(b) > ANSWER_CAP: return 502, {"error": "the credential broker's answer is too large"}
    try: return st, json.loads(b or b"null")
    except ValueError: return 502, {"error": "the credential broker's answer is not JSON"}


def the_session(h):
    """(person, session id, address, hd) of the live allow-list sign-in session on this request, or None (session.session is the check)"""
    sc = config.CFG
    me = signin_session.session(sc, h)
    if not me or signin_session.OPEN.v: return None                           # the allow-list only: never an open session
    s = sealed_values.unseal(sc["k_session"], signin_session.cookies(h).get(sc["session_cookie"]) or "")
    if s and s.get("pp"): return None                                  # a session signed in with a code starts no connection
    return (me, s["s"], s.get("e"), s.get("hd")) if s and isinstance(s.get("s"), str) and s["s"] else None


def door_session(h):
    """(person, session id, address, hd, opened) of the browser session on this request, the allow-list's or an open person's, or
    None (never a token; session_caller refuses a malformed request or a cross-site write). opened:
    (its subject,) for an open person, and the added provider it came by when it is one's (press.bind), else None"""
    if h.headers.get("Authorization") is not None: return None
    me = signin_session.session_caller(h)
    if not me: return None
    s = sealed_values.unseal(config.CFG["k_session"], signin_session.cookies(h).get(config.CFG["session_cookie"]) or "")
    if not (s and isinstance(s.get("s"), str) and s["s"]) or s.get("pp"): return None   # never a session signed in with a code
    return str(me), s["s"], s.get("e"), s.get("hd"), ((s.get("u"),) + ((s["i"],) if s.get("i") else ()) if s.get("m") == "c" else None)


def expected(body, me):
    """a write may carry `expect`, the person its page was loaded for: taken out of the body, so it is never sent on, and refused when
    somebody else is signed in now (another tab's sign-in replaces the browser's one session). A body without it is as before"""
    if "expect" not in body: return
    who = body.pop("expect")
    if not (isinstance(who, str) and re.fullmatch(names.UUID, who)): raise errors.Fail(400, "expect: the id of the person this page was loaded for")
    if who != str(me): raise errors.Fail(409, "somebody else is signed in now: load the page again", reason="session_changed")


def opened_ok(sc, c):
    """an open person's return that this core started (press.bind's opened): admitted while open sign-in admits that address and subject,
    exactly as session.session checks an open session"""
    v = config.through(sc, c.get("i"))
    return c.get("o") is True and v is not None and admit.open_person(v, c.get("e"), c.get("hd")) and admit.invited(v, c.get("e"), c.get("u"))
EVERYONE = transaction.ALL   # "all": the reader a public fact is read as


def _operator():
    with transaction.tx(transaction.ALL) as c:
        return c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]


def declared():
    """the declarations landed on "all" (core_declarations): {} when none, or when they cannot be read"""
    try: d = settings.declared()
    except Exception: return {}
    return d if isinstance(d, dict) else {}


def declared_now():
    """as declared(), but declarations that cannot be read now raise: for a caller that would lose something by taking them for none"""
    d = settings.declared()
    return d if isinstance(d, dict) else {}


def broker_identity():
    """the broker's identity: the core's own setting broker_identity (core_setting; never the operator's), or None"""
    try: return broker_identity_now()
    except Exception: return None


def broker_identity_now():
    """as broker_identity(), but a setting or a check that cannot be read now raises (503): for a caller that would lose something by
    taking a busy database for no broker"""
    b = settings.core_setting("broker_identity")
    return b if isinstance(b, str) and re.fullmatch(names.UUID, b) and broker_ok_now(b) else None


def broker_ok(b):
    """the broker's identity holds no operator rights (core_broker_ok: never the operator, nor a member of the operator's group or of a
    group that holds change on "all"), read again at every use, so a later membership stops it; any fault reading it: not ok"""
    try: return broker_ok_now(b)
    except Exception: return False


def broker_ok_now(b):
    """as broker_ok(), but a check that cannot be read now (errors.passes) raises (503) instead of answering not ok; any other error is
    not ok, as it would be at every try"""
    try:
        with transaction.tx(transaction.ALL) as c:
            r = c.execute("SELECT CASE WHEN to_regprocedure('core_broker_ok(uuid)') IS NULL THEN NULL ELSE core_broker_ok(%s::uuid) END", (b,)).fetchone()
    except psycopg.Error as exc:
        if errors.passes(exc): raise errors.Fail(503, "busy, retry") from exc
        return False
    return r is not None and r[0] is True
