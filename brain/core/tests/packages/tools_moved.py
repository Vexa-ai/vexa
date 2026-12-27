"""core_tools_moved (core/sql/packages/tools.sql): whether a closed window of the stream could have changed anyone's
MCP tool list. Each act below runs alone in its own window (the stream's hi before and after, as the change listener reads it), and
the function must say yes for every act that can change a tool list (core/api/mcp.py DECLARED, core_landed_tools) and no for the
everyday writes that cannot (a plain node, a fact, a grant on a leaf node, filing a leaf in a plain node). Then the cost: a window of
2,000 everyday writes is answered from the window's facts alone, and one of many grants beside many tools goes through the tools once,
not once for each grant. Then the same while no record has a head yet: every act that can change
a tool list still says yes, and a window of edits does not look through the Tools and Setups once for each edit."""
import json, time
from lib import *

su, app = fresh_db("core_tools_moved"); w = World("core_tools_moved", su, app); C = Checks()
A = w.person(9701, "owner"); B = w.person(9702, "member")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]
G = mk(A, {"kind": "Group"})
SPACE = mk(A, {"kind": "Card", "t": "a plain container"}); LEAF = mk(A, {"kind": "Card", "t": "leaf"})
SETUP = mk(A, {"kind": "Setup", "name": "s", "version": 1}); COL = mk(A, {"kind": "Collection"})

def hi():
    return w.run(None, "SELECT hi::text FROM core_stream_changes(NULL, 1)")[0][0]

def window(act):
    """run act(); -> core_tools_moved over exactly its window"""
    time.sleep(0.05); lo = hi(); act(); time.sleep(0.05); h = hi()
    return w.run(None, "SELECT core_tools_moved(%s::numeric, %s::numeric)", (lo, h))[0][0]

edit = lambda who, n, body: w.must(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps(body), n))
fact = lambda who, n: w.must(who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'plain')", (n, json.dumps({"kind": "note"})))
ids = {}
NO = [
    ("a plain node is created", lambda: ids.setdefault("p", mk(A, {"kind": "Card", "t": "p"}))),
    ("a plain fact on a node", lambda: fact(A, LEAF)),
    ("a plain node is edited", lambda: edit(A, LEAF, {"kind": "Card", "t": "leaf 2"})),
    ("a see grant on a leaf node", lambda: w.link(A, G, LEAF, SEE)),
    ("a leaf is filed in a plain node", lambda: w.link(A, LEAF, SPACE, IN)),
    ("a see grant on a plain container with no tool inside", lambda: w.link(A, B, SPACE, SEE)),
    ("a leaf is filed in a Collection", lambda: w.link(A, LEAF, COL, IN)),
    ("a see grant on a Collection with no Tool in it", lambda: w.link(A, G, COL, SEE)),
]
YES = [
    ("a Tool node is created (its creator's change grant names a Tool: one rebuild, rare)", lambda: ids.setdefault("t", mk(A, {"kind": "Tool", "name": "t1", "calls": []}))),
    ("a Tool is filed in a Setup", lambda: w.link(A, ids["t"], SETUP, IN)),
    ("a Tool is edited", lambda: edit(A, ids["t"], {"kind": "Tool", "name": "t1", "description": "d", "calls": []})),
    ("a Setup is filed in a Collection", lambda: w.link(A, SETUP, COL, IN)),
    ("a see grant on a Setup", lambda: w.link(A, B, SETUP, SEE)),
    ("a see grant on a Setup with no Tool in it (initialize's instructions read it)", lambda: w.link(A, G, ids.setdefault("s2", mk(A, {"kind": "Setup", "name": "s2", "version": 1})), SEE)),
    ("a Setup holding a Tool is filed in a plain node", lambda: w.link(A, SETUP, SPACE, IN)),
    ("a change grant on a plain node a Tool is in, two deep", lambda: w.link(A, G, SPACE, CHANGE)),
    ("a membership", lambda: w.join(A, B, G)),
    ("a landing (kind 110)", lambda: w.link(A, G, SETUP, 110)),
    ("a node edited into a Tool", lambda: edit(A, ids["p"], {"kind": "Tool", "name": "t2", "calls": []})),
    ("a Tool edited into something else", lambda: edit(A, ids["p"], {"kind": "Card", "t": "p again"})),
    ("a Tool's `in` link ended", lambda: w.unlink(A, ids["t"], SETUP, IN)),
]
for what, act in NO:
    r = window(act); C.add("no: " + what, r is False, r)
