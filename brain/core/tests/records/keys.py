"""records/keys.py · keys across spaces (core/sql/records/history.sql node_rec, records/keys.sql core_key_rec, records/ids.sql). A keyed create keeps its key (and its space) on the create record, only when the
key derives exactly the new id; an alias and a key found again are core records, one per (space, key) and one per node; one
function, core_key_find, says which node a key names for a caller; core_key_check (verify) counts the records that break this."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import ast, json, os, sys
import psycopg
from lib import *
from api_text import api_text

w = World("core_keys"); su = w.su; C = Checks()
run, J = w.run, json.dumps
B = w.person(9601, J({"kind": "Person", "name": "group admin"}))
M1 = w.person(9602, J({"kind": "Person", "name": "member one"}))
M2 = w.person(9603, J({"kind": "Person", "name": "member two"}))
M3 = w.person(9604, J({"kind": "Person", "name": "member three"}))
X = w.person(9605, J({"kind": "Person", "name": "outsider"}))
G = w.node(B, 9700, J({"kind": "Group", "name": "g one"}))
G2 = w.node(B, 9701, J({"kind": "Group", "name": "g two"}))
w.join(B, M1, G); w.join(B, M2, G); w.join(B, M3, G); w.join(B, M2, G2)
OP = w.one("SELECT core_operator()::text")
if OP is None:                                            # shared/checks/check's fresh database names no operator (a stand's fixture does): name one,
    OP = w.person(9607, J({"kind": "Person", "name": "operator"}))   # as access/bounded does, an identity recorded in core_operator_id
    with su.transaction(): su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))

def code(fn):
    """the SQLSTATE of the refusal fn raises, or 'done'"""
    try: fn(); return "done"
    except psycopg.Error as e: return e.sqlstate
def created(n):
    """the create record of node n (its body)"""
    return w.one("SELECT body FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'node.create'", (n,))
def key_recs(n, op):
    return w.rows("SELECT body, by::text FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = %s ORDER BY id", (n, op))
def own_key(caller, key, body="{}"):
    return tuple(run(caller, "SELECT id::text, created FROM core_node_key(%s, %s)", (key, body))[0])
def space_key(caller, space, key, body="{}"):
    return tuple(run(caller, "SELECT id::text, created FROM core_node_space_key(%s, %s, %s)", (space, key, body))[0])
def minted(caller, name):
    return str(run(caller, "SELECT core_node_new(%s)", (J({"kind": "Item", "name": name}),))[0][0])
def alias(caller, space, key, n): return run(caller, "SELECT core_key_alias(%s, %s, %s)", (space, key, n))
def find(caller, key, last=OP): return run(caller, "SELECT core_key_find(%s, %s)::text", (key, last))[0][0]
def find_in(caller, key, s, own): return run(caller, "SELECT core_key_find(%s, %s, %s)::text", (key, s, own))[0][0]
def forged(caller, kk, sql, params):
    """sql run as core_app's caller in one transaction after the caller sets core.key itself (any role can set a setting)"""
    with As(w.app, caller) as x:
        x.execute("SELECT set_config('core.key', %s, true)", (J(kk),))
        return str(x.execute(sql, params).fetchone()[0])

# 1 · an own-key create carries key; a space-key create carries key and space; a core.key set by core_app stamps nothing
k1 = own_key(M1, "own:k1")
C.add("1 an own-key create answers the key's own id", k1 == (keys.key_id(M1, "own:k1"), True), k1)
C.add("1 its create record carries the key", created(k1[0]) == {"op": "node.create", "rev": 1, "key": "own:k1"}, created(k1[0]))
s1 = space_key(M1, G, "sp:k1")
C.add("1 a space-key create answers the space key's id", s1 == (keys.space_key_id(G, "sp:k1"), True), s1)
C.add("1 its create record carries the key and the space", created(s1[0]) == {"op": "node.create", "rev": 1, "key": "sp:k1", "space": G}, created(s1[0]))
n = forged(M1, {"key": "forged:k"}, "SELECT core_node_new(%s)", (J({"kind": "Item"}),))
C.add("1 a minted create after core_app sets core.key stamps nothing", created(n) == {"op": "node.create", "rev": 1}, created(n))
n = forged(M1, {"key": "forged:k", "space": G}, "SELECT core_node_new(%s)", (J({"kind": "Item"}),))
C.add("1 ...nor with a space named in it", created(n) == {"op": "node.create", "rev": 1}, created(n))
P = fid(9606)
forged(P, {"key": "forged:k"}, "SELECT core_node_self(%s)", (J({"kind": "Person", "name": "self"}),))
C.add("1 a self create after core_app sets core.key stamps nothing", created(P) == {"op": "node.create", "rev": 1}, created(P))
with As(w.app, M1) as x:                                  # core_node_key clears core.key after its insert
    x.execute("SELECT core_node_key('own:k1b', '{}')"); n = str(x.execute("SELECT core_node_new('{}')").fetchone()[0])
