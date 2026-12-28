"""A person's Grant: what is declared, the one way it is written, and the tests a call holds it to.

A Grant lets one automation act for one person on one connection, until its expiry, through the credential broker. Sign-in writes
the declared first Grant (account.first_grant), the consent to one of the person's accounts writes that provider's
(account.grant:<provider>), and both go through write_grant. The broker marks a Grant `active`; grant_problem says why one does
not hold for a call."""

import datetime
import json
import re
import time
import urllib.parse

from core.api.connections import calls
from core.api.connections import grant_sight
from core.api.connections import calls as names
from core.api.connections import connect_page
from core.api.language import check
from core.api.records import batch
from core.api import erase
from core.api.records import keys as records_keys
from core.api.records import nodes
from core.api.request import transaction
from core.api.signin import config

ID_ONLY = {"openid", "email", "profile"}     # a Google sign-in that asks for who the person is and nothing else
SIGNIN_BROKER_S = 5                          # sign-in waits on the broker at most this long, then lands on the panel


def write_grant(person, d, expires, also=(), widen=False):
    """the one write of a person's Grant on what d (declared_grant) names, as the Person, at their own key
    grant:<connection>:<automation>: `change` for the broker (it writes `active`), `see` for the operator, then `also` (more link ops
    of the same write, as the caller's own). A Grant there already keeps its links and is made the declared calls (calls_as_declared:
    narrowed only, or widened when the person consented just now), and its holder sees what it is a Grant on (grant_sight).
    The operator is the database's own (core_operator), read at the write: none there, no Grant. -> the Grant's id; a fault raises,
    and nothing of this write stands."""
    op = calls._operator()
    if not op: raise LookupError("no operator: no Grant is written")
    written = batch.write(person, [{"op": "node", "key": "grant:%s:%s" % (d["connection"], d["automation"]), "as": "t",
                                    "body": grant_body(d, person, expires)},
                                   {"op": "link", "src": d["broker"], "dst": "t", "kind": "change"},
                                   {"op": "link", "src": str(op), "dst": "t", "kind": "see"}, *also])
    calls_as_declared(person, written, d, widen=widen)
    grant_sight.grant_sight(person, d["connection"], d["automation"])
    return str(written[0]["id"])


def expiry(seconds):
    """the expiry a Grant written now gets: this many seconds from now, as the broker reads it"""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + seconds))


def first_grant():
    """the Grant sign-in writes: the declaration account.first_grant ({connection, automation, days, calls?}) and the broker's
    identity (the core setting broker_identity, the one the worker counts `active` from) -> {connection, automation, days,
    broker, calls?}, or None (nothing is written). The broker is never the operator. Declarations or a broker that could not be read now
    raise (503): a door answers busy, not "no such path", and sign-in writes the Grant at a later sign-in, as on any fault."""
    return declared_grant(calls.declared_now().get("account.first_grant"))


def account_grant(provider):
    """the Grant a person's account of `provider` needs (the declaration account.grant:<provider>: {connection, automation, days,
    calls?}) and the broker's identity -> {connection, automation, days, broker, calls?}, or None: that provider feeds no automation.
    Declarations not read now, or a broker that could not be read now, raise."""
    return declared_grant(calls.declared_now().get("account.grant:%s" % provider) if isinstance(provider, str) else None)


GRANT_CALLS_MAX = 32                 # broker.v1's Grant: at most this many calls
CALLS_SAID: set = set()              # (connection, automation) whose declared calls were refused, logged once by this process


def declared_grant(d):
    """a declared Grant {connection, automation, days, calls?} and the broker's identity -> {connection, automation, days, broker,
    calls?}, or None. calls, when declared, is what the Grant is narrowed to (broker.v1's Grant `calls`): 1 to 32 distinct call names.
    Declared in any other form they are marked refused (calls_refused), and logged: no Grant is then written (grant_body), never a
    wider one, while what only reads the declaration (who the broker is, which identity a service user's record trusts) goes on.
    The broker's identity, and that it holds no operator rights, are read only when a Grant is declared; read now, or raise (503)."""
    if not isinstance(d, dict): return None
    b = calls.broker_identity_now()
    c, a, n, k = d.get("connection"), d.get("automation"), d.get("days"), d.get("calls")
    if not (isinstance(c, str) and re.fullmatch(names.CONNECTION, c) and isinstance(a, str) and re.fullmatch(names.UUID, a)
            and type(n) is int and 1 <= n <= 365 and isinstance(b, str) and re.fullmatch(names.UUID, b)): return None
    out = {"connection": c, "automation": a, "days": n, "broker": b}
    if k is None: return out
    if not (isinstance(k, list) and 1 <= len(k) <= GRANT_CALLS_MAX and all(isinstance(x, str) and names.DOOR_CALL.fullmatch(x) for x in k)
            and len(set(k)) == len(k)):
        if (c, a) not in CALLS_SAID:
            CALLS_SAID.add((c, a)); print("declared grant on %s: its calls are no list of 1 to 32 distinct call names; no Grant is written" % c, flush=True)
        return dict(out, calls_refused=True)
    return dict(out, calls=list(k))


