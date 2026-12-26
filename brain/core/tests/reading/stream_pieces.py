"""The change stream read in pieces of one transaction (core/sql/reading/changes.sql, core_stream_cut and core_stream_part) gives each caller
exactly what core_stream gives for that transaction whole.
  1 one transaction of mixed facts: on records a caller sees, may change, or cannot see; of a person, of the core (change only), confirmed,
    a worker's run, and lapses whose holder may read them. For each caller, node filter and size of piece, the pieces put together are
    core_stream's answer, in its order;
  2 a cut reads the index alone, and its last piece ends with NULL;
  3 a transaction that has not ended for every reader is refused (22023), and without a caller nothing is answered;
  4 the API's login may call both."""
import json
from lib import *

w = World("core_stream_pieces"); C = Checks(); J = json.dumps
A = w.person(9801, J({"kind": "Person", "name": "owner"})); B = w.person(9802, J({"kind": "Person", "name": "reader"}))
X = w.person(9803, J({"kind": "Person", "name": "outsider"})); M = w.person(9804, J({"kind": "Person", "name": "member"}))
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
G = new(A, {"kind": "Group", "name": "team"}); w.join(A, M, G)
SEEN = new(A, {"kind": "Note", "name": "seen"}); w.link(A, B, SEEN, SEE); w.link(A, G, SEEN, SEE)
CHANGED = new(A, {"kind": "Note", "name": "changed"}); w.link(A, B, CHANGED, CHANGE)
HIDDEN = new(A, {"kind": "Note", "name": "hidden"})

kinds = [({"kind": "note", "text": "t"}, "person"), ({"op": "node.edit", "prev": "{}"}, "core"), ({"ok": True}, "confirm"),
         ({"kind": "run", "n": 1}, "worker"), ({"kind": "other"}, "worker")]
with w.su.transaction():
    w.su.execute("SET LOCAL session_replication_role = replica")
    i = 0
    for n in range(40):
        for node in (SEEN, CHANGED, HIDDEN):
            body, src = kinds[i % len(kinds)]; i += 1
            w.su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, %s, %s)", (node, J(dict(body, i=i)), src, A))
        for side, node in (("src", G), ("src", HIDDEN), ("dst", SEEN)):       # lapses: a holder may read its own half
            w.su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, 'core', %s)",
                         (node, J({"op": "link.until", "lapsed": True, "side": side, "kind": 2, "until": "2000-01-01T00:00:00Z", "i": n}), A))
    tx = w.su.execute("SELECT pg_current_xact_id()::text").fetchone()[0]
total = w.one("SELECT count(*) FROM fact WHERE tx = %s::xid8", (tx,))
lo, hi = int(tx), int(tx) + 1
WHOLE = "SELECT id, node::text, body, source, by::text, at FROM core_stream(%s::numeric, %s::numeric, now(), 0, %s::uuid[], 1000)"
CUT = "SELECT core_stream_cut(%s::numeric, %s, %s)"
PART = "SELECT id, node::text, body, source, by::text, at FROM core_stream_part(%s::numeric, %s, %s, %s::uuid[], %s)"

bad, pieces, compared, seen_some, hidden_some = [], 0, 0, set(), set()
for who in (A, B, X, M):
    for nodes in (None, [SEEN, HIDDEN], [CHANGED]):
        whole = w.run(who, WHOLE, (lo, hi, nodes))
        for lim in (1, 7, 50, 1000):
            got, after = [], 0
            while True:
                upto = w.run(who, CUT, (lo, after, lim))[0][0]
                part = w.run(who, PART, (lo, after, upto if upto is not None else 2 ** 62, nodes, lim))
                got += part; pieces += 1
                if upto is None: break
                after = upto
            compared += 1
            if got != whole: bad.append((who[-4:], nodes is not None, lim, len(got), len(whole)))
        (seen_some if whole else hidden_some).add(who)
C.add("1 every caller, node filter and piece size: the pieces put together are core_stream's answer (%d reads of %d facts in %d pieces)"
      % (compared, total, pieces), not bad and total == 240, bad[:4])
C.add("1 ...and the answers differ by caller: some see facts, the outsider sees none", X in hidden_some and A in seen_some and B in seen_some,
      (len(seen_some), len(hidden_some)))
lapses = [r for r in w.run(M, WHOLE, (lo, hi, None)) if r[2].get("lapsed")]
C.add("1 ...and a member reads the lapses of its group's half, and no other", lapses and all(r[1] == G for r in lapses), len(lapses))

ids = [r[0] for r in w.rows("SELECT id FROM fact WHERE tx = %s::xid8 ORDER BY id", (tx,))]
C.add("2 a cut is the lim-th fact id after `after`, and NULL when fewer are left",
      w.run(B, CUT, (lo, 0, 1))[0][0] == ids[0] and w.run(B, CUT, (lo, ids[0], 10))[0][0] == ids[10]
      and w.run(B, CUT, (lo, ids[-2], 2))[0][0] is None and w.run(B, CUT, (lo, ids[-2], 1))[0][0] == ids[-1])
with As(w.app, B) as c:
    plan = "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS) " + CUT, (lo, 0, 100)).fetchall())
C.add("2 a cut of 100 facts reads under 30 buffers", (lambda m: m and int(m.group(1)) < 30)(__import__("re").search(r"shared hit=(\d+)", plan)), plan[-300:])

other = app_conn("core_stream_pieces")                  # a transaction that stays open while the cut is asked
with As(other, B) as c:
    running = c.execute("SELECT pg_current_xact_id()::text").fetchone()[0]
    C.add("3 a transaction still running is refused", w.act(B, CUT, (int(running), 0, 10)).startswith("refused")
          and w.act(B, PART, (int(running), 0, 10, None, 10)).startswith("refused"))
other.close()
C.add("3 a transaction not yet begun is refused", w.act(B, CUT, (10 ** 15, 0, 10)).startswith("refused"))
C.add("3 without a caller: no cut and no facts", w.run(None, CUT, (lo, 0, 1))[0][0] is None and w.run(None, PART, (lo, 0, 2 ** 62, None, 100)) == [])
C.add("4 core_app may call both", w.one("SELECT has_function_privilege('core_app', 'core_stream_cut(numeric,bigint,int)', 'EXECUTE')")
      and w.one("SELECT has_function_privilege('core_app', 'core_stream_part(numeric,bigint,bigint,uuid[],int)', 'EXECUTE')"))
w.su.close(); w.app.close()
finish("stream_pieces", C, "a transaction read in pieces gives each caller what the stream gives for it whole", {"facts": total, "pieces": pieces})
