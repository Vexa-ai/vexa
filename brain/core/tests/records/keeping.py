"""What holds a record from its end, and what a tie to an owner needs (core/sql/records/owners.sql).
  1 only a keeps link (kind 7) holds a record from its end; a landing (110) by a reader does not stop its maker ending it
  2 the refusal of an end names only the keepers the caller may see: a hidden one changes neither its words nor shows its id
  3 an owned_by tie (kind 6) needs sight of the owner; a see right the owner holds on one's own record does not let it through"""
import json, re
from lib import *

w = World("core_keeping"); C = Checks(); J = json.dumps
OP = w.person(1, J({"kind": "Person", "name": "operator"}))
with w.su.transaction(): w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A = w.person(2, J({"kind": "Person", "name": "Ana"})); B = w.person(3, J({"kind": "Person", "name": "Ben"}))
mk = lambda who, body: str(w.run(who, "SELECT core_node_new(%s)", (J(body),))[0][0])
def act(who, sql, p=None):
    try: w.run(who, sql, p); return "done"
    except psycopg.Error as e: return "%s %s" % (e.sqlstate, str(e).split("\n")[0])
end = lambda who, n: act(who, "SELECT core_end(%s, 'person')", (n,))
U = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

# 1 only keeps holds
S = mk(A, {"kind": "Setup", "name": "ana-s", "version": 1, "shape": "Setup/1"}); w.link(A, B, S, SEE)
r = act(B, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (B, S))
C.add("1 a reader lands the setup on a scope of his own", r == "done", r)
C.add("1 the landing holds nothing", w.one("SELECT cardinality(core_keepers(%s))", (S,)) == 0)
C.add("1 its maker still ends it", end(A, S) == "done")
T, K = mk(A, {"kind": "Note"}), mk(A, {"kind": "Note"}); w.link(A, K, T, 7)
C.add("1 a keeps link holds its target: the end is refused", end(A, T).startswith("23514"))

# 2 the refusal names only what the caller may see
T1, T2, T3 = (mk(A, {"kind": "Note", "n": i}) for i in (1, 2, 3))
K1, K2 = mk(A, {"kind": "Note"}), mk(A, {"kind": "Note"}); w.link(A, K1, T1, 7); w.link(A, K2, T2, 7)
for t in (T2, T3): w.link(A, B, t, CHANGE)
H2, H3 = mk(B, {"kind": "Note"}), mk(B, {"kind": "Note"}); w.link(B, H2, T2, 7); w.link(B, H3, T3, 7)
r1, r2, r3 = end(A, T1), end(A, T2), end(A, T3)
C.add("2 each end is refused", all(r.startswith("23514") for r in (r1, r2, r3)), (r1, r2, r3))
C.add("2 no hidden keeper's id reaches the caller", H2 not in r2 and H3 not in r3, (r2, r3))
C.add("2 one hidden keeper more reads as none, ids aside", U.sub("<id>", r1) == U.sub("<id>", r2), (r1, r2))
C.add("2 the keeper the caller sees is named", K1 in r1 and K2 in r2, (r1, r2))
C.add("2 held only by a hidden keeper: refused, naming none", "the ones you may see: {};" in r3, r3)

# 3 a tie to an owner needs sight of the owner
pg, own, other = mk(A, {"kind": "Page"}), mk(A, {"kind": "Company"}), mk(B, {"kind": "Company"})
w.link(A, other, pg, SEE)
tie = lambda s, d: act(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 6)", (s, d))
C.add("3 a tie to an owner the caller may not see is refused, though the owner sees her page", tie(pg, other).startswith("42501"))
C.add("3 a tie to an owner she sees lands", tie(pg, own) == "done")
w.link(B, A, other, SEE)
C.add("3 once the owner is shown to her, the tie lands", tie(pg, other) == "done")
finish("keeping", C, "only keeps holds; refusals name what is seen; owners need sight")
