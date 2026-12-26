"""What a person's first sign-in makes: their person, their group and what it holds."""

import json
import re
import time
import urllib.parse

from core.api.records import batch
from core.api.records import budget
from core.api.records import keys
from core.api.records import operations
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import above
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import step_up

def provider_person(cfg, code, verifier, nonce):
    """the provider's code -> (person, address, hd, k, mode, subject) for an admitted account, as round_trip.callback admits: the
    allow-list ("a"), or an open person ("c") while open sign-in is on (and, "invited", on the invite list); its own nodes made once; else
    (None, why or None, the address or None, None, None, None), as provider_admit. The MCP connector's sign-in (mcp/auth.py, callback) seals mode and subject, so
    auth_tokens.person_ok re-checks the person the way session_caller re-checks a cookie."""
    r = provider_admit(cfg, code, verifier, nonce, open_signin=True)
    return r[:3] + r[5:] + r[3:5]


def refused(word, why=None, addr=None):
    """provider_admit's answer for a sign-in it refuses, logged by its word (admit.say_refused)"""
    admit.say_refused(word)
    return None, why, addr, None, None, None


def provider_admit(cfg, code, verifier, nonce, open_signin, attach=False, fresh=None, landing=None):
    """the provider's code -> (person, address, hd, mode, subject, the added sign-in's key) for an admitted account, its own nodes made
    once; else (None, why or None, None, None, None, None), with the address in third place when the provider has just proved it and it is
    not admitted (the connector's page shows it to its person). Shared by the panel's sign-in (round_trip.callback) and the MCP connector's
    (provider_person): one set of checks, nothing written before the account is admitted. attach: a sign-in to add, checked and never
    written. fresh: a list, given by the panel's callback only; step_proof's verdict on the claims is appended."""
    c = round_trip.id_claims(cfg, code, verifier, nonce)
    if c is None: return refused("no_answer")
    if fresh is not None:
        ok, why, facts = step_up.step_proof(c, getattr(fresh, "el", False), getattr(fresh, "since", None))
        fresh.append(ok)
        if isinstance(fresh, step_up.StepState): fresh.why, fresh.facts = why, facts
    dc = config.doors(cfg).domain_claim                                          # the claim that proves the Workspace domain
    addr, hd = c.get("email"), c.get(dc) if isinstance(c.get(dc), str) else ""
    if c.get("email_verified") is not True or not isinstance(addr, str): return refused("address_not_confirmed", "%s did not confirm this address." % config.doors(cfg).name)
    mode, word = admit.admission(cfg, addr, hd, c["sub"], open_signin)         # "invited" and not on the list: the same refusal as mode off
    addr = addr.lower()
    if word == "list_not_read": return refused(word, admit.BUSY)
    if not mode: return refused(word, admit.NOT_ADMITTED, addr)                 # before anything is written
    got = round_trip.admit_person(cfg, c, addr, mode, attach)
    if got is None: return refused("no_person")
    person, k, bound = got
    if attach:                                                            # a sign-in to add: checked as any, nothing written
        if not credentials.unused(cfg, mode, addr, c["sub"], k): return None, "This sign-in already has a person here.", None, None, None, None
        return None, addr, hd, mode, c["sub"], k
    r = round_trip.admit_written(cfg, c, person, addr, hd, mode, k, bound, landing=landing)
    if not r[0]: admit.say_refused("too_many" if r[1] else "not_written")          # open_nodes gives a reason only for the rate
    return r


CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
EMAIL_OK = re.compile(r"[^@\s\x00-\x1f\x7f]{1,64}@[A-Za-z0-9.-]{1,253}")


def claims_profile(c):
    """the verified id token's `name`, `picture` (scope "profile") and verified `email` (scope "email"), each only in a plain shape: a name
    of 1-200 characters with no control character; a picture only as an https address on the provider's own image host (its picture_host);
    the email lower-case. Anything else is left out."""
    out = {}
    n = c.get("name")
    if isinstance(n, str):
        n = " ".join(CONTROL.sub(" ", n).split())
        if 0 < len(n) <= 200: out["name"] = n
    u = c.get("picture")
    if isinstance(u, str) and len(u) <= 2048 and config.PICTURE.match(u): out["picture"] = u
    e = c.get("email")   # the address the provider verified (scope "email")
    if c.get("email_verified") is True and isinstance(e, str) and len(e) <= 254 and EMAIL_OK.fullmatch(e): out["email"] = e.lower()
    return out