C.add("1 a minted create after a keyed create in the same transaction stamps nothing", created(n) == {"op": "node.create", "rev": 1}, created(n))

# 2 · aliases: who may write one, and what a keyed create answers after it
N = minted(M1, "aliased")
C.add("2 a member with change on N aliases (G, alias:k2) to N, as core_app's caller", code(lambda: alias(M1, G, "alias:k2", N)) == "done")
C.add("2 the alias is a core record on N, by its writer", key_recs(N, "key.alias") == [({"op": "key.alias", "key": "alias:k2", "space": G}, M1)], key_recs(N, "key.alias"))
r = space_key(M2, G, "alias:k2")
C.add("2 another member's keyed create at (G, alias:k2) answers N, existing", r == (N, False), r)
C.add("2 ...and nothing sits at the key's own id", w.one("SELECT count(*) FROM node WHERE id = %s", (keys.space_key_id(G, "alias:k2"),)) == 0)
N2 = minted(M1, "second")
C.add("2 REFUSED: a second alias of the same (G, key) is 23505", code(lambda: alias(M1, G, "alias:k2", N2)) == "23505")
space_key(M1, G, "taken:k")
C.add("2 REFUSED: an alias where another node sits at the key's own id is 23505", code(lambda: alias(M1, G, "taken:k", N)) == "23505")
C.add("2 REFUSED: a non-member aliasing in G is 42501", code(lambda: alias(X, G, "alias:x", minted(X, "hers"))) == "42501")
w.link(M1, M2, N, SEE)
C.add("2 REFUSED: a member with see but not change on N is 42501", code(lambda: alias(M2, G, "alias:k3", N)) == "42501")
C.add("2 an alias in the caller's own space (space NULL) is written without a space", code(lambda: alias(M1, None, "own:al", N)) == "done"
      and key_recs(N, "key.alias")[-1] == ({"op": "key.alias", "key": "own:al"}, M1), key_recs(N, "key.alias"))
r = own_key(M1, "own:al")
C.add("2 the caller's own keyed create at that key answers N, existing", r == (N, False), r)
C.add("2 the refusals wrote no alias", w.one("SELECT count(*) FROM fact WHERE source = 'core' AND body->>'op' = 'key.alias'") == 2)

# 3 · core_key_find: own space first, then a group's, then the operator's; VX005 for two groups; a hidden node answers NULL
own_key(M1, "find:k"); GK = space_key(M1, G, "find:k")[0]
C.add("3 own space first", find(M1, "find:k") == keys.key_id(M1, "find:k"))
C.add("3 else a group's", find(M2, "find:k") == GK, find(M2, "find:k"))
OK_ = own_key(OP, "find:op")[0]; w.link(OP, M2, OK_, SEE)
C.add("3 else the operator's, seen", find(M2, "find:op") == OK_, find(M2, "find:op"))
own_key(OP, "hid:k")
C.add("3 a hidden node answers NULL, like no node", find(X, "hid:k") is None and find(X, "none:k") is None, (find(X, "hid:k"), find(X, "none:k")))
space_key(M2, G, "amb:k"); space_key(M2, G2, "amb:k")
C.add("3 two groups naming different nodes: VX005", code(lambda: find(M2, "amb:k")) == "VX005")
C.add("3 a caller in one of them only gets its group's node", find(M1, "amb:k") == keys.space_key_id(G, "amb:k"))
S = api_text("request", "records"); fns = {f.name: ast.get_source_segment(S, f) for f in ast.walk(ast.parse(S)) if isinstance(f, ast.FunctionDef)}
C.add("3 VX005 through the API is the 409 key_ambiguous (db_fail), and key_find maps it through db_fail, not 500",
      '"VX005": return Fail(409' in fns.get("db_fail", "") and 'reason="key_ambiguous"' in fns.get("db_fail", "") and "db_fail(" in fns.get("key_find", ""))
