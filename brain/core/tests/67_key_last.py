"""67_key_last.py · (schema step 48, core/sql/59-keep-landing.sql core_key_find). core_key_find(key, last) reads `last`, the space
after the caller's own and its groups'. `last` is the operator's space or NULL; hostile: any other space the caller names is refused."""
import json, sys, os
from lib import *
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
import seedkeys

w = World("core_keep_keys"); C = Checks(); J = json.dumps
OP = w.person(1, J({"kind": "Person", "name": "operator"}))
with w.su.transaction(): w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
M = w.person(2, J({"kind": "Person", "name": "Mo"})); X = w.person(3, J({"kind": "Person", "name": "Xen"}))
o = w.run(OP, "SELECT id::text FROM core_node_key('keep:k', %s)", (J({"kind": "Item"}),))[0][0]
x = w.run(X, "SELECT id::text FROM core_node_key('keep:k', %s)", (J({"kind": "Item"}),))[0][0]
w.link(X, M, x, SEE)                                                            # Mo may see Xen's keyed node
w.link(OP, M, o, SEE)
def find(last):
    try: return w.run(M, "SELECT core_key_find('keep:k', %s)::text", (last,))[0][0]
    except psycopg.Error as e: return e.sqlstate
C.add("1 last = the operator: the operator's key answers", find(OP) == o, find(OP))
C.add("1 last = NULL: no space after the caller's own and its groups (NULL)", find(None) is None, find(None))
C.add("2 HOSTILE: last = another identity's space is refused (42501), though Mo may see the node it names", find(X) == "42501", find(X))
C.add("2 HOSTILE: last = Mo's own id is refused too (only the operator's)", find(M) == "42501", find(M))
C.add("3 server.py passes seedkeys.OPERATOR as last", "core_key_find(%s, %s)\", (key, seedkeys.OPERATOR)" in open(os.path.join(REPO, "core", "api", "server.py")).read())
finish("67_key_last", C, "core_key_find's last is the operator's space only; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"))