def profile(person, c, fill=None):
    """the Person node's `name`, `picture` and `email`, from the verified id token, written as that Person: one merge edit of only the fields
    that are missing or differ, at the revision read (so a sign-in made it, and a later sign-in with a new name or picture changes it).
    Nothing when they already match, when the node is not a Person, or on any fault: it never refuses a sign-in and admits no one.
    fill: the sign-in was added to this person: only fields that are missing are filled, so two sign-ins never undo each other."""
    want = claims_profile(c)
    if not want: return
    try:
        with transaction.tx(person) as x:
            r = x.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_change(id)", (person,)).fetchone()
        if not r: return
        b = json.loads(r[0])
        if not isinstance(b, dict) or b.get("kind") != "Person": return
        st = {k: v for k, v in want.items() if (not b.get(k) if fill else b.get(k) != v)}
        if st: batch.write(person, [{"op": "edit", "id": person, "rev": r[1], "set": st}])
    except Exception: pass


def own_nodes(person):
    """a Person's own nodes, written as that Person, each only when missing: its Person node, then its own Group (keyed by the
    Person, the Person its first member) in one write. -> True when both exist. A Person node that is there
    answers 409; a group key that is there applies nothing (operations.Existing), so no second member link is ever written."""
    for ops in ([{"op": "node", "id": person, "body": {"kind": "Person"}}],
                [{"op": "node", "key": "account-group:" + person, "body": {"kind": "Group", "name": "Account"}, "as": "g"},
                 {"op": "link", "src": person, "dst": "g", "kind": "member"}]):
        try: batch.write(person, ops)
        except errors.Fail as f:
            if f.status != 409: return False
    return True


def group_id(person):
    """the Person's own group, at its key in the Person's namespace"""
    return keys.key_id(person, "account-group:" + person)


def operator_keyed(key):
    """the record the operator keyed `key` (its id; it may not be there). Keys are made here, so the connections folder and binding.py
    name no key maker"""
    return keys.sid(key)


def grant_id(person, d):
    """the Person's Grant on the Connection the settings name, in the Person's namespace: the key connections/grants.py (grant_of) reads"""
    return keys.key_id(person, "grant:%s:%s" % (d["connection"], d["automation"]))


def account_nodes(person, grant=True):
    """what a new account gets, at every sign-in, written as the Person, each write only when its key is missing (a key that is there
    applies nothing of its write: operations.Existing). First, one write for each account.new declaration landed on "all"
    (grants.new_account, new_entries): the node at the entry's key in the Person's own account group's key space, the rights the entry
    names, and its `in` links. Then the Person's Grant on the Connection account.first_grant names (grants.first_grant): `change` on it
    for the broker's identity (it writes `active`), `see` on it and on the account group for the operator, and `see` on the Person node
    for the identity the Grant names (a declared Automation links the account record `about` the Person). Nothing declared, nothing
    written. A fault never refuses the sign-in: the next sign-in writes what is missing. grant=False: no Grant (a test person). The
    account's nodes are written on every brain; the Grant only where a credential broker is configured (calls.CFG)."""
    group = group_id(person)
    try: entries = above.grants.new_account()
    except Exception: entries = ()
    new_entries(person, entries)
    if not grant or not above.calls.CFG: return
    try:
        d = above.grants.first_grant()
        if not d:   # never silent; the sign-in itself still goes on
            print("signin: no Grant written for %s: first_grant unavailable (account.first_grant, broker_identity or core_broker_ok)" % person, flush=True)
            return
        exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + d["days"] * 86400))
        written = batch.write(person, [{"op": "node", "key": "grant:%s:%s" % (d["connection"], d["automation"]), "as": "t",
                          "body": above.grants.grant_body(d, person, exp)},
                         {"op": "link", "src": d["broker"], "dst": "t", "kind": "change"},
                         {"op": "link", "src": keys.OPERATOR, "dst": "t", "kind": "see"},
                         {"op": "link", "src": keys.OPERATOR, "dst": group, "kind": "see"},
                         {"op": "link", "src": d["automation"], "dst": person, "kind": "see"}])   # the account record's `about` link needs sight of the Person
        above.grants.grant_sight(person, d["connection"], d["automation"])   # its holder sees what it is a Grant on, while live
        above.grants.calls_as_declared(person, written, d)           # a Grant there already is narrowed to what the declaration names now, not widened
    except Exception as e:   # a database busy now included: the next sign-in writes it
        print("signin: no Grant written for %s now (%s); the next sign-in writes it" % (person, type(e).__name__), flush=True)


