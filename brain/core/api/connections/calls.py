"""A call to a person's service: whose connection it is, whether it may be used, and the call.

The doors under /api/connections, each mapped to one broker route (DOORS below; anything else is 404), the keys read once at
start (configure), the signed call (call), the browser session a door accepts, the declarations and the broker's identity. What
each door does, and what holds for all of them, is in this folder's README.md («The doors»). Nothing here logs a code, state,
token or body.
"""


import re

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
NAME = r"[a-z][a-z0-9-]{0,31}"        # a declared press's name (connect:<name>)
CONNECTION = r"[a-z0-9][a-z0-9_.-]{0,63}"   # broker.v1's connection name


DOOR_CALL = re.compile(CONNECTION)   # a call's name: the same form as a connection's


import hashlib
import hmac
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import psycopg

from core.api import ports
from core.api.connections import assertion
from core.api.connections import grants

from core.api.records import kinds
from core.api.records import settings
from core.api.request import errors
from core.api.request import expiring
from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import binding as signin_binding
from core.api.signin import config
from core.api.signin import round_trip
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
    ("POST", r"/api/connections/broker-grants/(%s)/connect" % UUID, "/api/broker-grants/{0}/authorize", "human"),
    ("POST", r"/api/connections/(?!setup$|grants$|hooks$)([a-z][a-z0-9-]{0,40})", "/api/internal/sensor/{0}", "sensors"),
)
GROUP = "group:"                      # a group-owned hook's actor at the broker: never a person's id (those are bare uuids)
GRANT_CONNECT = re.compile(r"/api/broker-grants/%s/authorize" % UUID)   # a human door an open person's session may use
OWN_CONNECT = re.compile(r"/api/setup|/api/connections|/api/connections/%s/(?:authorize|disconnect|delete)" % CID)   # a person's own connections, each kept by its owner at the far side: the session's person
SEEN = expiring.Expiring()   # (what, key): connect states and form tokens used once, in this process only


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
    from core.api.connections import connect_checks   # it imports this file at its top
    connect_checks.press_key(E, keys)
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
    s = signin_session.session(config.CFG, h)
    if not s or s.get("m") != "a" or s.get("pp"): return None          # the allow-list only, and never a session signed in with a code
    return (s["p"], s["s"], s.get("e"), s.get("hd")) if isinstance(s.get("s"), str) and s["s"] else None


def door_session(h):
    """(person, session id, address, hd, opened) of the browser session on this request, the allow-list's or an open person's, or
    None (never a token; session_caller refuses a malformed request or a cross-site write). opened:
    (its subject,) for an open person, and the added provider it came by when it is one's (press.bind), else None"""
    if h.headers.get("Authorization") is not None: return None
    me = signin_session.session_caller(h)
    if not me: return None
    s = signin_session.session(config.CFG, h)                     # the one reading of a session: live, its fields checked
    if not (s and isinstance(s.get("s"), str) and s["s"]) or s.get("pp"): return None   # never a session signed in with a code
    return str(me), s["s"], s.get("e"), s.get("hd"), ((s.get("u"),) + ((s["i"],) if s.get("i") else ()) if s.get("m") == "c" else None)


def expected(body, me):
    """a write may carry `expect`, the person its page was loaded for: taken out of the body, so it is never sent on, and refused when
    somebody else is signed in now (another tab's sign-in replaces the browser's one session). A body without it is as before"""
    if "expect" not in body: return
    who = body.pop("expect")
    if not (isinstance(who, str) and re.fullmatch(UUID, who)): raise errors.Fail(400, "expect: the id of the person this page was loaded for")
    if who != str(me): raise errors.Fail(409, "somebody else is signed in now: load the page again", reason="session_changed")


def opened_ok(sc, c):
    """an open person's return that this core started (press.bind's opened): admitted while open sign-in admits that address and subject,
    exactly as session.session checks an open session"""
    v = config.through(sc, c.get("i"))
    return c.get("o") is True and v is not None and admit.open_person(v, c.get("e"), c.get("hd")) and admit.invited(v, c.get("e"), c.get("u"))
EVERYONE = transaction.ALL   # "all": the reader a public fact is read as


def used_before(what, key, seconds):
    """True when this key of this kind (a connect state, a form token, an app's callback state) was used within `seconds`, or when there
    is no room to hold it (refused rather than forget another's key); else it is held as used now. One process only: with several
    replicas a key passes once a replica, which the binding to the person's own session and the provider's one-time code keep to that
    person."""
    return not SEEN.add((what, key), time.time() + seconds)


def _operator():
    with transaction.tx(transaction.ALL) as c:
        return c.execute("SELECT core_operator()").fetchone()[0]


def declared():
    """the declarations landed on "all" (core_declarations): {} when none, or when they cannot be read"""
    try: d = settings.declared()
    except (psycopg.Error, errors.Fail) as e:
        print("declarations: not read now (%s); taken as none" % type(e).__name__, flush=True)
        return {}
    return d if isinstance(d, dict) else {}


def declared_now():
    """as declared(), but declarations that cannot be read now raise: for a caller that would lose something by taking them for none"""
    d = settings.declared()
    return d if isinstance(d, dict) else {}


def broker_identity_now():
    """the broker's identity: the core's own setting broker_identity (core_setting; never the operator's), when it holds no operator
    rights (broker_ok_now), or None. A setting or a check that cannot be read now raises (503): a busy base is never "no broker"."""
    b = settings.core_setting("broker_identity")
    return b if isinstance(b, str) and re.fullmatch(UUID, b) and broker_ok_now(b) else None


def broker_ok_now(b):
    """the broker's identity holds no operator rights (core_broker_ok: never the operator, nor a member of the operator's group or of a
    group that holds change on "all"), read again at every use, so a later membership stops it. A check that cannot be read now
    (errors.passes) raises (503); any other error is not ok, as it would be at every try"""
    try:
        with transaction.tx(transaction.ALL) as c:
            r = c.execute("SELECT core_broker_ok(%s::uuid)", (b,)).fetchone()
    except psycopg.Error as exc:
        if errors.passes(exc): raise errors.Fail(503, "busy, retry") from exc
        return False
    return r is not None and r[0] is True
