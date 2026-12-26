"""How a connection is first made: the press that agrees, who may press, and the shape of a new one."""

import datetime
import json
import re
import time
import urllib.parse

from core.api.connections import assertion
from core.api.connections import calls
from core.api.connections import names
from core.api.connections import press
from core.api.language import check
from core.api.records import batch
from core.api.records import erase
from core.api.records import keys as records_keys
from core.api.records import nodes
from core.api.request import transaction
from core.api.signin import config
from core.api.signin import new_account as signin_new_account

# ---- sign-in: what a new account gets, its Grant, and the Grant's connect -------------------------
ENTRY_KEY = r"[a-z][a-z0-9_-]{0,63}"  # a key in the account group's own key space
ENTRY_BODY_CAP, RIGHTS_MAX = 4096, 4
RIGHTS_BATCH = 8   # entries in one core_account_rights call (the size its list takes): a batch, not a limit
ID_ONLY = {"openid", "email", "profile"}     # a Google sign-in that asks for who the person is and nothing else
SIGNIN_BROKER_S = 5                          # sign-in waits on the broker at most this long, then lands on the panel


def new_account(now=False):
    """what a new account gets, from the declarations landed on "all": each account.new:<key> {body, rights} or
    {body, rights, in}, plus each account.right:<key>:<group> {kind} another setup granted on that key (one whose key is not declared
    writes nothing) -> the well-formed entries sorted by key, each {key, body, rights: [{group: <a Group's id>, kind: see|change}],
    in: [<a collection's id>]}; or (). `in` (at most RIGHTS_MAX ids, [] when absent) names the collections the new node is
    filed in; a target the core would refuse (in_judged: core_account_in_why) is left out and logged. Declarations are public: keys,
    a kind and node ids, nothing private. A malformed entry is left out; there is no cap on how many: only the
    operator lands a Setup on "all", and only the operator ends one landed there or brings it back (the trigger b2_decl_end),
    so only the operator has declarations copied here. This file names no package, Group or key;
    sign-in (new_account.account_nodes) writes them. now: declarations that cannot be read now raise, and are not none."""
    d = calls.declared_now() if now else calls.declared()
    ks = sorted(k for k in d if k.startswith("account.new:"))
    out = []
    for dk in ks:
        k, e = dk[len("account.new:"):], d[dk]
        one = new_entry(d, k, e)
        if one: out.append(one)
    return in_judged(tuple(out))


IN_LOGGED: set = set()                    # (key, target, why) already logged by this process


def in_said(key, t, why):
    """a target left out, logged once per process (no person's id in the log)"""
    if (key, t, why) in IN_LOGGED: return
    IN_LOGGED.add((key, t, why)); print("new account key %s: in %s left out: %s" % (key, t, why), flush=True)


def in_judged(entries):
    """the declaration's half of the core's filing check (core_account_in_why with no person): each `in` target the core would refuse is
    left out and logged, judged again at the write (core_account_in) in the write's own transaction. Any fault reading it, or a database
    without the function: every target is left out (fail closed); the rest of the entry stands."""
    if not any(e["in"] for e in entries): return entries
    try:
        with transaction.tx(transaction.ALL) as c:
            if not c.execute("SELECT to_regprocedure('core_account_in_why(uuid,text,uuid)') IS NOT NULL").fetchone()[0]: raise LookupError("step")
            why = {(e["key"], t): c.execute("SELECT core_account_in_why(NULL, %s, %s)", (e["key"], t)).fetchone()[0] for e in entries for t in e["in"]}
    except Exception as x:
        why = {(e["key"], t): "unread (%s)" % type(x).__name__ for e in entries for t in e["in"]}
    for (k, t), y in why.items():
        if y is not None: in_said(k, t, y)
    return tuple(dict(e, **{"in": [t for t in e["in"] if why.get((e["key"], t)) is None]}) for e in entries)