alias(OP, None, "opal:k", OK_)
C.add("3 one-space form: the caller's own space, the alias first", find_in(M1, "own:al", M1, True) == N)
C.add("3 one-space form: the operator's space, the alias first", find_in(M2, "opal:k", OP, True) == OK_, find_in(M2, "opal:k", OP, True))
C.add("3 one-space form: a group the caller is in, the alias first", find_in(M2, "alias:k2", G, False) == N)
C.add("3 one-space form: in another space an alias says nothing (only the key's own id)", find_in(X, "alias:k2", G, False) is None
      and find_in(M2, "own:al", M1, True) is None)
w.link(M1, M2, keys.key_id(M1, "find:k"), SEE)
C.add("3 one-space form: another identity's own key, seen, answers by its own id", find_in(M2, "find:k", M1, True) == keys.key_id(M1, "find:k"))

# 4 · core_key_learn keeps once the key of a node whose create record holds none
OLD = keys.key_id(M1, "old:k"); w.mk(M1, "INSERT INTO node (id, body) VALUES (%s, %s)", (OLD, J({"kind": "Item"})))
OLDS = keys.space_key_id(G, "old:s"); w.mk(M1, "INSERT INTO node (id, body) VALUES (%s, %s)", (OLDS, J({"kind": "Item"})))
C.add("4 a node inserted without a keyed create: its create record has no key", created(OLD) == {"op": "node.create", "rev": 1})
r = own_key(M1, "old:k")
C.add("4 the keyed create answers it, existing", r == (OLD, False), r)
C.add("4 core_key_learn, as core_app's caller after that answer, keeps it", run(M1, "SELECT core_key_learn('old:k', NULL)")[0][0] is True
      and key_recs(OLD, "node.key") == [({"op": "node.key", "key": "old:k"}, M1)], key_recs(OLD, "node.key"))
C.add("4 a second learn writes nothing", run(M1, "SELECT core_key_learn('old:k', NULL)")[0][0] is False and len(key_recs(OLD, "node.key")) == 1)
C.add("4 a wrong key writes nothing", run(M1, "SELECT core_key_learn('old:x', NULL)")[0][0] is False)
C.add("4 another owner's key writes nothing", run(M2, "SELECT core_key_learn('old:k', NULL)")[0][0] is False and len(key_recs(OLD, "node.key")) == 1)
C.add("4 a space key is learned with its space", run(M1, "SELECT core_key_learn('old:s', %s)", (G,))[0][0] is True
      and key_recs(OLDS, "node.key") == [({"op": "node.key", "key": "old:s", "space": G}, M1)], key_recs(OLDS, "node.key"))
C.add("4 a key already on the create record is not learned again", run(M1, "SELECT core_key_learn('own:k1', NULL)")[0][0] is False)

# 5 · after erase removes N with its facts, (G, K) falls back to the key's own id
N3 = minted(M3, "to be erased"); alias(M3, G, "gone:k", N3)
C.add("5 before erase the alias answers its writer", find(M3, "gone:k") == N3, find(M3, "gone:k"))
run(M3, "SELECT core_erase_self(%s)", ("hash-5",))
C.add("5 erase removed N3 and its alias record", w.one("SELECT count(*) FROM fact WHERE node = %s", (N3,)) == 0
      and w.one("SELECT count(*) FROM node WHERE id = %s", (N3,)) == 0)
r = space_key(M1, G, "gone:k")
C.add("5 the key falls back to its own id: a keyed create makes the node there", r == (keys.space_key_id(G, "gone:k"), True), r)

# 6 · for every keyed node here, core_node_key_of derives the node's id (the derivation computed here, by seedkeys)
keyed = [x[0] for x in w.rows("SELECT DISTINCT node::text FROM fact WHERE source = 'core' AND ((body->>'op' = 'node.create' AND body ? 'key') OR body->>'op' = 'node.key')")]
def derive(n):
    k, sp, own = su.execute("SELECT key, space::text, own::text FROM core_node_key_of(%s)", (n,)).fetchone()
    return keys.space_key_id(sp, k) if sp else keys.key_id(own, k)
bad = [n for n in keyed if derive(n) != n]
C.add("6 every keyed node's key derives its id", len(keyed) >= 10 and not bad, (len(keyed), bad))

