"""A record's present follows its history: an end and its undo, an edit by a second hand, a statement by another; only those who may change
the record set what people set on it, and only those who may see it read it. The fill makes the rows of older records while others write,
and the table then agrees with the history. LIFE_N sets how many older records the fill has to make (default 20,000)."""
import json, os, threading, time
from lib import *

w = World("core_life"); C = Checks()
A, B, E = w.person(9871, "maker"), w.person(9872, "a second hand"), w.person(9873, "a stranger")
new = lambda who, **k: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(dict(k, kind="Card")),))[0][0]
now = lambda who, n: (w.run(who, "SELECT state, pinned, checked_at IS NOT NULL, holds_until, replaced_by::text FROM core_now_of(%s)", ([n],)) or [None])[0]
row = lambda n: w.rows("SELECT state, edits, was_permission, kind FROM node_now WHERE node = %s", (n,))[0]
hands = lambda n: {str(r[0]): r[1:] for r in w.rows("SELECT by, made, edits, caused, said FROM node_hand WHERE node = %s", (n,))}
edit = lambda who, n, body: w.run(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps(body), n))

# 1 the state and the hands follow the history
P = new(A, name="plan"); w.link(A, B, P, CHANGE)
C.add("1 a new record is live, of its kind, edited never, and its maker's is the one hand", row(P) == (1, 0, False, "Card") and hands(P) == {A: (True, 0, 0, 0)}, (row(P), hands(P)))
edit(A, P, {"kind": "Card", "v": 2})
C.add("1 an edit by its maker counts on the maker's row", row(P)[1] == 1 and hands(P) == {A: (True, 1, 0, 0)}, hands(P))
edit(B, P, {"kind": "Note", "v": 3})
C.add("1 an edit by a second hand is a row of that hand, and the kind follows the body", row(P)[1:4:2] == (2, "Note") and hands(P)[B] == (False, 1, 0, 0), (row(P), hands(P)))
w.run(B, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": \"seen\"}', 'plain')", (P,))
C.add("1 a statement counts on its hand's row", hands(P)[B] == (False, 1, 0, 1), hands(P))
w.run(A, "SELECT core_end(%s, 'done')", (P,))
C.add("1 an end makes it ended", row(P)[0] == 4 and now(A, P)[0] == 4, row(P))
w.run(A, "SELECT core_unend(%s, 'needed')", (P,))
C.add("1 bringing it back makes it live", row(P)[0] == 1 and now(A, P)[0] == 1, row(P))
G = new(A, name="right"); edit(A, G, {"kind": "Grant", "v": 1}); edit(A, G, {"kind": "Card", "v": 2})
C.add("1 a record that was a permission and is edited into something else is marked so", row(G)[2], row(G))
C.add("1 both tables agree with the history", w.one("SELECT core_node_now_check() + core_node_hand_check()") == 0)

# 2 the doors ask the right to change; the answer only to who may see
Q = new(A, name="next")
C.add("2 a pin by somebody without the right to change is refused", w.act(E, "SELECT core_pin(%s, true)", (P,)).startswith("refused"))
for sql, a in (("SELECT core_pin(%s, true)", (P,)), ("SELECT core_checked(%s)", (P,)), ("SELECT core_holds_until(%s, '2030-01-01Z')", (P,))):
    w.run(B, sql, a)
C.add("2 a record is not its own replacement", w.act(A, "SELECT core_replaced_by(%s, %s)", (P, P)).startswith("refused"))
C.add("2 a replacement the caller may not see is refused", w.act(B, "SELECT core_replaced_by(%s, %s)", (P, Q)).startswith("refused"))
w.run(A, "SELECT core_replaced_by(%s, %s)", (P, Q))
got = now(A, P)
C.add("2 the answer carries what was set", got[1] is True and got[2] is True and got[3] is not None and got[4] == Q, got)
C.add("2 a replacement the reader may not see is left out of its answer", now(B, P)[4] is None, now(B, P))
C.add("2 one who may not see the record reads nothing of it", now(E, P) is None)
C.add("2 the application reads no row of the table itself", w.act(A, "SELECT 1 FROM node_now LIMIT 1").startswith("refused"))
C.add("2 nor any door it was not given", w.act(A, "SELECT core_now_row(%s)", (P,)).startswith("refused")
      and w.act(A, "SELECT 1 FROM node_hand LIMIT 1").startswith("refused"))
C.add("2 the table agrees with the history", w.one("SELECT core_node_now_check()") == 0)

