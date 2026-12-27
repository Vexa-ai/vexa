"""How long an erase that starts waits for the fills at work. Every fill is set back to its beginning, and the drain is called as the
leader calls it, back to back with no rest, while people are erased one after another; then the same erases with no drain beside them.
A fill holds core_erasing in share mode to the end of its transaction, so an erase waits at most for the rest of one drain call: the
erase beside the drain may take at most WAIT seconds longer than the slowest erase alone. Printed: the drain's calls and both erases'
times, longest and median."""
import os, statistics, threading, time
from lc import *

WAIT = float(os.environ.get("WAIT", "0.3"))
C = Checks(); numbers = {}
w, op = world("core_erase_wait")
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('fills_on', 'true') ON CONFLICT (key) DO UPDATE SET value = 'true'")
writers = [person(w, 10 + i, "W%d" % i) for i in range(8)]
for p in writers:
    for k in range(150): new(w, p, {"kind": "Note", "text": "note %d" % k, "due": "2026-01-%02dT00:00:00Z" % (k % 28 + 1)})
mark = lambda *keys: "DELETE FROM core_setting WHERE key IN (%s)" % ", ".join("'%s'" % k for k in keys)
BACK = ["DELETE FROM node_head; DELETE FROM head_fill_made; " + mark("node_head_fill", "node_head_filled") + "; SELECT core_head_fill_start()",
        "DELETE FROM sort_key_fill", mark("consent_fill"), "DELETE FROM node_key; " + mark("node_key_fill", "node_key_filled"),
        "DELETE FROM node_rev; " + mark("node_rev_fill", "node_rev_filled"), mark("node_now_fill", "node_now_filled"),
        mark("life_count_fill", "life_count_filled", "life_count_folded"), mark("used_on_fill", "used_on_filled"),
        "DELETE FROM sight_mark; DELETE FROM right_end; DELETE FROM clock_place; DELETE FROM rights_fill",
        "DELETE FROM link_log; DELETE FROM link_log_fill"]


def erases(n, tag):
    out = []
    for i in range(n):
        X = person(w, (1000 if tag == "a" else 2000) + i, "X%s%d" % (tag, i))
        for k in range(5): new(w, X, {"kind": "Note", "text": "x %d" % k})
        e = app_conn(w.db); e.execute("SELECT set_config('core.caller', %s, false)", (X,))
        t = time.time(); e.execute("SELECT core_erase_self(%s)", ("erase-wait:%s%d" % (tag, i),)); out.append(time.time() - t); e.close()
    return out


alone = erases(15, "a")
for sql in BACK: w.su.execute(sql)
stop, calls = threading.Event(), []
def leader():
    c = connect(w.db); c.execute("SET statement_timeout = '20s'")
    while not stop.is_set():
        t = time.time(); c.execute("SELECT queued FROM core_search_drain(200, 150)"); calls.append(time.time() - t)
    c.close()
d = threading.Thread(target=leader); d.start(); time.sleep(0.5)
beside = erases(15, "b")
stop.set(); d.join()
r = lambda xs: {"longest_s": round(max(xs), 3), "median_s": round(statistics.median(xs), 3), "n": len(xs)}
numbers.update({"drain call": r(calls), "erase alone": r(alone), "erase beside the drain": r(beside)})
C.add("an erase beside the drain at work waits at most %s s for it" % WAIT, max(beside) - max(alone) <= WAIT, numbers)
C.add("the fills were at work beside the erases", len(calls) > 15 and max(calls) > 0.05, numbers["drain call"])
finish("erase_wait", C, "an erase that starts waits at most %s s for the fills at work" % WAIT, numbers)
