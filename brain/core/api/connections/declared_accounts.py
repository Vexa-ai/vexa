"""What a new account gets: the account.new declarations, written for every Person.

Each account.new:<key> {body, rights} or {body, rights, in}, plus each account.right:<key>:<group> {kind} another setup granted on that
key, names a node in the Person's own account group's key space, the rights other Groups hold on it, and the collections it is filed
in. Sign-in writes them for the person who signs in (signin/new_account.account_nodes); the worker's declared_pass writes them for
every Person when the declarations change. Declarations are public: keys, a kind and node ids, nothing private. Only the operator
lands a Setup on "all", and only the operator ends one landed there or brings it back (the trigger b2_decl_end), so only the
operator has declarations copied here. This file names no package, Group or key."""

import json
import re
import time

from core.api.connections import calls
from core.api.connections import calls as names
from core.api.request import transaction
from core.api.signin import new_account as signin_new_account

ACCOUNT_GROUP = "account-group:"   # a Person's own account group, at their own key (sign-in makes it, as the Person)
ENTRY_KEY = r"[a-z][a-z0-9_-]{0,63}"  # a key in the account group's own key space
ENTRY_BODY_CAP, RIGHTS_MAX = 4096, 4
PEOPLE_BATCH = 50   # people in one transaction of rights_all: a batch, not a limit
RIGHTS_BATCH = 8   # entries in one core_account_rights call (the size its list takes): a batch, not a limit

DECLARED = [None]                    # the declarations last applied to every Person (declared_pass)
REFUSED = {}                         # a Person whose pass was refused -> (refusals one after another, monotonic time of its next try)
RETRY_S, RETRY_MAX_S = 60, 3600      # the wait before a refused Person is tried again, doubled after each refusal up to the longest
IN_LOGGED: set = set()               # (key, target, why) already logged by this process


def entries(now=False):
    """the well-formed entries, sorted by key, each {key, body, rights: [{group: <a Group's id>, kind: see|change}], in: [<a
    collection's id>]}, with every `in` target the core would refuse left out and logged (in_judged); or (). now: declarations that
    cannot be read now raise, and are not none."""
    return in_judged(well_formed(calls.declared_now() if now else calls.declared()))


def declared_pass():
    """the worker calls this every CLAIM_S: when the declarations differ from those last applied (or none were yet, as after a start),
    rights_all() -> its result; else, when a refused Person's wait is over, rights_all() for those alone; else None, having asked
    the database nothing. A revision so reaches every Person within a minute, with no sign-in. A refused Person waits RETRY_S, twice
    as long after each refusal that follows another, at most RETRY_MAX_S."""
    found = well_formed(calls.declared())
    if not found: return None
    k, now = json.dumps([[e["key"], e["rights"], e["in"]] for e in found], sort_keys=True), time.monotonic()
    if k != DECLARED[0]:
        r = rights_all(in_judged(found)); DECLARED[0] = k; REFUSED.clear()   # a pass that fails as a whole leaves the declarations to the next tick
    else:
        due = {p for p, (_, t) in REFUSED.items() if t <= now}
        if not due: return None
        r = rights_all(in_judged(found), due)
        for p in due - set(r["refused"]): REFUSED.pop(p, None)
    for p in set(r["refused"]):
        n = REFUSED.get(p, (0, 0))[0] + 1
        REFUSED[p] = (n, now + min(RETRY_S * 2 ** (n - 1), RETRY_MAX_S))
    print("declared rights: %d people, %d made, %d added, %d filed, %d refused" % (r["people"], r["made"], r["added"], r["filed"],
                                                                                  len(r["refused"])), flush=True)
    return r


def rights_all(found, only=None):
    """the rights the declarations name, added on every Person's own nodes, as the operator calling core_account_rights (which writes
    as that Person): PEOPLE_BATCH people a transaction, each in its own savepoint, so one refused Person undoes nobody else and no
    transaction grows with the base. Only added,
    and each right once: one that was ended stays ended, and a node the Person made at a declared key gets none and is filed nowhere.
    A declared node missing for a Person (signin_new_account.missing_entries) is written first, as at sign-in (same body, rights and
    `in`, keyed, create-only), so an existing node is untouched and a rerun writes nothing; an identity that is not a Person, or has no
    own group, gets no node. Then each entry's `in` links missing on that Person's node; a link whose target a later declaration does
    not name stays. A link a Person removed is filed again only by the next pass that applies: the next revision or a process restart.
    `only`: these Persons alone. -> {people, made, added, filed, failed, refused: the Persons refused}"""
    each = [{"key": e["key"], "rights": e["rights"]} for e in found]
    rights = [json.dumps(each[i:i + RIGHTS_BATCH], separators=(",", ":")) for i in range(0, len(each), RIGHTS_BATCH)]
    ins = [e for e in found if e.get("in")]
    op = str(calls._operator())
    with transaction.tx(op) as c: people = [str(r[0]) for r in c.execute("SELECT core_identities()").fetchall()]
    people = [p for p in people if p != op and (only is None or p in only)]   # the install root only: an operator's member is a Person like any
    out = {"people": len(people), "made": 0, "added": 0, "filed": 0, "failed": 0, "refused": []}
    for p in people:                                     # the nodes first: each is the Person's own write
        try:
            miss = signin_new_account.missing_entries(p, found)
            if miss:
                m, f = signin_new_account.new_entries(p, miss); out["made"] += m; out["failed"] += f
                if f: out["refused"].append(p)
        except Exception as e: _refused(out, p, e)
    for i in range(0, len(people), PEOPLE_BATCH):         # then the rights and filings, PEOPLE_BATCH people a transaction
        with transaction.tx(op) as c:
            for p in people[i:i + PEOPLE_BATCH]:
                try:
                    with c.transaction():
                        added = sum(c.execute("SELECT core_account_rights(%s, %s::jsonb)", (p, r)).fetchone()[0] or 0 for r in rights)
                        filed = sum(file_in(c, p, e) for e in ins)
                    out["added"] += added; out["filed"] += filed
                except Exception as e: _refused(out, p, e)
    return out