def grant_body(d, person, expires):
    """the body of a person's Grant on what d (declared_grant) names: the declared calls go in, so the Grant allows only those.
    Refused (ValueError) when the declared calls were: no Grant then, never a wider one."""
    if d.get("calls_refused"): raise ValueError("the declared calls are refused")
    body = {"kind": "Grant", "connection": d["connection"], "person": person, "automation": d["automation"], "expires": expires}
    return dict(body, calls=d["calls"]) if d.get("calls") else body


def grant_now(person, gid):
    """(body, rev) of the Grant at gid as the person reads it, or None"""
    with transaction.tx(str(person)) as c:
        row = c.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_see(id)", (gid,)).fetchone()
    if not row: return None
    return (json.loads(row[0]) if isinstance(row[0], str) else row[0]), row[1]


def narrower(held, want):
    """want (declared calls, or None for every call) allows nothing the held Grant's calls (None: every call) do not"""
    return want is not None and (held is None or set(want) <= set(held))


def calls_as_declared(person, written, d, widen=False):
    """after a Grant write that found the person's Grant there already (an earlier write's, `existing`): its calls are made the
    declared ones, as the person, at its revision, so a Grant written before the declaration named calls (or other ones) allows what
    a new Grant would. widen: only right after the person's consent, at the consent door; at sign-in a Grant is only
    narrowed, and a declaration that would let it do more waits for that consent. One already so is left as it is. A fault is logged
    and changes nothing else: the next write of that Grant tries again. -> whether it was edited"""
    r = written[0] if isinstance(written, list) and written and isinstance(written[0], dict) else {}
    if not r.get("existing"): return False
    try:
        now = grant_now(person, r["id"])
        if not now: return False
        body, rev = now
        want = d.get("calls")
        if body.get("calls") == want or (not want and "calls" not in body): return False
        if not widen and not narrower(body.get("calls"), want): return False
        batch.write(person, [dict({"op": "edit", "id": r["id"], "rev": rev}, **({"set": {"calls": want}} if want else {"unset": ["calls"]}))])
        return True
    except Exception as e:
        print("grant calls: %s not made the declared ones (%s); its next write tries again" % (r.get("id"), type(e).__name__), flush=True)
        return False


def account_grant_write(cfg, person, session, provider, cid):
    """after the consent of one of the person's accounts: their Grant on the Connection that provider's accounts key (write_grant,
    widened to the declared calls: the person consented just now), then the broker makes it active for this account.
    -> True when active (or the provider feeds nothing), False on any fault."""
    try: d = account_grant(provider)
    except Exception as e:   # the declarations or the broker not read now: a fault, not "nothing fed"
        print("account grant: what the provider feeds not read (%s); the next consent tries again" % type(e).__name__, flush=True)
        return False
    if not d: return True
    try:
        gid = write_grant(person, d, expiry(d["days"] * 86400), widen=True)
        st, a = calls.call(cfg, "human", person, session, "POST", "/api/connections/%s/grant" % cid,
                           json.dumps({"grant": gid}, separators=(",", ":")).encode())
        return st == 200 and isinstance(a, dict) and a.get("state") == "active"
    except Exception as e:
        print("account grant: not written or not active (%s); the next consent tries again" % type(e).__name__, flush=True)
        return False


def grant_states(person, gid, broker):
    """-> None when the person sees no Grant at gid, else the set of states the broker's identity wrote on it (read as the person)"""
    with transaction.tx(str(person)) as c:
        if not c.execute("SELECT 1 FROM node WHERE id = %s AND core_may_see(id)", (gid,)).fetchone(): return None
        return {r[0] for r in c.execute("SELECT body->>'state' FROM fact WHERE node = %s AND by = %s AND body->>'kind' = 'grant'",
                                        (gid, broker)).fetchall()}


def identity_only(url):
    """Google's own sign-in address asking for who the person is and nothing else (scopes within openid, email, profile; no
    offline access): the one connect that may skip Google's screen"""
    if not isinstance(url, str) or not url.startswith(config.AUTH_URL + "?"): return False
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    sc = q.get("scope") or []
    if len(sc) != 1 or not sc[0].split() or not set(sc[0].split()) <= ID_ONLY: return False
    return (q.get("access_type") or ["online"]) == ["online"]


