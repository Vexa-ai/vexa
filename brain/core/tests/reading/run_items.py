"""A queue item of the core's own worker puts no words into the search index: one is made for each run, and nobody looks for it by a word.
  1 an item keeps two entries a key, its kind and its place among all; it is found by its kind and in its queue, waiting or written;
  2 who wrote it decides: a person's record of the kind Work, and the worker's record of another kind, keep their words; an item that a
    person writes again, even unchanged, has its words from then on, and loses them when the worker writes it once more;
  3 an edit, a new right and a new filing leave it so, and the index equals its rebuild;
  4 the words an item written before has still are no fault to the check, the list and the repair, and any other wrong or missing entry is;
    the next edit takes them away.
Each with a worker that drains the queue of entries and with none."""
import json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

w = World("core_run_items"); C = Checks(); J = json.dumps
OP = w.person(9870, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A = w.person(9871, J({"kind": "Person", "name": "anna"})); w.run(OP, "SELECT core_worker_ensure()"); K = w.one("SELECT core_worker()")
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
terms = lambda n: sorted({r[0] for r in w.rows("SELECT term FROM search_idx WHERE node = %s", (n,))})
entries = lambda n: w.one("SELECT count(*) FROM search_idx WHERE node = %s", (n,))
def find(who, k, ws, inside=None): return {r[0] for r in w.run(who, "SELECT id::text FROM core_find(%s, %s, NULL, %s, NULL, NULL, NULL, NULL, false, 100, 1000)", (k, ws, inside))}
def order(who, k, ws, inside=None):
    return {r[0] for r in w.run(who, "SELECT id::text FROM core_find_sorted(%s, %s, NULL, %s, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, false, 100, 1000)", (k, ws, inside))}
BOTH, TWO = (find, order), ["#all", "#kind:Work"]
item = lambda n: {"kind": "Work", "automation": "zebra%d" % n, "trigger": "manual", "input": {"node": "giraffe"}, "depth": 1}

for on in (False, True):
    tag = "queued" if on else "at once"
    if on: w.su.execute("INSERT INTO search_drain_at (one, at) VALUES (true, now()) ON CONFLICT (one) DO UPDATE SET at = now()")
    drain = lambda: w.run(None, "SELECT * FROM core_search_drain(5000, 20000)") if on else None
    q = new(K, {"kind": "Queue", "name": "q" + tag[0]}); i = new(K, item(on)); w.link(K, i, q, IN)
    mine, other = new(A, item(on)), new(K, {"kind": "Chain", "why": "giraffe"})
    waits = [(i in f(K, "Work", None), i in f(K, None, None, q), i in f(K, None, "giraffe"), i in f(K, "Work", "zebra%d" % on)) for f in BOTH]
    C.add("1 %s: found by kind and in its queue, by no word, before the drain" % tag, waits == [(True, True, False, False)] * 2, waits)
    drain(); after = [(i in f(K, "Work", None), i in f(K, None, None, q), i in f(K, None, "giraffe"), i in f(K, "Work", "zebra%d" % on)) for f in BOTH]
    C.add("1 %s: and after it, with two entries a key" % tag, after == waits and terms(i) == TWO and entries(i) == 4, (after, terms(i), entries(i)))
    C.add("2 %s: a person's Work and the worker's Chain keep their words" % tag, all(mine in f(A, "Work", "giraffe") and other in f(K, "Chain", "giraffe") for f in BOTH)
          and len(terms(mine)) > 8, (len(terms(mine)), len(terms(other))))
    w.must(K, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(dict(item(on), order="ostrich")), i)); w.link(K, A, i, SEE); q2 = new(K, {"kind": "Queue", "name": "second"}); w.link(K, i, q2, IN); drain()
    C.add("3 %s: an edit, a right and a filing add no word" % tag, terms(i) == TWO and entries(i) == 8 and i in find(A, "Work", None) and i not in find(A, None, "ostrich")
          and w.one("SELECT core_search_check()") == 0 and w.one("SELECT count(*) FROM core_search_diff()") == 0, (entries(i), w.one("SELECT core_search_check()")))
    w.link(K, A, i, CHANGE); w.must(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(dict(item(on), order="heron")), i)); drain()
    has = [i in f(A, "Work", x) for f in BOTH for x in ("heron", "giraffe")]
    w.must(K, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(item(on)), i)); drain()
    C.add("2 %s: written again by a person it has its words, by the worker again none" % tag, has == [True] * 4 and terms(i) == TWO and w.one("SELECT core_search_check()") == 0, (has, terms(i)))
    for body in ("%s, body = body", "%s"):   # the same text, and a revision alone
        for who, words in ((A, True), (K, False)):
            w.must(who, "UPDATE node SET " + body % "rev = rev + 1" + " WHERE id = %s", (i,)); drain(); got = (len(terms(i)) > 8, i in find(A, None, "giraffe"), w.one("SELECT core_search_check()"))
            C.add("2 %s: the same text saved by %s (%s)" % (tag, "a person has its words" if words else "the worker has none", body % "rev"), got == (words, words, 0), got)

old = w.su.execute("INSERT INTO search_idx (key, term, seq, node) SELECT s.key, t, s.seq, s.node FROM search_idx s JOIN node n ON n.id = s.node, unnest(core_terms(n.body)) t"
                   " WHERE s.node = %s AND s.term = '#all' ON CONFLICT DO NOTHING", (i,)).rowcount
fine = (w.one("SELECT core_search_check()"), w.one("SELECT count(*) FROM core_search_diff()"), w.one("SELECT core_search_repair()"), entries(i) - old)
C.add("4 an older item's %d words are no fault, and the repair leaves them" % old, old > 20 and fine == (0, 0, 0, 8) and i in find(K, None, "giraffe"), fine)
w.su.execute("INSERT INTO search_idx (key, term, seq, node) SELECT key, 'nosuchword', seq, node FROM search_idx WHERE node = %s AND term = '#all'", (i,))
w.su.execute("DELETE FROM search_idx WHERE node = %s AND term = '#kind:Work'", (i,))
bad = (w.one("SELECT core_search_check()"), w.one("SELECT count(*) FROM core_search_diff()"), w.one("SELECT core_search_repair()"), w.one("SELECT core_search_check()"), entries(i) - old)
C.add("4 a word it never had and a kind that is missing are, and are repaired", bad == (8, 8, 8, 0, 8), bad)
plant = "INSERT INTO search_idx (key, term, seq, node) SELECT s.key, t, s.seq, s.node FROM search_idx s JOIN node n ON n.id = s.node, unnest(core_terms(n.body)) t WHERE s.node = %s AND s.term = '#all' ON CONFLICT DO NOTHING"
for who, body, word in ((K, dict(item(1), order="magpie"), False), (A, dict(item(7), input={"node": "walrus"}), True)):
    w.must(K, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(item(1)), i)); w.run(None, "SELECT * FROM core_search_drain(5000, 20000)"); w.su.execute(plant, (i,)); had = i in find(K, None, "giraffe")
    w.must(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(body), i)); w.run(None, "SELECT * FROM core_search_drain(5000, 20000)")
    left = w.one("SELECT core_search_check()"); C.add("4 an older item edited by %s keeps no word that is gone" % ("a person" if word else "the worker"),
          had and left == 0 and (len(terms(i)) > 8) == word and (word and i in find(K, None, "walrus") and i not in find(K, None, "giraffe") or terms(i) == TWO), (had, left, len(terms(i))))
w.su.close(); w.app.close()
finish("run_items", C, "a run's queue item is found by kind and queue, and keeps no words", {}, "both ways of writing the index")