def _refused(out, p, e):
    out["failed"] += 1; out["refused"].append(p)
    print("declared rights: one person refused (%s); tried again later" % type(e).__name__, flush=True)


def filer(person, e):
    """sign-in's post for the entry's write (signin_new_account.new_entries), same transaction, as the Person, run only when the
    write made the node: the node is marked as made by its declaration, then its `in` links"""
    def post(c, out):
        marked(c, e)
        file_in(c, person, e)
    return post


def marked(c, e):
    """core_account_mark: the Person's node at the entry's key was made by the declaration, so the pass later gives it what sign-in
    could not and what is declared after. A refusal or a fault refuses the whole write: no node without its mark, and the next
    sign-in or pass makes both."""
    c.execute("SELECT core_account_mark(%s)", (e["key"],))


def file_in(c, person, e):
    """the entry's `in` links for the Person's node at its key, in the caller's transaction c: core_account_in judges each target
    again and writes it as the Person, or answers why not. Each in its own savepoint, so a fault leaves the rest of the transaction
    as it was. -> how many were filed"""
    n = 0
    for t in e.get("in") or ():
        try:
            with c.transaction():
                r = c.execute("SELECT core_account_in(%s, %s, %s)", (person, e["key"], t)).fetchone()[0]
        except Exception as x: r = "fault (%s)" % type(x).__name__
        if r == "filed": n += 1
        elif r != "there": in_said(e["key"], t, r)
    return n


IN_WHY_SQL = "SELECT k, t::text, core_account_in_why(NULL, k, t) FROM unnest(%s::text[], %s::uuid[]) AS u(k, t)"


def in_judged(found):
    """the declarations' half of the core's filing check: each `in` target core_account_in_why would refuse is left out and logged,
    all in one statement; the write judges again (core_account_in) in its own transaction. Any fault reading it: every target is
    left out (fail closed); the rest of the entry stands."""
    pairs = [(e["key"], t) for e in found for t in e["in"]]
    if not pairs: return found
    try:
        with transaction.tx(transaction.ALL) as c:
            why = {(k, t): y for k, t, y in c.execute(IN_WHY_SQL, ([k for k, _ in pairs], [t for _, t in pairs])).fetchall()}
    except Exception as x:
        why = {p: "unread (%s)" % type(x).__name__ for p in pairs}
    for (k, t), y in why.items():
        if y is not None: in_said(k, t, y)
    return tuple(dict(e, **{"in": [t for t in e["in"] if (e["key"], t) in why and why[(e["key"], t)] is None]}) for e in found)


def in_said(key, t, why):
    """a target left out, logged once per process (no person's id in the log)"""
    if (key, t, why) in IN_LOGGED: return
    IN_LOGGED.add((key, t, why)); print("new account key %s: in %s left out: %s" % (key, t, why), flush=True)


def well_formed(d):
    """the declarations d -> the well-formed account.new entries, sorted by key, not yet judged; a malformed one is left out"""
    out = []
    for dk in sorted(k for k in d if k.startswith("account.new:")):
        one = new_entry(d, dk[len("account.new:"):], d[dk])
        if one: out.append(one)
    return tuple(out)


def new_entry(d, k, e):
    """one declared entry, with the account.right declarations on its key -> its well-formed {key, body, rights, in}, or None"""
    if not (isinstance(e, dict) and set(e) in ({"body", "rights"}, {"body", "rights", "in"})): return None
    bd, rs, ins = e["body"], e["rights"], e.get("in", [])
    if not re.fullmatch(ENTRY_KEY, k): return None
    if not (isinstance(bd, dict) and isinstance(bd.get("kind"), str) and len(json.dumps(bd)) <= ENTRY_BODY_CAP): return None
    if not isinstance(rs, list): return None
    rs = list(rs) + [{"group": rk.split(":", 2)[2], "kind": rv.get("kind") if isinstance(rv, dict) else None}
                     for rk, rv in sorted(d.items()) if rk.startswith("account.right:%s:" % k)]
    if not rights_ok(rs): return None
    if not (isinstance(ins, list) and len(ins) <= RIGHTS_MAX and all(isinstance(x, str) and re.fullmatch(names.UUID, x) for x in ins)): return None
    return {"key": k, "body": dict(bd), "rights": [{"group": x["group"], "kind": x["kind"]} for x in rs], "in": list(dict.fromkeys(ins))}


def rights_ok(rs):
    return len(rs) <= RIGHTS_MAX and all(isinstance(x, dict) and set(x) == {"group", "kind"}
            and isinstance(x["group"], str) and re.fullmatch(names.UUID, x["group"]) and x["kind"] in ("see", "change") for x in rs)
