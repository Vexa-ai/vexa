"""One transaction larger than a window: the worker's window begins and ends inside it. Run for real in the worker (Worker.window,
cut_window, read_window, kept_at, keep_place) against a stand-in stream that answers as core_stream, core_stream_top, core_stream_cut and
core_stream_part do; fire() records what it is handed. The big transaction's ids are interleaved with those of small transactions that
committed beside it, as concurrent writers give them.
  cut       a database that can cut: no read covers more than one window of the big transaction, and every event is handed once
  restart   the process ends in the middle of a window inside the big transaction: the next one begins at the kept place, inside it;
            what is handed twice all lies after that place (the item keys make it write nothing), and nothing is missed
  today     a place kept in today's form, lo alone, is read on from its transaction's start
  missing   a database without core_stream_cut and core_stream_part: the worker says so plainly at its start and runs nothing
  python3 core/tests/api/runs/test_tx_window.py"""

import contextlib
import io
import json
import os
import sys
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.records import limits
from core.api.runs import by_position
from core.api.runs import loading
from core.api.runs import state as runs_state
from core.api.runs import worker
from core.tests.api.stand_in import stand_in

sys.path.insert(0, os.path.join(BRAIN, "shared", "stand"))
from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)

loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
loading.LIMS["place_save_s"] = 0
loading.live_ids = lambda op: frozenset()
runs_state.LIM = 50
by_position.moved = lambda op, w, kept: w   # a database that reads the stream by transaction, as the stand-in answers
OP = "99999999-9999-4999-8999-999999999999"
WID = keys.key_id(OP, "core:worker")
PLACE = keys.key_id(WID, "worker:place")
AUTO = "a0000000-0000-4000-8000-0000000000a1"
BIG, NOW = 20, 40          # the big transaction; the stream's top


def facts():
    """(tx, id): 5 small transactions before, the big one with 1,000 creates, small ones beside it whose ids fall between its own, 5 after"""
    out, i = [], 0
    for tx in range(10, 15): i += 1; out.append((tx, i))
    beside = iter(range(21, 31))
    for k in range(1000):
        i += 1; out.append((BIG, i))
        if k % 100 == 50: i += 1; out.append((next(beside), i))
    for tx in range(31, 36): i += 1; out.append((tx, i))
    return out


class Stream:
    def __init__(s):
        s.f, s.places, s.fired, s.widest = facts(), [], [], 0
        s.crash = None
    def ev(s, tx, i): return {"id": i, "node": "n%d" % i, "body": {"op": "node.create"}, "source": "core", "by": OP, "at": "t", "tx": tx}
    def mark(s, op): return str(NOW), "t"
    def top(s, op, lo, lim):
        xs = sorted((tx, i) for tx, i in s.f if int(lo) <= tx < NOW)
        h = min(NOW, xs[lim - 1][0] + 1) if len(xs) >= lim else NOW
        return str(h), "t", h < NOW
    def cut(s, op, tx, after, lim):
        xs = sorted(i for t, i in s.f if t == int(tx) and i > (after or 0))
        return xs[lim - 1] if len(xs) >= lim else None
    def part(s, caller, lo, after, upto, nodes, lim): return s.window(caller, lo, str(int(lo) + 1), "t", after, nodes, lim, upto)
    def window(s, caller, lo, hi, t, after, nodes, lim, upto=None):
        if nodes: return []
        scanned = [(tx, i) for tx, i in s.f if int(lo) <= tx < int(hi) and i > after and (upto is None or i <= upto)]   # what the database reads
        s.widest = max(s.widest, len(scanned))
        return [s.ev(tx, i) for tx, i in sorted(scanned, key=lambda x: x[1])[:lim]]
    def get_node(s, caller, nid, q=None):
        facts = [{"body": b, "source": "worker", "by": WID} for b in reversed(s.places)] if nid == PLACE else []
        return {"id": nid, "rev": 1, "by": OP, "at": "2026-12-01T00:00:00+00:00", "body": json.dumps({"kind": "Thing"}), "facts": facts}
    def write(s, caller, ops, pre=None, post=None):
        o = ops[0]
        if o["op"] == "fact" and o["body"].get("kind") == "stream_place": s.places.append(dict(o["body"]))
        return [{}]


