"""an earlier body, read on purpose (core/sql/records/history.sql): core_span and core_undo, and core_body_at over both shapes of edit
record it reads: with prev, the whole body before (what the database writes), and with span {at, cut, old} and the old body's sha256 hash.
1. Span round trip: 1,000 random edits on JSON and plain bodies (multibyte and astral characters, empty and equal bodies, heads and tails
   that overlap): core_undo(n, {span: core_span(o, n)}) is o, byte for byte.
2. Records with prev: a node edited 7 times answers all 8 revisions byte for byte; revision 8 is the current body; each h is hashlib's.
3. A mixed chain: 5 records with prev, then 5 with span and hash (written as core_rec by the test): all 10 earlier
   bodies come back.
4. A record that keeps no text: revisions below it answer b NULL, h is the hash of the record that left r; an old record below it still
   answers its prev.
5. A span whose hash fails: b NULL, never a body.
6. A record deleted as the owner: below the gap b NULL, h NULL when the record that left r is gone; an old record r + 1 with prev answers.
7. Audience: a stranger and a see-only reader get no answer; a change holder gets the body, directly, through a group and through a
   collection's change grant; r 0, r above the current and r NULL get no answer."""
import hashlib, json, random
from lib import *

su, app = fresh_db("core_history"); w = World("core_history", su, app); C = Checks(); r = random.Random(41)
H = lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest()
A = w.person(9401, "owner"); S = w.person(9402, "stranger"); R = w.person(9403, "reader"); G1 = w.person(9404, "group member"); K = w.person(9405, "collection holder")
mk = lambda body: w.run(A, "SELECT core_node_new(%s)::text", (body,))[0][0]
def edit(n, body): w.run(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (body, n))
def at(who, n, rv): return w.run(who, "SELECT b, h FROM core_body_at(%s, %s)", (n, rv))
REC_TRIG = [t for (t,) in su.execute("SELECT tgname FROM pg_trigger WHERE tgrelid = 'node'::regclass AND tgfoid = 'node_rec'::regproc")]
def quiet_edit(n, old, new, rec):
    """an edit whose record the test writes itself, as core_rec (the span shape, or none, or a broken one)"""
    for t in REC_TRIG: su.execute("ALTER TABLE node DISABLE TRIGGER %s" % t)
    try: edit(n, new)
    finally:
        for t in REC_TRIG: su.execute("ALTER TABLE node ENABLE TRIGGER %s" % t)
    if rec is not None:
        with su.transaction():
            su.execute("SELECT set_config('core.caller', %s, true)", (A,)); su.execute("SET LOCAL ROLE core_rec"); su.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'core')", (n, json.dumps(rec)))
def span(o, n): return dict(zip(("at", "cut", "old"), su.execute("SELECT * FROM core_span(%s, %s)", (o, n)).fetchone()))

# 1. span round trip
ALPHA = ["a", "b", " ", "é", "\u0436", "中", "😀", "𝄞", "{", "}", "\"", ":"]
def text(): return "".join(r.choice(ALPHA) for _ in range(r.randint(0, 40)))
def change(o):
    x = r.random()
    if x < 0.1: return o
    if x < 0.2: return ""
    if x < 0.3: return o + o
    i = r.randint(0, len(o)); j = r.randint(i, len(o)); return o[:i] + text() + o[j:]
bad = 0
for _ in range(1000):
    o = r.choice([text(), json.dumps({"kind": "Item", "t": text()}, ensure_ascii=False), "aaaa" * r.randint(0, 5)]); n = change(o)
    got = su.execute("SELECT core_undo(%s, jsonb_build_object('span', to_jsonb(s))) FROM core_span(%s, %s) s", (n, o, n)).fetchone()[0]
    bad += got != o
C.add("1. span round trip: 1,000 random edits (multibyte, astral, empty, equal, overlapping head and tail): core_undo gives the old body back", bad == 0, "%d wrong" % bad)

# 2. records with prev
bodies = [json.dumps({"kind": "Item", "v": 0, "t": "é😀"}, ensure_ascii=False)]
n2 = mk(bodies[0])
for i in range(1, 8):
    bodies.append(json.dumps({"kind": "Item", "v": i, "t": "é😀" * i}, ensure_ascii=False) if i % 2 else "plain text %d 中" % i); edit(n2, bodies[-1])
