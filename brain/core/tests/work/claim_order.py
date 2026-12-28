"""core_claim (core/sql/work/queue.sql) takes the open items of a queue in two classes, then
by seq, walking the index queue_open_claim. The class is the item's PARSED top-level trigger: every/... (the worker's schedule slot
items) is the second class, anything else the first.
  1 a queue holding schedule items first and event items after them: every event item is claimed before any schedule item; within a
    class the order is seq;
  2 the class is parsed, not matched as text: an event whose input nests "trigger":"every/..." is an event; a schedule body written
    with spaces ("trigger": "every/...") is a schedule; a body that is no JSON, or has no trigger, is an event; none is refused;
  3 open rows that were never classed (sched false, seq NULL) are classed by their rebuild (core_queue_open_rebuild), then ordered;
  4 leases: a leased item is not claimed again while its lease lives; once every item is done claim answers none;
  5 the walk is the index's order: the claim's loop query plans with no Sort over queue_open.
Acts run as core_app with core.caller set (as brain-api sets it)."""
import json
from lib import *

C = Checks(); J = lambda d: json.dumps(d, separators=(",", ":"))   # brain-api's body_text
DB = "core_claim_order"
w = World(DB)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
OWN = w.person(2, "owner")


def queue(): return w.run(OWN, "SELECT core_node_new(%s)::text", (J({"kind": "Queue"}),))[0][0]
def work(q, trigger=None, inp=None, raw=None):
    b = raw if raw is not None else J({"kind": "Work", "automation": fid(90), "automation_rev": 1, "trigger": trigger, "input": inp or {}, "depth": 1})
    x = w.run(OWN, "SELECT core_node_new(%s)::text", (b,))[0][0]
    w.run(OWN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (x, q)); return x
def claim(q): return (w.run(OWN, "SELECT item::text, lease::text FROM core_claim(%s, 60)", (q,)) or [(None, None)])[0]
def drain(q, n):
    got = []
    for _ in range(n):
        i, l = claim(q); got.append(i)
        if i: w.run(OWN, "SELECT core_done(%s, %s, '{}'::jsonb)", (i, l))
    return got


Q = queue()
sched = [work(Q, "every/3600/493000"), work(Q, "every/3600/493000/%s" % fid(91), {"on": "each"}), work(Q, "every/60/29580000/retry/7"),
         work(Q, raw=json.dumps({"kind": "Work", "trigger": "every/3600/493001", "input": {}}))]          # json.dumps default: with spaces
events = [work(Q, "fact/123"), work(Q, "node/%s" % fid(92)), work(Q, "fact/124/again-1-2"), work(Q, raw="plain text item"),
          work(Q, raw=J({"kind": "Work"})), work(Q, "fact/125", {"event": {"body": {"trigger": "every/3600/1"}}})]   # nested: an event
got = drain(Q, len(sched) + len(events) + 1)
C.add("1+2 every event item first, in seq order (fact, node, again, a plain body, no trigger, a trigger nested in the input)",
      got[:len(events)] == events, got)
C.add("1+2 then the schedule items in seq order (every, for_each, retry, a body written with spaces)", got[len(events):-1] == sched, got)
C.add("nothing lost: every item claimed once, then claim answers none", got[-1] is None and sorted(got[:-1]) == sorted(sched + events))
C.add("2 the class as stored: parsed, top-level only",
      [w.one("SELECT core_item_sched(%s)", (b,)) for b in (J({"trigger": "every/1"}), '{"trigger": "every/1"}', J({"input": {"trigger": "every/1"}}),
                                                         "every/ trigger", J({"trigger": "fact/1"}), '"trigger"')] == [True, True, False, False, False, False])

Q2 = queue()                                                                    # 3: unclassed rows, then classed by the rebuild
olds = [work(Q2, "every/3600/1"), work(Q2, "every/3600/2"), work(Q2, "fact/9")]
w.su.execute("UPDATE queue_open SET sched = false, seq = NULL WHERE queue = %s", (Q2,))
w.su.execute("SELECT core_queue_open_rebuild()")   # the rebuild core_made_rebuild runs with the door shut
new_ev = work(Q2, "fact/10")
i, l = claim(Q2)
left = w.one("SELECT count(*) FROM queue_open WHERE queue = %s AND seq IS NULL", (Q2,))
w.run(OWN, "SELECT core_done(%s, %s, '{}'::jsonb)", (i, l))
rest = drain(Q2, 4)
C.add("3 rows never classed are classed by the rebuild (none left unclassed), then claimed by class and seq",
      left == 0 and [i] + rest == [olds[2], new_ev, olds[0], olds[1], None], ([i] + rest, left))

A = work(Q, "every/3600/493002"); B = work(Q, "fact/126")
i1, _ = claim(Q); i2, _ = claim(Q); i3, _ = claim(Q)
C.add("4 an event queued after a schedule item is claimed first; a leased item is not claimed again while its lease lives",
      (i1, i2, i3) == (B, A, None), (i1, i2, i3))

w.su.execute("SET enable_seqscan = off"); w.su.execute("SET enable_bitmapscan = off")   # a handful of rows here: the order the index can give
plan = "\n".join(r[0] for r in w.su.execute("EXPLAIN SELECT o.item FROM queue_open o WHERE o.queue = %s ORDER BY o.sched, o.seq, o.item", (Q,)).fetchall())
w.su.execute("RESET enable_seqscan"); w.su.execute("RESET enable_bitmapscan")
C.add("5 the claim's walk can be the index queue_open_claim in its own order, no Sort (at size: deploy bench, 50k open items)", "queue_open_claim" in plan and "Sort" not in plan, plan)
finish("claim_order", C, "core_claim: event items before schedule items by the parsed trigger, from the index, then seq")
