"""When the laws of a link give no answer, nothing passes (core/sql/access/decision.sql core_decide, guard.sql link_rights). Here
core_laws is replaced, in this test's own base, by one that answers NULL; a link is then refused both ways a write reaches the laws: a
session's write (core_decide) and a write under the core's own sweep mark (link_rights asks core_laws itself)."""
import json
import psycopg
from lib import *

w = World("core_laws_give_no_answer"); su = w.su; C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
P, Q = w.person(2, json.dumps({"kind": "Person"})), w.person(3, json.dumps({"kind": "Person"}))
N, M = (w.run(P, "SELECT core_node_new('{\"kind\":\"Note\"}')::text")[0][0] for _ in range(2))
C.add("before: the owner gives a right", w.act(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (Q, N)) == "done")
su.execute("""CREATE OR REPLACE FUNCTION public.core_laws(op text, l public.link) RETURNS public.core_answer LANGUAGE plpgsql
              AS $$ BEGIN RETURN (NULL, NULL, false)::public.core_answer; END $$""")
r1 = w.act(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (Q, M))
C.add("a session's write is refused when the laws give no answer", r1.startswith("refused") and "the laws gave no answer" in r1, r1)
def swept():
    try:
        with su.transaction(force_rollback=True):
            su.execute("SELECT set_config('core.caller', %s, true)", (P,)); su.execute("SELECT core_sweep_begin()")
            su.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (Q, M)); return "done"
    except psycopg.Error as e: return "refused " + (e.sqlstate or "") + " " + e.diag.message_primary
r2 = swept()
C.add("a write under the sweep mark is refused too", r2.startswith("refused 42501") and "the laws gave no answer" in r2, r2)
finish("laws_give_no_answer", C, "when the laws give no answer, nothing passes")