def filer(person, e):
    """sign-in's post for the entry's write (new_account.new_entries), same transaction, as the Person, run only when the write made the node:
    the node is marked as made by its declaration, then its `in` links"""
    def post(c, out):
        marked(c, e)
        file_in(c, person, e)
    return post


def marked(c, e):
    """core_account_mark: the Person's node at the entry's key was made by the declaration, so the pass later gives it what sign-in could not
    and what is declared after (rights_all). A refusal or a fault refuses the whole write: no node without its mark, and the next sign-in or
    pass makes both. A database without the function: the node is made without the mark"""
    if c.execute("SELECT to_regprocedure('core_account_mark(text)') IS NOT NULL").fetchone()[0]:
        c.execute("SELECT core_account_mark(%s)", (e["key"],))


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


# ---- sight that follows a Grant ------------------------------------------------------------------------------------------------
# A Grant's holder sees what it is a Grant on, while it is live: the record the operator keyed connection:<the Grant's connection>
# (the one record a package's connection seeds; a copy at another id is not it). One `see` link from the Person's own group onto
# it, until the Grant's expiry: the access rules end it then by themselves. Written right after the Grant is written, through the
# core's own link and fact writes (the change record keeps link.add and link.end), as the operator. Only this code's own
# links: each write leaves a SIGHT_SOURCE fact on the record naming the group and the Grant, and a see link without that mark
# (a share by hand, with or without an until) is never renewed nor removed. A Grant ended before its expiry: sight_net, one
# statement a pass, finds the marked links whose Grant is no longer live and removes them.
SIGHT_SOURCE = "grant-sight"   # also each mark's body kind: the sight reads find it by the index fact_kind_newest, not by a scan of the source
CONNECTION_KEY = "connection:"      # the record a connection named N declares is at the operator's key connection:N
SIGHT_S = 300                       # sight_net at most once in this long
NEXT_SIGHT = [0.0]
# sight_net runs on the worker's tick, so a pass writes at most SIGHT_BATCH rows and stops starting rows after SIGHT_BUDGET_S (tuning,
# not a limit: the rest goes on at the next connections pass, CLAIM_S later, not SIGHT_S). A row that failed is skipped for SIGHT_S
# (never retried first, never every pass). SIGHT_SEEN: the last pass, for /readyz.
SIGHT_BATCH = 20
SIGHT_BUDGET_S = 1.0
SIGHT_FAILED: dict = {}                   # (group, record) -> monotonic time before which the net skips it
SIGHT_SEEN = {"at": None, "found": 0, "dropped": 0, "failed": 0, "skipped": 0, "left": 0, "ms": None}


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
    target = signin_new_account.operator_keyed(CONNECTION_KEY + connection)
    t = c.execute("SELECT body FROM node WHERE id = %s AND core_ended_at(id) IS NULL", (target,)).fetchone()
    tb = _obj(t[0]) if t else None
    return target if isinstance(tb, dict) and tb.get("kind") not in ("Person", "Group") else None


def sight_state(c, person, connection, automation):
    """in the operator's transaction c -> {target (None: not a record to see), group, grant, expires (None: the Grant is not live),
    held (the group has a see link on it), ours (that link carries this code's mark), until (the mark's)}"""
    group, gid = signin_new_account.group_id(person), signin_new_account.grant_id(person, {"connection": connection, "automation": automation})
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
        op = calls._operator()
        if not op: return None
        with transaction.tx(str(op)) as c: st = sight_state(c, str(person), connection, automation)
        ops = sight_ops(st)
        if ops and not dry:
            batch.write(str(op), ops)
        return ops
    except Exception as e:
        print("grant sight: %s not done (%s); its next Grant write tries again" % (person, type(e).__name__), flush=True)
        return None