def missing_entries(person, entries):
    """the entries whose node is missing for this Person, in one read as the Person: () unless its own node is a Person and its own
    group (key account-group:<person>, which sign-in writes) is there, and then only the entries whose keyed id is not a node yet
    (one `= ANY`). The worker's pass over the declarations writes only these (new_entries). A fault reads as ()."""
    try:
        g = group_id(person)
        ids = {keys.space_key_id(g, e["key"]): e for e in entries}
        with transaction.tx(person) as c:
            r = c.execute("SELECT body FROM node WHERE id = %s", (person,)).fetchone()
            there = {str(x[0]) for x in c.execute("SELECT id FROM node WHERE id = ANY(%s::uuid[])", ([g] + list(ids),)).fetchall()}
        b = json.loads(r[0]) if r else None
        if not (isinstance(b, dict) and b.get("kind") == "Person" and g in there): return ()
        return [e for i, e in ids.items() if i not in there]
    except Exception: return ()


def new_entries(person, entries):
    """the account.new entries for one Person, as that Person: each entry's node at its key in the Person's own group's key space, the
    rights it names, its mark as the declaration's and its `in` links (grants.filer), one write each, create-only (a key that is there applies nothing:
    operations.Existing). Sign-in and the worker's pass (grants.rights_all) both go through this. A refused write is skipped; the next
    entry is still written. -> (made, failed): how many nodes were made, how many writes were refused"""
    group, made, failed = group_id(person), 0, 0
    for e in entries:
        try:
            r = batch.write(person, [{"op": "node", "space": group, "key": e["key"], "body": e["body"], "as": "c"}] +   # a group id
                                [{"op": "link", "src": r["group"], "dst": "c", "kind": r["kind"]} for r in e["rights"]], post=above.grants.filer(person, e))
            made += not (r and isinstance(r[0], dict) and r[0].get("existing"))
        except Exception: failed += 1
    return made, failed


def connect_next(person, sid, addr, hd, mode, sub):
    """(the provider's address, the binding cookie) when the Person's Grant waits for its connect, else None (any fault)"""
    try:
        d = above.grants.first_grant() if above.calls.CFG else None       # the operator's Person connects like any account
        if not d: return None
        return above.grants.sign_in_next((person, sid, addr, hd), grant_id(person, d), (sub,) if mode == "c" else None)
    except Exception: return None


def open_nodes(cfg, person, addr, hd):
    """an open person's sign-in. The first one: one write as the person makes its person node and one its private group (key
    account-group:<person>) with the person its only member; then its node budget, made by the operator (budget_nodes). A returning open
    person: rate-limited per address only; whatever is missing is made."""
    try:
        with transaction.tx(person) as c: new = not c.execute("SELECT 1 FROM node WHERE id = %s", (person,)).fetchone()
    except Exception: return None, None, None, None
    if not admit.rate_ok(cfg, addr, new): return None, "Too many sign-ins. Please try again in a minute.", None, None
    if not own_nodes(person): return None, None, None, None               # the same writes an allow-list Person gets
    if not budget_nodes(cfg, person): return None, None, None, None
    account_nodes(person)                                                 # after the budget, so its nodes count there
    return person, addr, hd, "c"


LANDING_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def landing_name(cb):
    """a sign-in's sealed callback (a path on this site, safe_callback) -> the one name it carries: its only path segment (/<name>) or its
    ws query value (/?ws=<name>), when that is a name (LANDING_NAME); else None. What a name means is not the core's: no list of names."""
    v = sealed_values.safe_callback(cb)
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
        with transaction.tx(person) as c: return not c.execute("SELECT 1 FROM node WHERE id = %s", (person,)).fetchone()
    except Exception: return False


