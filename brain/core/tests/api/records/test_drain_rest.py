"""The change listener's own loop (core/api/records/listener.py) on a made clock and a made database, which says how long each drain takes:
  1 a drain that only fills older rows is followed by a rest: at most a quarter of the time, whatever a batch costs, and the ticks go on;
  2 while pairs wait in the search queue, the drain goes on at every tick;
  3 a pair that comes during a rest is taken when the rest ends;
  4 the rest is never longer than DRAIN_REST_S, and a drain with nothing to do is asked at every tick;
  5 a drain that fails waits DRAIN_BACK_S, as before.
No database and no network: python core/tests/api/records/test_drain_rest.py"""
import os
import sys
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import psycopg

from core.api.records import listener
from core.tests import client

C = client.Checks()


class Over(Exception):
    """the made time is up"""


class Made:
    """the clock and the session in one: each drain asks cost(now) -> (seconds it takes, pairs left queued, nodes taken)"""
    closed = broken = False

    def __init__(s, cost, until): s.now, s.cost, s.until, s.drains, s.ticks = 1000.0, cost, 1000.0 + until, [], []

    def monotonic(s): return s.now

    def sleep(s, x):
        s.now += x
        if s.now > s.until: raise Over

    def execute(s, sql, args=()):
        row = (None,)
        if "core_search_drain(" in sql:
            t0 = s.now; took, queued, nodes = s.cost(t0 - 1000.0); s.now += took; s.drains.append((t0 - 1000.0, took))
            if queued is None: raise psycopg.errors.QueryCanceled("made")
            row = (nodes, queued, None)
        elif "whole" in sql: s.ticks.append(s.now - 1000.0); row = ("1", [], False, 7, "tag")
        elif "core_stream_changes(NULL" in sql: row = ("1",)
        return types.SimpleNamespace(fetchone=lambda: row)


def run(cost, until=60.0):
    m = Made(cost, until); real = listener.time
    listener.time = types.SimpleNamespace(monotonic=m.monotonic, sleep=m.sleep, strftime=real.strftime, gmtime=real.gmtime)
    x = listener.Listener("made"); x.pid, x.tag, x.leader, x.drain_fn = 7, "tag", True, True
    x._read_schema = x._look = lambda c: None
    try: x._session(m)
    except Over: pass
    finally: listener.time = real
    m.share = sum(took for _, took in m.drains[:-1]) / (m.drains[-1][0] - m.drains[0][0])   # over whole turns: a drain and what follows it
    m.gaps = [b[0] - a[0] - a[1] for a, b in zip(m.drains, m.drains[1:])]
    return m, x


for took in (0.1, 0.2, 0.9, 1.6):
    m, _ = run(lambda t: (took, 0, []))
    apart = max(b - a for a, b in zip(m.ticks, m.ticks[1:]))
    C.add("1 a fill whose batch takes %.1f s has at most a quarter of the time (%.0f %%), rests three times as long, and the ticks go on"
          % (took, m.share * 100), 0.1 < m.share <= 0.25 and min(m.gaps) >= 3 * took - 1e-6 and apart <= took + 0.26, (m.share, min(m.gaps), apart))
m, _ = run(lambda t: (0.15, 40, ["n"]))
C.add("2 pairs wait: a drain at every tick", len(m.drains) == len(m.ticks) and max(m.gaps) <= 0.11, (len(m.drains), len(m.ticks)))

came = []
def pair_at_10(t):
    if t < 10: return 0.9, 0, []
    if not came: came.append(t); return 0.02, 0, ["n"]
    return 0.001, 0, []
m, x = run(pair_at_10)
C.add("3 a pair that comes at 10 s, in a rest, is taken when the rest ends (%.2f s later)" % (came[0] - 10), 0 <= came[0] - 10 <= 3.0 and x.counts["drained"] == 1, came)
m, _ = run(lambda t: (3.0, 0, []))
C.add("4 a batch of 3 s: a rest of 5 s, not of 9", all(5.0 <= g <= 5.26 for g in m.gaps), m.gaps[:4])
m, _ = run(lambda t: (0.001, 0, []))
C.add("4 nothing to do: asked at every tick", len(m.drains) == len(m.ticks) > 200, (len(m.drains), len(m.ticks)))
m, x = run(lambda t: (0.4, None, None))
C.add("5 a drain that fails is tried again after 5 s, and said", all(5.0 <= g <= 5.26 for g in m.gaps) and x.counts["drain_failures"] == len(m.drains)
      and x.last_error == "core_search_drain: QueryCanceled", (m.gaps[:4], x.last_error))
C.done("drain_rest")
