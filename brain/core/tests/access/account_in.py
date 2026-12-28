"""a new account's node filed `in` a declared collection (core/sql/access/joining.sql). account.new:<key> may carry
"in": [<collection id>, ...]; the Person's node at <key> is filed there, as the Person, only when every live see or change holder on the
collection and on every collection it is in is one of the entry's rights groups (change only by a group the entry gives change), the
collection is a Collection and not ended, and the source is the Person's own node at that key. Without this, the Person's own `in`
link is refused (link_rights: change on the collection). Acts run as core_app with core.caller set; the stand superuser only reads."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import declared_accounts
from core.api.connections import grants
from core.api.records import keys as records_keys
from core.api.signin import new_account
from core.tests.api.stand_in import stand_in
import json, os
import psycopg
from lib import *

J = json.dumps
su, app = fresh_db("core_account_in"); w = World("core_account_in", su, app); C = Checks()
OP = w.person(9901, J({"kind": "Person", "name": "operator"}))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
P = w.person(9902, J({"kind": "Person", "name": "pat"}))
Q = w.person(9903, J({"kind": "Person", "name": "quinn"}))
R = w.person(9904, J({"kind": "Person", "name": "rae"}))
LAND = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"


def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def decl(k, v): return {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": k, "value": v}
def group(who, key):
    g = w.run(who, "SELECT core_key_id(%s)::text", (key,))[0][0]
    w.run(who, "SELECT core_node_key(%s, %s)", (key, J({"kind": "Group", "name": key})))
    w.link(who, who, g, MEMBER)
    return g
def in_space(who, space, key, body):
    w.run(who, "SELECT core_node_space_key(%s, %s, %s)", (space, key, J(body)))
    return w.run(who, "SELECT core_space_key_id(%s, %s)::text", (space, key))[0][0]
def setup(who, name, version, decls, holds):
    s = mk(who, {"kind": "Setup", "name": name, "version": version, "holds": holds})
    for d in decls: w.link(who, mk(who, d), s, IN)
    r = w.act(who, LAND, (ALL, s))
    if r != "done": raise RuntimeError("landing %s: %s" % (name, r))
    return s
def account(p, keys, g=None):
    """what sign-in writes for p (signin.account_nodes): its account group, then each key's node with change for GP"""
    ag = w.run(p, "SELECT core_key_id('account-group:' || %s)::text", (p,))[0][0]
    if not w.one("SELECT count(*) FROM node WHERE id = %s", (ag,)):
        w.run(p, "SELECT core_node_key('account-group:' || %s, %s)", (p, J({"kind": "Group", "name": "Account"})))
        w.link(p, p, ag, MEMBER)
    out = {}
    for k in keys:
        out[k] = declared_node(p, ag, k, {"kind": "Collection", "name": k}, g or GP)
    return out
def declared_node(p, ag, k, body, grp):
    """a node and its declared right in one transaction, as sign-in writes them"""
    with As(app, p) as x:
        n = x.execute("SELECT id::text FROM core_node_space_key(%s, %s, %s)", (ag, k, J(body))).fetchone()[0]
        x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (grp, n, CHANGE))
        try:                                                                    # sign-in's mark, where a declaration in force makes the key
            with x.transaction(): x.execute("SELECT core_account_mark(%s)", (k,))
        except psycopg.errors.InsufficientPrivilege: pass
    return n
def file_(who, p, k, t):
    try: return w.run(who, "SELECT core_account_in(%s, %s, %s)", (p, k, t))[0][0]
    except psycopg.Error as e: return "refused: %s %s" % (e.sqlstate or "", e.diag.message_primary)
def why(who, p, k, t): return w.run(who, "SELECT core_account_in_why(%s, %s, %s)", (p, k, t))[0][0]
def filed(n, t): return w.rows("SELECT by::text FROM link WHERE src = %s AND dst = %s AND kind = 5 AND (until IS NULL OR until > now())", (n, t))