def sign_in_next(ss, gid, opened=None):
    """right after sign-in: the person's Grant at gid when it has no `active` by the broker -> (Google's address, the binding
    cookie), else None. The broker is asked as the person (human role, their new session) to start that Grant's sign-in (no login_hint);
    its answer must be Google's own and ask for identity only. Any fault, a broker that does not answer,
    a Grant that ended or is active: None, and sign-in lands on the panel. Nothing logs the address, state or answer."""
    cfg, d = calls.CFG, first_grant()
    if not cfg or not d or not gid: return None
    try:
        st = grant_states(ss[0], gid, d["broker"])
        if st is None or st & {"active", "revoked", "expired"}: return None
        code, a = calls.call(cfg, "human", ss[0], ss[1], "POST", "/api/broker-grants/%s/authorize" % gid,
                       b"{}", timeout=SIGNIN_BROKER_S)   # no login_hint: the broker takes the Person from the signed call
        url = a.get("authorize_url") if code == 200 and isinstance(a, dict) else None
        state = calls.state_of(url)
        if not state or not identity_only(url): return None
        return url, connect_page.bind(cfg, ss, state, False, opened)
    except Exception as e:
        print("sign-in: the Grant's connect not started (%s); the panel lands" % type(e).__name__, flush=True)
        return None



def grant_of(person, connection, run_as): return records_keys.key_id(person, "grant:%s:%s" % (connection, run_as))


NOT_COVERED = "the grant does not cover %s"   # grant_problem's word for a call the Grant's calls leave out


def declared_covers(connection, automation, call):
    """a Grant declared for a provider's accounts (account.grant:<provider>) on this connection and automation allows the call: it names
    no calls, or names this one, so the person's next consent to that account widens a Grant that leaves it out. The first Grant
    (account.first_grant) is not counted: sign-in only narrows it, and only a consent widens. Declarations not read now: True."""
    try: d = calls.declared_now()
    except Exception: return True
    for k, v in (d or {}).items():
        if not k.startswith("account.grant:") or not isinstance(v, dict): continue
        if v.get("connection") != connection or v.get("automation") != automation: continue
        k_ = v.get("calls")
        if not isinstance(k_, list) or call in k_: return True
    return False


def grant_problem(g, facts, person, connection, automation, broker, call=None):
    """the tests on a Grant node g ({body, by, at}) and its `grant` facts ([{body, by}]) -> None, or why it does not hold:
    written by the person, naming this connection, person and automation, unexpired, at most 365 days, never revoked or expired,
    not ended (g["ended"] is the node's end as get_node answers it, from core_ended_at; after an unend it is gone, and the Grant is good
    again), `active` from the broker's identity. call: also the call it must cover; None: no call is checked"""
    if not g or str(g.get("by")) != str(person): return "no grant from this person for this automation on %s" % connection
    if g.get("ended"): return "the grant was revoked or expired: its node is ended"   # the same word as for a revoked one
    if erase.erased(str(person)): return "the person's account was erased: no grant of theirs holds"
    if erase.stopped(str(person)): return "the person's account is being erased: no grant of theirs holds"
    gb = nodes.body_of(g)
    if check.check("broker.schema.json#/$defs/grant", gb) or gb.get("connection") != connection or gb.get("person") != person or gb.get("automation") != automation:
        return "the grant does not name this connection, person and automation"
    if call is not None and gb.get("calls") and call not in gb["calls"]: return NOT_COVERED % call
    try: exp = datetime.datetime.fromisoformat(gb["expires"].replace("Z", "+00:00"))
    except ValueError: return "the grant's expiry is not a time"
    if exp <= datetime.datetime.now(datetime.timezone.utc): return "the grant expired"
    st = [f for f in facts if isinstance(f.get("body"), dict) and f["body"].get("kind") == "grant"]
    if any(f["body"].get("state") in ("revoked", "expired") for f in st): return "the grant was revoked or expired: a new connect is a new grant"
    if not broker or not any(f["body"].get("state") == "active" and str(f.get("by")) == broker for f in st): return "the grant is not active"
    try:
        at = g["at"] if isinstance(g["at"], datetime.datetime) else datetime.datetime.fromisoformat(str(g["at"]).replace("Z", "+00:00"))
        if exp - at > datetime.timedelta(days=366): return "the grant runs past 365 days"
    except (KeyError, ValueError, TypeError): return "the grant's time is not readable"
    return None