# 7 · core_key_check: 0 here, 1 after the owner plants a key record that does not derive its node's id
C.add("7 core_key_check is 0", w.one("SELECT core_key_check()") == 0, w.one("SELECT core_key_check()"))
with su.transaction(force_rollback=True):
    su.execute("SELECT set_config('core.caller', %s, true)", (M1,)); su.execute("SET LOCAL ROLE core_rec")   # source core: core_rec only
    su.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'core')", (N2, J({"op": "node.key", "key": "wrong:k"})))
    su.execute("RESET ROLE"); planted = su.execute("SELECT core_key_check()").fetchone()[0]
C.add("7 a planted key record that does not derive its node's id counts 1", planted == 1, planted)
C.add("7 ...and the plant is rolled back", w.one("SELECT core_key_check()") == 0)

# 8 · a dry run keeps no node.key; core_key_id runs as core_app (bootstrap); core_app reaches no internal
LATE = keys.key_id(M1, "late:k"); w.mk(M1, "INSERT INTO node (id, body) VALUES (%s, %s)", (LATE, J({"kind": "Item"})))
x = app_conn(w.db)
with x.transaction(force_rollback=True):                 # what write() does with a dry run: the whole transaction rolls back
    x.execute("SELECT set_config('core.caller', %s, true)", (M1,)); inside = x.execute("SELECT core_key_learn('late:k', NULL)").fetchone()[0]
x.close()
C.add("8 a learn in a transaction rolled back keeps nothing", inside is True and key_recs(LATE, "node.key") == [], key_recs(LATE, "node.key"))
C.add("8 write() learns a key only when the write is not a dry run", "if e.learn and not dry: records_keys.learn_key(" in fns.get("_write", ""))
C.add("8 core_key_id as core_app answers the caller's key id (first-operator.sql's call)", run(M1, "SELECT core_key_id('boot:k')::text")[0][0] == keys.key_id(M1, "boot:k"))
C.add("8 REFUSED: core_app may not run core_key_id_of", code(lambda: run(M1, "SELECT core_key_id_of(%s, 'x')", (M1,))) == "42501")
C.add("8 REFUSED: core_app may not run core_key_rec", code(lambda: run(M1, "SELECT core_key_rec(%s, 'node.key', 'x', NULL)", (N2,))) == "42501")
C.add("8 REFUSED: core_app may not run core_key_at", code(lambda: run(M1, "SELECT core_key_at(%s, 'x', true)", (M1,))) == "42501")

# 9 · every key record has its row in node_key; an erase leaves none; a fill that runs beside writes and an erase ends with nothing to repair
import threading
C.add("9 an erase leaves no row of what it took", w.one("SELECT count(*) FROM node_key WHERE node = %s", (N3,)) == 0)
C.add("9 core_node_key_check is 0", w.one("SELECT core_node_key_check()") == 0, w.rows("SELECT * FROM core_node_key_diff() LIMIT 5"))
su.execute("DELETE FROM node_key"); su.execute("DELETE FROM core_setting WHERE key = 'node_key_filled'")   # as a brain older than the table
C.add("9 before the fill, a name made before is still found, own and shared", find(M2, "alias:k2") == N and find_in(M1, "own:al", M1, True) == N
      and run(M1, "SELECT core_key_learn('old:k', NULL)")[0][0] is False)
R = w.person(9608, J({"kind": "Person", "name": "leaves during the fill"}))
RK = own_key(R, "race:own")[0]; alias(R, None, "race:al", minted(R, "aliased"))
su.execute("SELECT core_names_fill_start()")
def fill():
    c = connect(w.db)
    while not c.execute("SELECT core_names_filled()").fetchone()[0]: c.execute("SELECT core_names_fill_more(1)")
    c.close()
t = threading.Thread(target=fill); t.start()
made = [own_key(M1, "race:%d" % i)[0] for i in range(30)]
run(R, "SELECT core_erase_self(%s)", ("hash-9",))
t.join()
C.add("9 the fill ends and nothing is left to repair", w.one("SELECT core_node_key_check()") == 0, w.rows("SELECT * FROM core_node_key_diff() LIMIT 5"))
C.add("9 a name made during the fill is found", all(find(M1, "race:%d" % i) == made[i] for i in range(30)))
C.add("9 no row is left of what the erase took", w.one("SELECT count(*) FROM node_key WHERE by = %s OR space = %s OR node = %s", (R, R, RK)) == 0)
C.add("9 REFUSED: core_app may not read node_key", code(lambda: run(M1, "SELECT count(*) FROM node_key")) == "42501")

finish("keys", C, "keys across spaces; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "plain SQL by core_app with the caller in core.caller; the stand's superuser reads records and runs the owner-only reads for comparison only")