# 3 the fill, racing with writers: older records with no row, made again from their history while others edit, end and state
N = int(os.environ.get("LIFE_N", "20000"))
olds = [r[0] for k in range(0, N, 1000) for r in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Card', 'i', g)::text)::text"
                                                       " FROM generate_series(%s::int, %s::int) g", (k + 1, min(N, k + 1000)))]
w.must(A, "INSERT INTO link (src, dst, kind) SELECT %s, d, 3 FROM unnest(%s::uuid[]) d", (B, olds[:2000] + olds[3000:3002]))
w.run_owner(A, "DELETE FROM node_now WHERE node <> ALL (%s::uuid[])", ([P, Q, G],))
w.run_owner(A, "DELETE FROM node_hand WHERE node <> ALL (%s::uuid[])", ([P, Q, G],))
w.run_owner(A, "DELETE FROM core_setting WHERE key = 'node_now_filled'")
w.run_owner(A, "SELECT core_now_fill_start()")
C.add("3 before the fill: the older records are missing and that is no fault", w.one("SELECT core_now_fill_left()") >= N and w.one("SELECT core_node_now_check()") == 0)
stop, faults = threading.Event(), []
def writer(who, k):
    s = w.session(who); i = k
    while not stop.is_set():
        n = olds[i % 2000]; i += 7
        try:
            s.execute(["UPDATE node SET body = '{\"kind\":\"Card\",\"w\":1}', rev = rev + 1 WHERE id = %s",
                       "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\":1}', 'plain')",
                       "SELECT core_end(%s, 'done')", "SELECT core_unend(%s, 'back')"][i % 4], (n,))
        except Exception as e: faults.append(str(e).split("\n")[0][:100])
    s.close()
ts = [threading.Thread(target=writer, args=(who, k)) for k, who in enumerate((A, B, A, B))]
for t in ts: t.start()
t0, made = time.perf_counter(), 0
while w.one("SELECT NOT core_now_filled()"):
    w.rows("SELECT * FROM core_search_drain(500, 200)")       # the drain that runs all the time carries the fill
    made = N + 3 - w.one("SELECT core_now_fill_left()")
fill_s = time.perf_counter() - t0
time.sleep(1); stop.set()
for t in ts: t.join()
C.add("3 the fill made a row for each older record, %d in %.1f s, beside four writers" % (made, fill_s), made >= N - 2000 and w.one("SELECT core_now_fill_left()") == 0, made)
C.add("3 the writers met no fault", not faults, faults[:3])
C.add("3 after the race both tables agree with the history", w.one("SELECT core_node_now_check() + core_node_hand_check()") == 0,
      w.rows("SELECT what, count(*) FROM core_node_now_diff() GROUP BY 1"))
C.add("3 what people set survived the fill", now(B, P)[1] is True)

# 4 a write in a repeatable-read transaction that began before the fill made the record's row: the row is not missed
import psycopg
for k, (what, sql) in enumerate((("a statement", "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\":2}', 'plain')"),
                                 ("an edit", "UPDATE node SET body = '{\"kind\":\"Card\",\"rr\":1}', rev = rev + 1 WHERE id = %s"))):
    X = olds[3000 + k]
    w.run_owner(A, "DELETE FROM node_now WHERE node = %s", (X,))
    w.run_owner(A, "DELETE FROM node_hand WHERE node = %s", (X,))
    w.run_owner(A, "DELETE FROM core_setting WHERE key = 'node_now_filled'")
    s = w.session(B); s.execute("BEGIN ISOLATION LEVEL REPEATABLE READ"); s.execute("SELECT count(*) FROM node_end")   # its snapshot is taken
    w.rows("SELECT * FROM core_search_drain(500, 200)")                                                              # the fill makes X's row
    try: s.execute(sql, (X,)); s.execute("COMMIT"); r = "committed"
    except psycopg.Error as e: s.execute("ROLLBACK"); r = "refused %s" % e.sqlstate
    s.close()
    C.add("4 %s in a repeatable-read transaction begun before the fill: written or asked again, never lost" % what,
          (r == "committed" or r == "refused 40001") and w.one("SELECT core_node_now_check() + core_node_hand_check()") == 0,
          (r, w.rows("SELECT what, count(*) FROM core_node_now_diff() GROUP BY 1")))
finish("life", C, "a record's present follows its history", {"fill_records": N, "fill_seconds": round(fill_s, 1)})
