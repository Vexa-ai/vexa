"""A find with words costs the caller what the caller holds, not what the brain holds (decision 2: one search, search_doc answers it).
One person holds 300 notes; beside them 10, then 100 other accounts of 20 notes each. Half of everybody's notes hold the word "half";
three of the person's hold "rare". The newest 20 of each word, as the application asks find (core_find), read the same pages beside 100
accounts as beside 10, and the rare word finds the person's three notes only."""
import json
import psycopg
from lib import *


def pages(w, caller, sql, args=None, before=None):
    """shared pages (hit + read) of one statement as the caller, through the application's login, jit off, rolled back;
    before: a statement run first in the same act, as the product would"""
    with w.app.transaction():
        w.app.execute("SELECT set_config('core.caller', %s, true)", (str(caller),)); w.app.execute("SET LOCAL jit = off")
        if before: w.app.execute(*before)
        plan = w.app.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, args).fetchone()[0][0]["Plan"]
        raise psycopg.Rollback()
    return plan.get("Shared Hit Blocks", 0) + plan.get("Shared Read Blocks", 0)


def holds(C, name, small, large, axis):
    """the line of every growth test: the large size reads no more than 1.25 x the small + 50 pages"""
    C.add("%s reads no more at %s" % (name, axis), large <= 1.25 * small + 50, "%d -> %d pages" % (small, large))


w = World("core_speed_find"); C = Checks()
A = w.person(1, "reader")
FIND = "SELECT id FROM core_find('Note', %s, NULL, NULL, NULL, NULL, false, NULL, false, 20, 2000)"


def notes(owner, n, rare=0):
    """n notes of one owner in one act, every second with "half", the first `rare` with "rare" too -> their ids"""
    with As(w.app, owner) as x:
        return [x.execute("SELECT core_node_new(%s)", (json.dumps({"kind": "Note", "text": ("half " if i % 2 == 0 else "") +
                                                                   ("rare " if i < rare else "") + "note %d" % i}),)).fetchone()[0]
                for i in range(n)]


def others(start, end):
    for k in range(start, end): notes(w.person(1000 + k, "account %d" % k), 20, rare=1)
    w.su.execute("VACUUM ANALYZE")


def count(): return {word: pages(w, A, FIND, (word,)) for word in ("half", "rare")}


own = notes(A, 300, rare=3); others(0, 10); small = count()
others(10, 100); large = count()
for word in small: holds(C, "a find of \"%s\"" % word, small[word], large[word], "100 other accounts than at 10")

found = [r[0] for r in w.run(A, FIND, ("rare",)) if r[0]]
C.add("the rare word finds the person's three notes and nobody else's", sorted(map(str, found)) == sorted(map(str, own[:3])),
      "%d found" % len(found))
finish("speed_find", C, "pages beside 10 -> 100 accounts: " + "; ".join("%s %d -> %d" % (k, small[k], large[k]) for k in small))