# the package side, written by the operator: its group GP, its scope collection T at GP's key (GP the only holder), more targets
GP = group(OP, "pkg-group")
GX = group(OP, "other-group")
T = in_space(OP, GP, "scope", {"kind": "Collection", "name": "scope"})
TF = in_space(OP, GP, "foreign", {"kind": "Collection", "name": "foreign"}); w.link(OP, GX, TF, SEE)        # a holder outside the rights
TP = in_space(OP, GP, "public", {"kind": "Collection", "name": "public"})
TN = in_space(OP, GP, "note", {"kind": "Note", "name": "not a collection"})
TE = in_space(OP, GP, "ended", {"kind": "Collection", "name": "ended"})
TA = in_space(OP, GX, "outer", {"kind": "Collection", "name": "outer"})                                   # GX holds the outer one
TI = in_space(OP, GP, "inner", {"kind": "Collection", "name": "inner"}); w.link(OP, TI, TA, IN)          # inner sits in outer
holders = lambda t: sorted(str(a) for (a,) in w.rows("SELECT src FROM link WHERE dst = %s AND kind IN (2, 3)", (t,)))
C.add("0 the scope collection's only holder is the package group (made at its key)", holders(T) == [GP], holders(T))

RIGHT = [{"group": GP, "kind": "change"}]
S1 = setup(OP, "Pkg", 1, [decl("account.new:things", {"body": {"kind": "Collection"}, "rights": RIGHT, "in": [T, TF, TN, TE]}),
                          decl("account.new:deep", {"body": {"kind": "Collection"}, "rights": RIGHT, "in": [TI]}),
                          decl("account.new:pub", {"body": {"kind": "Collection"}, "rights": RIGHT, "in": [TP]}),
                          decl("account.new:seen", {"body": {"kind": "Collection"}, "rights": [{"group": GP, "kind": "see"}], "in": [T]}),
                          decl("account.new:plain", {"body": {"kind": "Collection"}, "rights": RIGHT})], [GP])
C.add("0 a declaration carrying in lands (its shape is the core's {body, rights} and more)", w.one("SELECT count(*) FROM landed_decl WHERE key LIKE 'account.new:%%'") == 5)
w.run(OP, "SELECT core_publish(%s)", (TP,)) if w.one("SELECT to_regprocedure('core_publish(uuid)') IS NOT NULL") else w.link(OP, ALL, TP, SEE)
w.run(OP, "SELECT core_end(%s, 'person')", (TE,))

N = account(P, ["things", "seen", "plain", "deep", "pub"])

# ---- 1: the gap: the Person's own `in` link is refused ---------------------------------------------------------------------------
r = w.act(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (N["things"], T))
C.add("1 without core_account_in the Person's own `in` link into the package's collection is refused (link_rights)", r.startswith("refused"), r)

# ---- 2: filed, once ------------------------------------------------------------------------------------------------------------
C.add("2 the declaration's part alone (no person) judges the scope collection fine", why(P, None, "things", T) is None)
C.add("2 the Person files its node in the declared collection", file_(P, P, "things", T) == "filed")
C.add("2 the link is the Person's (link.by), kind 5, from its own node at the key", filed(N["things"], T) == [(P,)], filed(N["things"], T))
C.add("2 the collection is now an ancestor of the node (closure, kind 5)", w.one("SELECT count(*) FROM closure WHERE node = %s AND anc = %s AND kind = 5", (N["things"], T)) == 1)
C.add("2 again: 'there', nothing new", file_(P, P, "things", T) == "there" and len(filed(N["things"], T)) == 1)
C.add("2 the sweep leaves it (the Person made the node it files)", w.one("SELECT count(*) FROM core_filing_stale() WHERE node = %s", (N["things"],)) == 0)

# ---- 3: refused targets write nothing ------------------------------------------------------------------------------------------
for name, t, want in (("a holder outside the rights (foreign)", TF, "a holder outside the declared rights"),
                      ("not a Collection", TN, "not a collection"), ("ended", TE, "ended"),
                      ("not named in the declaration", TP, "not declared"), ("a node that is no node", fid(99999), "not declared")):
    got = file_(P, P, "things", t)
    C.add("3 %s: %r, nothing written" % (name, want), got == want and not filed(N["things"], t), got)
C.add("3 a holder outside the rights on a collection the target is in: refused", file_(P, P, "deep", TI) == "a holder outside the declared rights"
      and not filed(N["deep"], TI))
C.add("3 a group given see only: a collection it holds change on is refused (filing would give it change)", file_(P, P, "seen", T) == "a holder outside the declared rights"
      and not filed(N["seen"], T))