got = [at(A, n2, v)[0] for v in range(1, 9)]
C.add("2. records with prev: 8 revisions byte for byte, revision 8 the current body, each h hashlib's",
      [g[0] for g in got] == bodies and all(g[1] == H(b) for g, b in zip(got, bodies)))

# 3. a mixed chain: 5 records with prev, then 5 in the span shape
b3 = [json.dumps({"kind": "Item", "t": "start"})]; n3 = mk(b3[0])
for i in range(5): b3.append(change(b3[-1]) + str(i)); edit(n3, b3[-1])
for i in range(5):
    new = change(b3[-1]) + "x%d" % i; quiet_edit(n3, b3[-1], new, {"op": "node.edit", "rev": len(b3) + 1, "span": span(b3[-1], new), "hash": H(b3[-1])}); b3.append(new)
C.add("3. a mixed chain (5 records with prev, then 5 with span and hash): all 10 earlier bodies come back", [at(A, n3, v)[0][0] for v in range(1, 12)] == b3)

# 4. a record that keeps no text
b4 = ["one"]; n4 = mk("one")
for s in ("two", "three"): edit(n4, s); b4.append(s)                             # revs 2, 3 with prev
quiet_edit(n4, "three", "four", {"op": "node.edit", "rev": 4, "hash": H("three")}); b4.append("four")   # rev 4 keeps no text
edit(n4, "five"); b4.append("five")                                               # rev 5 with prev
C.add("4. a record that keeps no text: the revision it left answers b NULL with its hash; a prev record below it still answers",
      at(A, n4, 3) == [(None, H("three"))] and at(A, n4, 2) == [("two", H("two"))] and at(A, n4, 1) == [("one", H("one"))] and at(A, n4, 4) == [("four", H("four"))])

# 5. a span whose hash fails
n5 = mk("abc"); quiet_edit(n5, "abc", "abXc", {"op": "node.edit", "rev": 2, "span": span("abc", "abXc"), "hash": H("not it")})
C.add("5. a span whose hash fails: b NULL, never a body", at(A, n5, 1) == [(None, H("not it"))])

# 6. a record deleted as the owner
n6 = mk("r1")
for s in ("r2", "r3", "r4"): edit(n6, s)
su.execute("ALTER TABLE fact DISABLE TRIGGER fact_no_change")
su.execute("DELETE FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'node.edit' AND body->>'rev' = '3'", (n6,))
su.execute("ALTER TABLE fact ENABLE TRIGGER fact_no_change")
C.add("6. a record deleted: the revision it left answers b NULL, h NULL; an older record with prev still answers",
      at(A, n6, 2) == [(None, None)] and at(A, n6, 1) == [("r1", H("r1"))] and at(A, n6, 3) == [("r3", H("r3"))])

# 7. audience
grp = mk(json.dumps({"kind": "Group"})); w.join(A, G1, grp); col = mk(json.dumps({"kind": "Collection"}))
w.link(A, R, n2, SEE); w.link(A, grp, n2, CHANGE); w.link(A, n2, col, IN); w.link(A, K, col, CHANGE)
direct = mk("d1"); edit(direct, "d2"); w.link(A, S, direct, CHANGE)
C.add("7. audience: a stranger and a see-only reader get no answer", at(S, n2, 1) == [] and at(R, n2, 1) == [])
C.add("...a change holder gets the body: directly, through a group, through a collection's change grant",
      at(S, direct, 1) == [("d1", H("d1"))] and at(G1, n2, 1)[0][0] == bodies[0] and at(K, n2, 1)[0][0] == bodies[0])
C.add("...r 0, r above the current and r NULL get no answer", at(A, n2, 0) == [] and at(A, n2, 9) == [] and at(A, n2, None) == [])
C.add("...core_app may run it, PUBLIC may not; core_span is core_rec's only",
      w.one("SELECT has_function_privilege('core_app', 'core_body_at(uuid, int)', 'execute')") and not w.one("SELECT has_function_privilege('public', 'core_body_at(uuid, int)', 'execute')")
      and not w.one("SELECT has_function_privilege('core_app', 'core_span(text, text)', 'execute')"))
su.close(); app.close()
finish("earlier_body", C, "earlier bodies: 1,000 span round trips exact; chains of prev records, mixed and broken chains answer the body or no text, never a wrong one; only change holders read them",
       {"span_round_trips": 1000, "span_wrong": bad}, "core/sql; span-shaped records written as core_rec by the test with the record trigger off; a record deleted as the stand's superuser")