def started(st):
    stand_in(types.SimpleNamespace(get_node=st.get_node, write=st.write, seedkeys=keys, op_writer=lambda by: by == OP,
                                   AGENT=types.SimpleNamespace(v=None), flow=st))
    w = worker.Worker(OP); w.wid, w.since, w.held, w.place_made, w.key = WID, "2026-12-01T00:00:00+00:00", False, True, None
    w.L = types.SimpleNamespace(up=False); w.load = lambda why=None: None
    w.autos = {AUTO: {"id": AUTO, "rev": 1, "by": OP, "facts": [], "body": json.dumps({
        "kind": "Automation", "name": "on each", "run_as": OP, "scope": OP, "trigger": {"on": "create", "kind": "n"},
        "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]})}}
    def fire(me, evs, autos=None, skip=None):
        for e in evs:
            if st.crash is not None and len(st.fired) == st.crash: st.crash = None; raise SystemError("the process ends here")
            st.fired.append(e["id"])
    w.fire = fire
    return w


def run(w):
    for _ in range(10000):
        try:
            if not w.window() and not w.more: return
        except SystemError: return


BAD = []
def check(name, ok, got=None):
    print("%s %s%s" % ("ok " if ok else "BAD", name, "" if ok else ": %s" % (got,)))
    if not ok: BAD.append(name)


ALL = sorted(i for _, i in facts())
FIRST = {"kind": "stream_place", "lo": "10"}

st = Stream(); st.places = [dict(FIRST)]; run(started(st))
check("cut: every event handed once, in id order within each transaction", sorted(st.fired) == ALL and len(st.fired) == len(ALL), len(st.fired))
check("cut: no read covers more than a window of the big transaction", st.widest <= runs_state.LIM + 10, st.widest)
check("cut: the last place kept is past the big transaction", int(st.places[-1]["lo"]) > BIG and not st.places[-1].get("after"), st.places[-1])

st = Stream(); st.places = [dict(FIRST)]; st.crash = 637; run(started(st))
kept = dict(st.places[-1]); first = len(st.fired)
check("restart: the first process kept a place inside the big transaction", kept["lo"] == str(BIG) and kept.get("after", 0) > 0, kept)
run(started(st))
twice = sorted({i for i in st.fired if st.fired.count(i) > 1})
check("restart: nothing missed", set(st.fired) == set(ALL), sorted(set(ALL) - set(st.fired))[:5])
TX = {i: tx for tx, i in facts()}
after_place = lambda i: TX[i] > BIG or (TX[i] == BIG and i > kept.get("after", 0))   # the place is (transaction, last fact id read of it)
check("restart: what is handed twice lies after the kept place, and the second process began there", all(after_place(i) for i in twice)
      and all(after_place(i) for i in st.fired[first:]), (twice[:5], [i for i in st.fired[first:] if not after_place(i)][:5], kept))

st = Stream(); st.places = [dict(FIRST)]; w = started(st); w.window()
check("today: a place of lo alone begins at its transaction's start", w.win is not None and st.fired and st.fired[0] == 1, st.fired[:3])

class Db:
    """the database as on() asks it at the worker's start: its operator and worker identity, and whether it has the stream functions"""
    def __init__(s, has): s.has = has
    def __call__(s, caller=None): return s
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, *a):
        if "core_stream_cut" in sql: return types.SimpleNamespace(fetchone=lambda: (s.has,))
        if "core_worker_ensure()') IS NOT NULL" in sql: return types.SimpleNamespace(fetchone=lambda: (False,))
        return types.SimpleNamespace(fetchone=lambda: (OP, WID))


def start_on(has):
    """on() at a process's start, against a database that has the stream functions or not: (its answer, what it printed)"""
    st = Stream()
    stand_in(types.SimpleNamespace(get_node=st.get_node, write=st.write, seedkeys=keys, op_writer=lambda by: by == OP, tx=Db(has),
                                   core_setting=lambda k: {"worker_on": True}.get(k), AGENT=types.SimpleNamespace(v=None), flow=st))
    w = worker.Worker(OP); w.limits = lambda: True
    out = io.StringIO()
    with contextlib.redirect_stdout(out): ok = w.on()
    return ok, out.getvalue()


ok, said = start_on(False)
check("missing: the worker does not run on a database without the stream functions", ok is False, ok)
check("missing: ...and says so plainly at its start, naming both", "REFUSING to run" in said and "core_stream_cut(" in said and "core_stream_part(" in said, said)
ok, said = start_on(True)
check("missing: a database that has them runs, and nothing is said", ok is True and not said, (ok, said))
print("transaction window: %d bad" % len(BAD))
sys.exit(1 if BAD else 0)