C.add("3 a key that declares no in: not declared", file_(P, P, "plain", T) == "not declared" and not filed(N["plain"], T))
C.add("3 a public collection (everyone sees it) is refused", file_(P, P, "pub", TP) == "a holder outside the declared rights")

# ---- 4: who may call ---------------------------------------------------------------------------------------------------------
NQ = account(Q, ["things"])
C.add("4 another Person may not file someone else's node (42501)", file_(R, Q, "things", T).startswith("refused: 42501") and not filed(NQ["things"], T))
C.add("4 nor ask about it", w.act(R, "SELECT core_account_in_why(%s, 'things', %s)", (Q, T)).startswith("refused"))
C.add("4 the operator files a Person's node for it (the backfill), as that Person", file_(OP, Q, "things", T) == "filed" and filed(NQ["things"], T) == [(Q,)])
with As(app, P) as x:
    x.execute("SELECT set_config('core.bounded', (now() + interval '1 hour')::text, true)")
    try: x.execute("SELECT core_account_in(%s, 'plain', %s)", (P, T)); rb = "done"
    except psycopg.Error as e: rb = e.sqlstate
C.add("4 a bounded caller may not (42501)", rb == "42501", rb)
C.add("4 a Person with no node at the key: 'no node'", file_(OP, R, "things", T) == "no node")

# ---- 5: the declaration loses its in: the link stays (no unlinking), nothing new is filed ---------------------------------------
setup(OP, "Pkg", 2, [decl("account.new:things", {"body": {"kind": "Collection"}, "rights": RIGHT}),
                     decl("account.new:seen", {"body": {"kind": "Collection"}, "rights": [{"group": GP, "kind": "see"}]}),
                     decl("account.new:plain", {"body": {"kind": "Collection"}, "rights": RIGHT})], [GP])
C.add("5 a later version without in: the link already written stays", filed(N["things"], T) == [(P,)])
NR = account(R, ["things"])
C.add("5 ...and a new account is no longer filed: not declared", file_(R, R, "things", T) == "not declared" and not filed(NR["things"], T))

# ---- 6: the Person may still take its own node out ---------------------------------------------------------------------------
C.add("6 the Person ends its own filing (its node, its link)", w.act(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 5", (N["things"], T)) == "done")

# ---- 7: brain-api's code on this core (core/api: connections.new_account, signin.account_nodes, connections.rights_all) ------------
# A stand-in for server.py: tx as core_app with the caller set (as server.tx), declared() from core_declarations(), and write() for the
# sign-in's one batch: the node at its key (Existing: the key there, nothing applies), its rights, then post in the same transaction.
import sys


class Shim:
    ALL = ALL
    seedkeys = records_keys
    AGENT = None
    @staticmethod
    def tx(caller): return As(app, caller)
    @staticmethod
    def declared(): return {k: v for k, v in w.run(OP, "SELECT key, value FROM core_declarations()")}
    @staticmethod
    def write(caller, ops, post=None):
        with As(app, caller) as c:
            n = ops[0]
            nid, made = c.execute("SELECT id::text, created FROM core_node_space_key(%s, %s, %s)", (n["space"], n["key"], J(n["body"]))).fetchone()
            if not made: return [{"id": nid, "existing": True}]           # server.Existing: a key that is there applies nothing
            for o in ops[1:]:
                c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (o["src"], nid if o["dst"] == n["as"] else o["dst"], {"see": 2, "change": 3}[o["kind"]]))
            if post: post(c, [{"id": nid}])
        return [{"id": nid}]


stand_in(Shim)
calls.CFG = {"on": 1}
records_keys.OPERATOR = OP
setup(OP, "Pkg", 3, [decl("account.new:things", {"body": {"kind": "Collection"}, "rights": RIGHT, "in": [T, TN]}),
                     decl("account.new:plain", {"body": {"kind": "Collection"}, "rights": RIGHT})], [GP])
es = {e["key"]: e for e in declared_accounts.entries()}
C.add("7 new_account on this core: in carries the scope collection; the non-Collection target is left out at the read (in_judged)",
      es["things"]["in"] == [T] and es["plain"]["in"] == [], {k: e["in"] for k, e in es.items()})
U = w.person(9905, J({"kind": "Person", "name": "uma"}))
ag = w.run(U, "SELECT core_key_id('account-group:' || %s)::text", (U,))[0][0]
w.run(U, "SELECT core_node_key('account-group:' || %s, %s)", (U, J({"kind": "Group", "name": "Account"}))); w.link(U, U, ag, MEMBER)
new_account.account_nodes(U, grant=False)
NU = {k: w.run(U, "SELECT core_space_key_id(%s, %s)::text", (ag, k))[0][0] for k in ("things", "plain")}
C.add("7 sign-in: a new account's node is filed in the declared collection, as the Person, with its declared right", filed(NU["things"], T) == [(U,)]
      and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (GP, NU["things"])) == 1)