# the net starts from the see links on the records (few) and calls core_sight_gone once per link: the newest mark of this code, and its
# Grant's end, judged in the database with the caller's access once per node (read row by row, every probe would walk all the record's
# facts through the access rules). A see link with no mark of this code is not its own
NET_SQL = ("SELECT l.dst::text, l.src::text, s.g::text FROM link l CROSS JOIN LATERAL (SELECT core_sight_gone(l.dst, l.src, %s) AS g) s "
           "WHERE l.dst = ANY(%s::uuid[]) AND l.kind = 2 AND s.g IS NOT NULL")


def sight_targets():
    """the records sight can be on: connection:<N> for each N a landed Grant declaration names (any declaration naming a connection
    and an automation, as first_grant reads one). A declaration removed later leaves no target here: its links' until still
    lapses them by the access rules, and a Grant written again finds nothing to renew. Declarations not read now raise: none read is not
    none declared"""
    out = []
    for _, d in sorted(calls.declared_now().items()):
        if isinstance(d, dict) and isinstance(d.get("connection"), str) and re.fullmatch(names.CONNECTION, d["connection"]) \
                and isinstance(d.get("automation"), str) and re.fullmatch(names.UUID, d["automation"]):
            t = signin_new_account.operator_keyed(CONNECTION_KEY + d["connection"])
            if t not in out: out.append(t)
    return out


def sight_net(dry=False):
    """the worker's net, at most once in SIGHT_S: ONE statement finds this code's marked links whose Grant was ended before its
    expiry, then each is removed with its fact, at most SIGHT_BATCH a pass and none started after SIGHT_BUDGET_S; with
    rows left the next pass is due at once (the worker's next connections pass). A row that failed is skipped for SIGHT_S.
    The pass is due again SIGHT_S later only once the operator, the targets and the links were read: a read that failed or was refused
    for now raises and leaves the pass due at the next connections pass, so a busy database never keeps an ended Grant's sight longer.
    -> {"dropped": n, "failed": n, "left": n, "links": [...]}, or None when not due"""
    if not dry and time.monotonic() < NEXT_SIGHT[0]: return None
    t0 = time.monotonic()
    op = calls._operator()
    if not op: return None
    ids = sight_targets()
    rows = []
    if ids:
        with transaction.tx(str(op)) as c: rows = c.execute(NET_SQL, (SIGHT_SOURCE, ids)).fetchall()   # per see link, one core_sight_gone call
    if not dry: NEXT_SIGHT[0] = t0 + SIGHT_S
    if not ids: return {"dropped": 0, "failed": 0, "left": 0, "links": []}
    out = {"dropped": 0, "failed": 0, "left": 0, "links": [(g, t) for t, g, _ in rows]}
    if dry: out["dropped"] = len(rows); return out
    for k in [k for k, u in SIGHT_FAILED.items() if u <= t0]: del SIGHT_FAILED[k]
    todo = [r for r in rows if (r[1], r[0]) not in SIGHT_FAILED]
    done, t1 = 0, time.monotonic()          # the budget runs from here: a slow find never stops the first row
    for t, g, gid in todo:
        if done >= SIGHT_BATCH or (done and time.monotonic() - t1 >= SIGHT_BUDGET_S): break
        done += 1
        ops = [{"op": "unlink", "src": g, "dst": t, "kind": "see"},
               {"op": "fact", "node": t, "body": {"kind": SIGHT_SOURCE, "group": g, "grant": gid, "dropped": True}, "source": SIGHT_SOURCE}]
        try:
            batch.write(str(op), ops)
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
    try: return datetime.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp() if isinstance(t, str) else None
    except (ValueError, OverflowError): return None


DECLARED = [None]                    # the declaration last applied to every Person (declared_pass)
REFUSED = {}                         # a Person whose pass was refused -> (refusals one after another, monotonic time of its next try)
RETRY_S, RETRY_MAX_S = 60, 3600      # the wait before a refused Person is tried again, doubled after each refusal up to the longest