def landing_kept(person, name, door=False):
    """the name (landing_name) a new person's first sign-in started from, kept once as the operator's node landing:<person> {kind: Landing,
    of, name, at, and a true flag when it came by the owner's door}, `see` for the person and for the operator's group: its own node, so
    reading it needs no sight of identity:<person>. What a name means is not the core's. Asked for only by admit_written (a person new at
    this sign-in) and the owner's door, and written by the core alone: a person keeps its first, and a repeat writes nothing. A fault is
    logged, and the sign-in goes on. -> the name kept, or None."""
    if not isinstance(name, str) or not LANDING_NAME.fullmatch(name): return None
    op = keys.OPERATOR
    body = {"kind": "Landing", "of": person, "name": name, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if door: body["test"] = True
    try:
        batch.write(op, [{"op": "node", "key": "landing:" + person, "body": body, "as": "l"},
                     {"op": "link", "src": person, "dst": "l", "kind": "see"},
                     {"op": "link", "src": keys.sid("operator:group"), "dst": "l", "kind": "see"}])
        return name
    except operations.Existing: return None                                        # kept before: the first counts
    except Exception as e:
        print("signin: no landing kept for %s: %s" % (person, type(e).__name__), flush=True)
        return None


def verified_email(person, c):
    """the address the provider verified at this sign-in, kept as a fact {kind: verified_email, email, iss, k, at} (source signin) on the
    operator's node identity:<person> (kind PersonIdentity, `see` for the person). The system acts on that node, so it is the system's and
    the person only sees it: the mail broker trusts this alone, never the Person's own editable `email`. Written when the newest such
    fact, of any sign-in of the person, names another address (or there is none), so the newest fact is always the address of the
    latest sign-in that verified one; never refuses a sign-in. The read and the write are two transactions: two sign-ins of one person
    with different addresses in the same instant may leave the earlier one newest, until the next sign-in. -> the address written, or None."""
    addr = claims_profile(c).get("email")
    if not addr or not isinstance(c.get("iss"), str) or not isinstance(c.get("sub"), str): return None
    op, k = keys.OPERATOR, credentials.credential_key(c["iss"], c["sub"])       # k: which sign-in verified it
    try:
        try: batch.write(op, [{"op": "node", "key": "identity:" + person, "body": {"kind": "PersonIdentity", "of": person}, "as": "i"},
                          {"op": "link", "src": person, "dst": "i", "kind": "see"}])
        except (errors.Fail, operations.Existing): pass                                 # made before: a repeat writes nothing
        nid = keys.key_id(op, "identity:" + person)
        with transaction.tx(op) as x:
            r = x.execute("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s AND body->>'kind' = 'verified_email' ORDER BY id DESC LIMIT 1",
                          (nid, op)).fetchone()
        last = (json.loads(r[0]) if isinstance(r[0], str) else r[0]) if r else None
        if isinstance(last, dict) and last.get("email") == addr: return None
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        batch.write(op, [{"op": "fact", "node": nid, "body": {"kind": "verified_email", "email": addr, "iss": c["iss"], "k": k, "at": at}, "source": "signin"}])
        return addr
    except Exception: return None


def budget_nodes(cfg, person):
    """the open person's node budget, written by the operator (the database lets only the operator write a limit): a node keyed
    node-budget:<person> in the operator's namespace, its "nodes" limit (records/budget.py lifts it in count mode), and `see` on it for
    the person (never change, which would let the person end the operator's change). Made once: a repeat finds the key and writes nothing.
    -> True when it exists."""
    try:
        batch.write(keys.OPERATOR, [{"op": "node", "key": "node-budget:" + person, "body": {"kind": "Budget", "of": person}, "as": "b"},
                                      {"op": "fact", "node": "b", "body": {"meter": budget.NODE_BUDGET, "limit": cfg["open_nodes"]}, "source": "signin"},
                                      {"op": "link", "src": person, "dst": "b", "kind": "see"}])
        return True
    except errors.Fail: return False


google_admit, google_person = provider_admit, provider_person   # other names of the two functions above