C.add("7 sign-in: the account without in is given its node and right and no `in` link", w.one("SELECT count(*) FROM link WHERE src = %s AND kind = 5", (NU["plain"],)) == 0
      and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (GP, NU["plain"])) == 1)
cnt = lambda p: w.one("SELECT (SELECT count(*) FROM link WHERE by = %s) + (SELECT count(*) FROM node WHERE by = %s)", (p, p))
c0 = cnt(U); new_account.account_nodes(U, grant=False)
C.add("7 a second sign-in of the same Person writes nothing new", cnt(U) == c0, (c0, cnt(U)))
# the backfill: Persons with the node and no link (V made before the declaration carried in), filed once by the worker's declared pass
V = w.person(9906, J({"kind": "Person", "name": "vic"}))
agv = w.run(V, "SELECT core_key_id('account-group:' || %s)::text", (V,))[0][0]
w.run(V, "SELECT core_node_key('account-group:' || %s, %s)", (V, J({"kind": "Group", "name": "Account"}))); w.link(V, V, agv, MEMBER)
NV = declared_node(V, agv, "things", {"kind": "Collection"}, GP)
TOUCH = """SELECT count(*) FROM core_identity i
  WHERE EXISTS (SELECT 1 FROM node n WHERE n.id = core_space_key_id(core_key_id_of(i.id, 'account-group:' || i.id), %s))
    AND NOT EXISTS (SELECT 1 FROM link l WHERE l.src = core_space_key_id(core_key_id_of(i.id, 'account-group:' || i.id), %s)
                      AND l.dst = %s AND l.kind = 5 AND (l.until IS NULL OR l.until > now()))"""
before = w.one(TOUCH, ("things", "things", T))
declared_accounts.DECLARED[0] = None
r1 = declared_accounts.declared_pass()
C.add("7 the backfill (declared_pass) files each existing account once, as that Person: the Persons the count query names", r1 and r1["filed"] == before and not r1["failed"]
      and filed(NV, T) == [(V,)] and filed(N["things"], T) == [(P,)] and w.one(TOUCH, ("things", "things", T)) == 0, (before, r1))
C.add("7 ...the Person whose filing the Person ended is filed again (an account node in scope is the declaration's)", filed(N["things"], T) == [(P,)])
C.add("7 the pass is not run again while the declaration is unchanged", declared_accounts.declared_pass() is None)
declared_accounts.DECLARED[0] = None
r2 = declared_accounts.declared_pass()
C.add("7 run again on purpose: a no-op (nothing added, nothing filed)", r2 and r2["filed"] == 0 and r2["added"] == 0 and not r2["failed"], r2)

# ---- 8: the declared pass makes a Person's missing account nodes, as sign-in does (signin.new_entries) --------------------------------
def acct(n, body):
    x = w.person(n, J(body)); g = w.run(x, "SELECT core_key_id('account-group:' || %s)::text", (x,))[0][0]
    w.run(x, "SELECT core_node_key('account-group:' || %s, %s)", (x, J({"kind": "Group", "name": "Account"}))); w.link(x, x, g, MEMBER)
    return x, g