def rights_all(entries, only=None):
    """the rights the account.new and account.right declarations name, added on every Person's own nodes, each Person in its own
    transaction, as the operator calling core_account_rights (which writes as that Person). Only added, and each right once: one that was
    ended stays ended, and a node the Person made at a declared key gets none and is filed nowhere. A declared node missing for a
    Person (a Person node with its own group; new_account.missing_entries, one read) is written first, as at sign-in
    (new_account.new_entries: same body, rights and `in`, keyed, create-only), so an existing node is untouched and a rerun writes
    nothing; an identity that is not a Person, or has no own group, gets no node. In the same transaction, each entry's `in` links missing
    on that Person's node (core_account_in, as that Person; one already there writes nothing); a link whose target a later declaration
    does not name stays. A link a Person removed is filed again only by the next pass: the next declaration revision or a process restart
    (declared_pass, DECLARED[0]). `only`: these Persons alone. -> {people, made, added, filed, failed, refused: the Persons refused}"""
    each = [{"key": e["key"], "rights": e["rights"]} for e in entries]
    rights = [json.dumps(each[i:i + RIGHTS_BATCH], separators=(",", ":")) for i in range(0, len(each), RIGHTS_BATCH)]
    op = str(calls._operator())
    with transaction.tx(op) as c: people = [str(r[0]) for r in c.execute("SELECT core_identities()").fetchall()]
    if only is not None: people = [p for p in people if p in only]
    made = added = filed = failed = 0
    refused = []
    ins = [e for e in entries if e.get("in")]
    for p in people:
        if p == op: continue   # the install root only: a member of the operator's group is a Person like any
        try:
            miss = signin_new_account.missing_entries(p, entries)            # one read; a Person with nothing missing writes nothing
            if miss:
                m, f = signin_new_account.new_entries(p, miss); made += m; failed += f   # a refused write is seen, and that Person is tried again
                if f: refused.append(p)
            with transaction.tx(op) as c:
                for r in rights: added += c.execute("SELECT core_account_rights(%s, %s::jsonb)", (p, r)).fetchone()[0] or 0
                for e in ins: filed += file_in(c, p, e)
        except Exception as e:
            failed += 1; refused.append(p); print("declared rights: one person refused (%s); tried again later" % type(e).__name__, flush=True)
    return {"people": len(people), "made": made, "added": added, "filed": filed, "failed": failed, "refused": refused}


def declared_pass():
    """the worker calls this every CLAIM_S: when the account.new declarations differ from the declaration last applied (or none was yet, as
    after a start), rights_all() -> its result; else, when a refused Person's wait is over, rights_all() for those alone; else None. A
    revision so reaches every Person within a minute, with no sign-in. A refused Person waits RETRY_S, twice as long after each
    refusal that follows another, at most RETRY_MAX_S."""
    es = new_account()
    if not es: return None
    k, now = json.dumps([[e["key"], e["rights"], e.get("in") or []] for e in es], sort_keys=True), time.monotonic()
    if k != DECLARED[0]:
        r = rights_all(es); DECLARED[0] = k; REFUSED.clear()   # a pass that fails as a whole leaves the declaration to the next tick
    else:
        due = {p for p, (_, t) in REFUSED.items() if t <= now}
        if not due: return None
        r = rights_all(es, due)
        for p in due - set(r["refused"]): REFUSED.pop(p, None)
    for p in set(r["refused"]):
        n = REFUSED.get(p, (0, 0))[0] + 1
        wait = RETRY_S * 2 ** (n - 1)
        REFUSED[p] = (n, now + (wait if wait < RETRY_MAX_S else RETRY_MAX_S))
    print("declared rights: %d people, %d made, %d added, %d filed, %d refused" % (r["people"], r.get("made", 0), r["added"], r.get("filed", 0),
                                                                                  len(r["refused"])), flush=True)
    return r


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
    """after the consent of one of the person's accounts: their Grant on the Connection that provider's accounts key (written once, as the
    Person, at their own key grant:<connection>:<automation>; `change` for the broker, which writes `active`, `see` for the operator),
    then the broker makes it active for this account. -> True when active (or the provider feeds nothing), False on any fault."""
    try: d = account_grant(provider)
    except Exception: return False   # the declarations or the broker not read now: a fault, not "nothing fed"
    if not d: return True
    try:
        op = calls._operator()
        if not op: return False
        exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + d["days"] * 86400))
        key = "grant:%s:%s" % (d["connection"], d["automation"])
        # a repeat of the same key is an "existing" answer (the first write's links stand): its id is the Grant's id
        written = batch.write(person, [{"op": "node", "key": key, "as": "t",
                                    "body": grant_body(d, person, exp)},
                                   {"op": "link", "src": d["broker"], "dst": "t", "kind": "change"},
                                   {"op": "link", "src": str(op), "dst": "t", "kind": "see"}])
        gid = str(written[0]["id"])
        calls_as_declared(person, written, d, widen=True)   # the person consented just now
        grant_sight(person, d["connection"], d["automation"])   # the Grant's holder sees what it is a Grant on, while it is live
        st, a = calls.call(cfg, "human", person, session, "POST", "/api/connections/%s/grant" % cid,
                     json.dumps({"grant": gid}, separators=(",", ":")).encode())
        return st == 200 and isinstance(a, dict) and a.get("state") == "active"
    except Exception:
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
        return url, press.bind(cfg, ss, state, False, opened)
    except Exception: return None


