"""Who acts, said once a transaction: each way of coming in gives one class and only the marks that go with it, and nothing of one
request is left for the next on the same thread. Offline: the pool is a stand-in that keeps what it was told.

  python3 core/tests/api/request/test_acting.py"""

import contextlib
import json
import os
import sys
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)
os.environ["BRAIN_BROKER_IDENTITY"] = "b0000000-0000-4000-8000-000000000001"      # read when the API's files are loaded

from core.api.request import above
from core.api.request import context
from core.api.request import postgres
from core.api.request import transaction

COUNT = [0, 0]
ME, OTHER, BROKER = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", os.environ["BRAIN_BROKER_IDENTITY"]
TOLD: list = []
HELD = [0]


def check(name, good, got=None):
    COUNT[not good] += 1; print(("ok   " if good else "FAIL ") + name + ("" if good else "  · %r" % (got,)), flush=True)


class Conn:
    def execute(s, sql, args=()): TOLD.append((sql, args)); return s
    def fetchone(s): return (1, 1)
    def transaction(s): return contextlib.nullcontext()


class Slot:
    def __enter__(s): HELD[0] += 1; return Conn()
    def __exit__(s, *a): HELD[0] -= 1


postgres.Slot = Slot
FILES = [False]
def may_step_up(*a): HELD.append(HELD[0]); return FILES[0]
above.step_up = types.SimpleNamespace(open_may_step_up=may_step_up)


def said(caller=ME):
    """what the database is told for one transaction of this thread"""
    TOLD.clear()
    with transaction.tx(caller): pass
    acts = [(sql, a) for sql, a in TOLD if "core_act(" in sql or "'core." in sql]
    assert len(acts) == 1 and acts[0][0].count("core_act(") == 1 and "set_config('core." not in acts[0][0], acts
    return json.loads(acts[0][1][0])


def fresh(): context.take_thread_state(None); context.AGENT.klass = None


fresh(); check("a signed-in person", said() == {"caller": ME, "class": "plain", "broker": BROKER}, said())
context.AGENT.session = "s1"; check("...in a tool session", said() == {"caller": ME, "class": "plain", "session": "s1", "broker": BROKER}, said())
fresh(); context.AGENT.elevated = ME; check("stepped up, for that person alone", said()["class"] == "elevated" and said(OTHER)["class"] == "plain", said(OTHER))
fresh(); context.AGENT.limited = ME; check("an open person", said()["class"] == "open", said())
context.AGENT.v = context.CONNECTOR_CLAIM; context.AGENT.cred = ("c", {"m": "c", "p": ME, "e": "a@example.test", "u": 1})
check("an open person's connector that may not file", said()["class"] == "open", said())
FILES[0] = True; check("...and one that may", said()["class"] == "connector", said())
check("what is known of the caller is asked before a connection is held", set(HELD[1:]) == {0} and len(HELD) > 2, HELD)
fresh(); context.AGENT.bound = "2030-01-01T00:00:00+00:00"
check("a task, with its end", said() == {"caller": ME, "class": "task", "until": "2030-01-01T00:00:00+00:00", "broker": BROKER}, said())
fresh(); run = {"automation": OTHER, "rev": 3, "item": ME, "depth": 1}; context.LOCAL.cause = json.dumps(run)
check("an automation, with its run", said() == {"caller": ME, "class": "automation", "run": run, "broker": BROKER}, said())
context.AGENT.elevated = ME; check("...which is never stepped up", said()["class"] == "automation", said())
context.AGENT.bound = "2030-01-01T00:00:00+00:00"; got = said()
check("a run and a task's end together are both said, and the database refuses the two", "run" in got and "until" in got, got)
fresh(); check("nothing is left for the next request on the thread", said() == {"caller": ME, "class": "plain", "broker": BROKER}, said())
check("the class is kept for the guard inside the transaction", context.class_now(ME) == "plain" and context.AGENT.klass == (ME, "plain"))

print("%s: %d ok, %d failed" % ("acting ok" if not COUNT[1] else "FAILED", COUNT[0], COUNT[1])); sys.exit(1 if COUNT[1] else 0)
