"""68_keep_landing.py · security review (2) (schema step 48, core/sql/59-keep-landing.sql core_restricted). Only a kind-7 link (keeps), which
needs change on its target, keeps a node from its end. Hostile: a reader who lands a setup on a scope of its own (110, never taken back)
no longer makes that setup impossible for its creator to end."""
import json
from lib import *

w = World("core_keep_keep"); C = Checks(); J = json.dumps
OP = w.person(1, J({"kind": "Person", "name": "operator"}))
with w.su.transaction(): w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A = w.person(2, J({"kind": "Person", "name": "Ana"})); B = w.person(3, J({"kind": "Person", "name": "Ben"}))
def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)", (J(body),))[0][0])
def act(who, sql, p=None):
    try: w.run(who, sql, p); return "done"
    except psycopg.Error as e: return "%s %s" % (e.sqlstate, str(e).split("\n")[0])
S = mk(A, {"kind": "Setup", "name": "ana-s", "version": 1, "shape": "Setup/1"}); w.link(A, B, S, SEE)   # Ben only reads it
r = act(B, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (B, S))
C.add("1 Ben, a reader, lands Ana's setup on his own scope", r == "done", r)
C.add("1 the landing keeps nothing: core_restricted(S) is empty", w.one("SELECT cardinality(core_restricted(%s))", (S,)) == 0)
e = act(A, "SELECT core_end(%s, 'person')", (S,))
C.add("2 HOSTILE: Ana, its creator, still ends her setup (no 23514 from Ben's landing)", e == "done", e)
T = mk(A, {"kind": "Note"}); K = mk(A, {"kind": "Note"}); w.link(A, K, T, 7)
e = act(A, "SELECT core_end(%s, 'person')", (T,))
C.add("3 a kind-7 link still keeps its target: the end is refused (23514)", e.startswith("23514"), e)
finish("68_keep_landing", C, "review (2): only kind 7 keeps; a landing does not; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"))