def press_key(E, keys):
    if E("BRAIN_BROKER_PRESS_KEY_FILE"):   # the server presses' role key (server_press.py); unset: /press/ is answered as any other path
        try: keys["press"] = assertion.load_key(E("BRAIN_BROKER_PRESS_KEY_FILE"))
        except assertion.KeyUnavailable as e: raise SystemExit("refused: BRAIN_BROKER_PRESS_KEY_FILE: %s" % e) from e
        if keys["press"] in (keys["human"], keys["sensors"]): raise SystemExit("refused: the press key must differ from the human and sensors keys (one role, one key)")


def rights_ok(rs):
    return len(rs) <= RIGHTS_MAX and all(isinstance(x, dict) and set(x) == {"group", "kind"}
            and isinstance(x["group"], str) and re.fullmatch(names.UUID, x["group"]) and x["kind"] in ("see", "change") for x in rs)


def new_entry(d, k, e):
    """one declared entry -> its well-formed {key, body, rights, in}, or None (left out)"""
    if not (isinstance(e, dict) and set(e) in ({"body", "rights"}, {"body", "rights", "in"})): return None
    bd, rs, ins = e["body"], e["rights"], e.get("in", [])
    if not re.fullmatch(ENTRY_KEY, k): return None
    if not (isinstance(bd, dict) and isinstance(bd.get("kind"), str) and len(json.dumps(bd)) <= ENTRY_BODY_CAP): return None
    if not isinstance(rs, list): return None
    rs = list(rs) + [{"group": rk.split(":", 2)[2], "kind": (rv or {}).get("kind") if isinstance(rv, dict) else None}
                     for rk, rv in sorted(d.items()) if rk.startswith("account.right:%s:" % k)]
    if not rights_ok(rs): return None
    if not (isinstance(ins, list) and len(ins) <= RIGHTS_MAX and all(isinstance(x, str) and re.fullmatch(names.UUID, x) for x in ins)): return None
    return {"key": k, "body": dict(bd), "rights": [{"group": x["group"], "kind": x["kind"]} for x in rs], "in": list(dict.fromkeys(ins))}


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
    if g.get("ended"): return "the grant was revoked or expired: its node is ended (C6)"   # the same word as for a revoked one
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


ACCOUNT_GROUP = "account-group:"   # a Person's own account group, at their own key (sign-in makes it, as the Person)