Wp, agw = acct(9907, {"kind": "Person", "name": "wes"})                # a Person whose account predates the declaration: no nodes
Zp, agz = acct(9908, {"kind": "Agent", "name": "zed"})                 # an identity that is not a Person, with an account group
NW = {k: w.run(Wp, "SELECT core_space_key_id(%s, %s)::text", (agw, k))[0][0] for k in ("things", "plain")}
NZ = [w.run(Zp, "SELECT core_space_key_id(%s, %s)::text", (agz, k))[0][0] for k in ("things", "plain")]
node = lambda n: w.one("SELECT count(*) FROM node WHERE id = %s", (n,))
vrev = w.one("SELECT rev FROM node WHERE id = %s", (NV,)); vlinks = w.one("SELECT count(*) FROM link WHERE src = %s OR dst = %s", (NV, NV))
C.add("8 setup: W has neither node, Z neither", not any(node(n) for n in list(NW.values()) + NZ))
declared_accounts.DECLARED[0] = None
r3 = declared_accounts.declared_pass()
C.add("8 missing: the pass makes W's two nodes once, as W, with the declared body and right", r3 and r3["made"] == 2 and not r3["failed"]
      and all(w.one("SELECT count(*) FROM node WHERE id = %s AND by = %s AND body::jsonb->>'kind' = 'Collection'", (n, Wp)) == 1 for n in NW.values())
      and all(w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (GP, n)) == 1 for n in NW.values()), r3)
C.add("8 ...and its declared `in`, as at sign-in (things filed in T; plain in nothing)", filed(NW["things"], T) == [(Wp,)]
      and w.one("SELECT count(*) FROM link WHERE src = %s AND kind = 5", (NW["plain"],)) == 0)
C.add("8 existing: V's node at the key is untouched (rev, links)", w.one("SELECT rev FROM node WHERE id = %s", (NV,)) == vrev
      and w.one("SELECT count(*) FROM link WHERE src = %s OR dst = %s", (NV, NV)) == vlinks)
C.add("8 not a Person: Z's account gets no node", not any(node(n) for n in NZ))
rows = lambda: w.one("SELECT (SELECT count(*) FROM node) + (SELECT count(*) FROM link) + (SELECT count(*) FROM fact)")
c3 = rows(); declared_accounts.DECLARED[0] = None
C.add("8 missing_entries: one read finds nothing missing for W; for Z (not a Person) nothing", new_account.missing_entries(Wp, declared_accounts.entries()) == []
      and new_account.missing_entries(Zp, declared_accounts.entries()) is None)
WR = []; _w = Shim.write; Shim.write = staticmethod(lambda caller, ops, post=None: WR.append(caller) or _w(caller, ops, post))
r4 = declared_accounts.declared_pass()
Shim.write = staticmethod(_w)
C.add("8 a pass with nothing missing calls no write at all (no rolled-back keyed writes)", WR == [], WR)
C.add("8 rerun: nothing made, added or filed; no row written", r4 and r4["made"] == 0 and r4["added"] == 0 and r4["filed"] == 0 and not r4["failed"]
      and rows() == c3, (r4, c3, rows()))
Yp, agy = acct(9909, {"kind": "Person", "name": "yan"})                # a Person whose node write is refused
_w = Shim.write
def refuse(caller, ops, post=None):
    if caller == Yp: raise RuntimeError("refused")
    return _w(caller, ops, post)
Shim.write = staticmethod(refuse); declared_accounts.DECLARED[0] = None
r5 = declared_accounts.declared_pass(); w5 = dict(declared_accounts.REFUSED)
Shim.write = staticmethod(_w)
waits = declared_accounts.declared_pass()                                        # within the wait: nobody is tried again
declared_accounts.REFUSED[str(Yp)] = (1, 0.0)     # the wait is over
r5b = declared_accounts.declared_pass()
C.add("8 refused: each refused write counts in failed (2), Y alone waits to be tried again, and Y's next pass, Y's alone, makes both",
      r5 and r5["failed"] == 2 and r5["made"] == 0 and list(w5) == [str(Yp)] and waits is None
      and r5b and r5b["people"] == 1 and r5b["made"] == 2 and not declared_accounts.REFUSED, (r5, w5, waits, r5b))
import contextlib, io
_m = new_account.missing_entries
def miss_refused(p, es):
    if p == str(Yp): raise RuntimeError("refused")
    return _m(p, es)