for what, act in YES:
    r = window(act); C.add("yes: " + what, r is True, r)
r = window(lambda: w.link(A, G, SPACE, SEE))       # SPACE now holds SETUP which held the Tool; the Tool is no longer in SETUP
C.add("a see grant on a container holding a Setup (no Tool left in it): yes, initialize's instructions read the Setup", r is True, r)
BIG = mk(A, {"kind": "Collection", "name": "big"})
items = [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Card', 'i', g)::text)::text FROM generate_series(1, 5000) g")]
w.run(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 5 FROM unnest(%s::text[]) x", (BIG, items))
su.execute("ANALYZE")
lo = hi(); w.link(A, G, BIG, SEE); time.sleep(0.05); h = hi()
t0 = time.monotonic(); r = w.run(None, "SELECT core_tools_moved(%s::numeric, %s::numeric)", (lo, h))[0][0]; msb = (time.monotonic() - t0) * 1000
C.add("a grant on a 5,000-item Collection with no Tool: no, in under 50 ms (asked from the Tool side)", r is False and msb < 50, "%.1f ms" % msb)
C.add("an empty or unnamed window: no", w.run(None, "SELECT core_tools_moved(NULL, NULL)")[0][0] is False)
C.add("PUBLIC may not execute it (granted to core_app only)",
      w.one("SELECT has_function_privilege('public', 'core_tools_moved(numeric,numeric)', 'EXECUTE')") is False)

# cost: 2,000 everyday writes (a node and a fact each) in one window, answered from that window's facts
lo = hi()
for i in range(1000):
    n = mk(A, {"kind": "Card", "i": i}); fact(A, n)
h = hi(); su.execute("ANALYZE")
t0 = time.monotonic(); r = w.run(None, "SELECT core_tools_moved(%s::numeric, %s::numeric)", (lo, h))[0][0]; ms = (time.monotonic() - t0) * 1000
C.add("a window of 2,000 everyday writes: no, in under 100 ms", r is False and ms < 100, "%.1f ms" % ms)
t0 = time.monotonic(); w.run(None, "SELECT core_tools_moved(%s::numeric, %s::numeric)", (h, hi())); ms0 = (time.monotonic() - t0) * 1000
C.add("an idle window costs next to nothing (under 10 ms)", ms0 < 10, "%.2f ms" % ms0)
# many grants in one window, on containers that hold something, beside many tools: what a tool is in is looked up once for the window
GRANTS, TOOLS = 300, 500
boxes = [mk(A, {"kind": "Card", "t": "box %d" % i}) for i in range(GRANTS)]
w.run(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, y::uuid, 5 FROM unnest(%s::text[], %s::text[]) u(x, y)", (items[:GRANTS], boxes))
many = [mk(A, {"kind": "Tool", "name": "many %d" % i, "calls": []}) for i in range(TOOLS)]
SHELF, ROOM = mk(A, {"kind": "Card", "t": "shelf"}), mk(A, {"kind": "Card", "t": "room"})
w.run(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 5 FROM unnest(%s::text[]) x", (SHELF, many))
w.link(A, SHELF, ROOM, IN); su.execute("ANALYZE")
rows = """SELECT sum(coalesce(seq_scan, 0) + coalesce(idx_scan, 0) + coalesce(seq_tup_read, 0) + coalesce(idx_tup_fetch, 0))
            FROM pg_stat_xact_user_tables WHERE relname IN ('node', 'closure')"""
def grants(on):
    """a see grant on each of `on`, all in one window -> (the answer, the look-ups in node and closure and the rows they gave)"""
    time.sleep(0.05); lo = hi(); w.run(A, "INSERT INTO link (src, dst, kind) SELECT %s, x::uuid, 2 FROM unnest(%s::text[]) x", (G, on)); time.sleep(0.05); h = hi()
    with su.transaction():
        n0 = su.execute(rows).fetchone()[0] or 0
        r = su.execute("SELECT core_tools_moved(%s::numeric, %s::numeric)", (lo, h)).fetchone()[0]
        return r, int((su.execute(rows).fetchone()[0] or 0) - n0)
r, n = grants(boxes[1:])
C.add("%d grants beside %d tools, none on what holds one: no, and the tools are gone through once, not once for each grant" % (GRANTS - 1, TOOLS),
      r is False and n < GRANTS * TOOLS / 2, (r, n))
r, n = grants([boxes[0], ROOM])
C.add("a grant on what holds a tool, two deep, beside one on what holds none: yes", r is True, r)

# while the heads are missing (a database whose older records have none, until the fill has made them)
def unheaded(act):
    """window(act), with no record's head there when the function is asked"""
    time.sleep(0.05); lo = hi(); act(); time.sleep(0.05); h = hi(); su.execute("DELETE FROM node_head")
    return w.run(None, "SELECT core_tools_moved(%s::numeric, %s::numeric)", (lo, h))[0][0]

su.execute("DELETE FROM core_setting WHERE key = 'node_head_filled'")
new = lambda kind, **more: mk(A, {"kind": kind, "name": "older", **more})
T, S, K, G2 = new("Tool", calls=[]), new("Setup", version=1), new("Collection"), mk(A, {"kind": "Group"})
BOX, CARD, CARD2, EMPTY = (new("Card") for _ in range(4))
again = {T: {"calls": []}, S: {"version": 1}, K: {}}
LATER = [("a %s is edited" % k, lambda n=n, k=k: edit(A, n, {"kind": k, "name": "older 2", **again[n]})) for n, k in ((T, "Tool"), (S, "Setup"), (K, "Collection"))]
LATER += [("a %s is ended" % k, lambda n=n: w.run(A, "SELECT core_end(%s, 'person')", (n,))) for n, k in ((T, "Tool"), (S, "Setup"), (K, "Collection"))]
LATER += [("a %s is brought back" % k, lambda n=n: w.run(A, "SELECT core_unend(%s, 'person')", (n,))) for n, k in ((T, "Tool"), (S, "Setup"), (K, "Collection"))]
LATER += [
    ("a membership", lambda: w.join(A, B, G2)), ("a landing", lambda: w.link(A, G2, S, 110)),
    ("a Tool is filed in a Setup", lambda: w.link(A, T, S, IN)), ("a Setup that holds a Tool is filed", lambda: w.link(A, S, BOX, IN)),
    ("what holds a Tool, two deep, is filed", lambda: w.link(A, BOX, K, IN)),
    ("a see grant on a Tool", lambda: w.link(A, B, T, SEE)), ("a change grant on a Setup", lambda: w.link(A, G2, S, CHANGE)),
    ("a see grant on what holds a Tool, two deep", lambda: w.link(A, G2, BOX, SEE)),
    ("that grant is taken back", lambda: w.unlink(A, G2, BOX, SEE)), ("a Tool leaves its Setup", lambda: w.unlink(A, T, S, IN)),
    ("a plain node is edited into a Tool", lambda: edit(A, CARD, {"kind": "Tool", "name": "was a card", "calls": []})),
    ("that Tool is edited into a plain node", lambda: edit(A, CARD, {"kind": "Card", "name": "a card again"})),
]
for what, act in LATER:
    r = unheaded(act); C.add("no heads yet, yes: " + what, r is True, r)
for what, act in (("a plain node is edited", lambda: edit(A, CARD2, {"kind": "Card", "name": "older 2"})),
                  ("a leaf is filed in a plain node", lambda: w.link(A, CARD2, EMPTY, IN)), ("a see grant on a plain container", lambda: w.link(A, B, EMPTY, SEE))):
    r = unheaded(act); C.add("no heads yet, no: " + what, r is False, r)
lo = hi()
for i in range(100): edit(A, CARD2, {"kind": "Card", "name": "edit %d" % i})
time.sleep(0.05); h = hi(); su.execute("DELETE FROM node_head")
reads = "SELECT seq_scan + idx_scan FROM pg_stat_xact_user_tables WHERE relname = 'node_head'"
with su.transaction():
    n0 = su.execute(reads).fetchone()[0] or 0
    r = su.execute("SELECT core_tools_moved(%s::numeric, %s::numeric)", (lo, h)).fetchone()[0]
    n = (su.execute(reads).fetchone()[0] or 0) - n0
C.add("no heads yet: a window of 100 edits says no and does not look through the Tools and Setups for each", r is False and n < 20, (r, n))
su.close(); app.close()
finish("tools_moved", C, "tool changes: core_tools_moved says yes for every act that can change a tool list and no for everyday writes; 2,000 writes in %.1f ms, idle %.2f ms" % (ms, ms0),
       {"window_ms": round(ms, 2), "idle_ms": round(ms0, 2)}, "core/sql; acts run as core_app, the stand superuser only reads")