new_account.missing_entries = miss_refused; declared_accounts.DECLARED[0] = None
with contextlib.redirect_stdout(io.StringIO()) as said: r8 = declared_accounts.declared_pass()
new_account.missing_entries = _m
_op = calls._operator
def no_operator(): raise RuntimeError("the database is not reachable")
calls._operator = no_operator; declared_accounts.DECLARED[0] = None
try: declared_accounts.declared_pass(); failed_whole = False
except RuntimeError: failed_whole = True
calls._operator = _op
r9 = declared_accounts.declared_pass()
C.add("8 a pass that fails as a whole is run again on the next tick", failed_whole and r9 is not None and r9["people"] > 1, (failed_whole, r9))
C.add("8 a Person refused by an error: counted, and no line the pass prints names it", r8 and r8["failed"] == 1 and "refused" in said.getvalue()
      and str(Yp) not in said.getvalue(), (r8, said.getvalue()))

# ---- 9: more account.new keys than one core_account_rights call takes (8) ------------------------------------------
GM = group(OP, "many:group")                                          # a setup names only a group it holds
setup(OP, "Many", 1, [decl("account.new:m%02d" % i, {"body": {"kind": "Collection"}, "rights": [{"group": GM, "kind": "change"}]}) for i in range(18)], [GM])
C.add("9 no cap: all twenty declared keys reach a new account", len(declared_accounts.entries()) == 20, len(declared_accounts.entries()))
Mp, agm = acct(9910, {"kind": "Person", "name": "mia"})
new_account.account_nodes(Mp, grant=False)
ES = declared_accounts.entries()
NM = [w.run(Mp, "SELECT core_space_key_id(%s, %s)::text", (agm, e["key"]))[0][0] for e in ES]
HOLD = {n: e["rights"][0]["group"] for n, e in zip(NM, ES)}
right = lambda n: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (HOLD[n], n))
C.add("9 sign-in makes all twenty, each with its right", len(NM) == 20 and all(node(n) == 1 and right(n) == 1 for n in NM))
declared_accounts.DECLARED[0] = None; r6 = declared_accounts.declared_pass()
C.add("9 the pass runs over twenty keys with no refusal", r6 and not r6["failed"], r6)
gone = [NM[0], NM[8], NM[19]]                                          # one in each batch of eight
for n in gone: w.run(Mp, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3 RETURNING 1", (HOLD[n], n))
declared_accounts.DECLARED[0] = None; r7 = declared_accounts.declared_pass()
C.add("9 a right that was ended is not given again, in any batch", r7 and r7["added"] == 0 and not r7["failed"] and not any(right(n) for n in gone), r7)
GN = group(OP, "many:second")
setup(OP, "More", 1, [decl("account.right:m%02d:%s" % (i, GN), {"kind": "see"}) for i in (0, 9, 17)], [GN])
declared_accounts.DECLARED[0] = None; r7 = declared_accounts.declared_pass()
NX = [w.run(Mp, "SELECT core_space_key_id(%s, %s)::text", (agm, "m%02d" % i))[0][0] for i in (0, 9, 17)]
sees = lambda n: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 2", (GN, n))
C.add("9 a right declared later is added in every batch", r7 and r7["added"] >= 3 and not r7["failed"] and all(sees(n) == 1 for n in NX), r7)

# ---- 10: a declaration that gives everyone sight opens nothing: that stays an operator's to do, and a group is never filed ------------
GO = group(OP, "open-group"); RO = [{"group": GO, "kind": "change"}]
TO = in_space(OP, GO, "scope", {"kind": "Collection", "name": "scope"})
wide = decl("account.new:open", {"body": {"kind": "Collection"}, "rights": RO + [{"group": ALL, "kind": "see"}], "in": [TP]})
try: got = "landed " + setup(OP, "Wide", 1, [wide], [GO])
except RuntimeError as e: got = str(e)
C.add("10 a setup that declares a right of everyone does not land", "which the setup does not hold" in got, got)
setup(OP, "Open", 1, [decl("account.new:team", {"body": {"kind": "Collection"}, "rights": RO, "in": [TO]})], [GO])
N.update(account(P, ["team"], GO))
w.run(P, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Group", "name": "team"}), N["team"]))
got = file_(P, P, "team", TO)
C.add("10 a record that became a group is not filed: refused as a right or rule (core_account_in gives the class of a refusal, never its text)",
      got == "refused: not allowed by the rights or the rules" and not filed(N["team"], TO), got)
su.close(); app.close()

finish("account_in", C, "a new account's node is filed in a declared collection only when that gives no holder a right the entry did not declare",
       {}, "core/sql; acts run as core_app, the stand superuser only reads")
