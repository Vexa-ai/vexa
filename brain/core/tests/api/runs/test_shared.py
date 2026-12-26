"""One identity for the automations that do one piece of work together: Worker.shared says yes only
for the operator's own identity node of another automation that lists this one, at the key derived for that automation.

  python3 core/tests/api/runs/test_shared.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.records import limits
from core.api.records import nodes
from core.api.runs import loading
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import json, os, sys, types

ROOT = BRAIN
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())

OP = "99999999-9999-4999-8999-999999999999"; OTHER = "88888888-8888-4888-8888-888888888888"
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)
FIRST, SECOND, THIRD = u(0xA1), u(0xA2), u(0xA3)
ME = keys.key_id(OP, "automation-identity:%s" % FIRST)
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:300]))

NODES = {}
stand_in(types.SimpleNamespace(seedkeys=keys))
nodes.node_or_none = lambda who, nid: NODES.get(nid)
w = worker.Worker.__new__(worker.Worker); w.op, w.autos = OP, {}


def put(nid, body, by=OP): NODES[nid] = {"id": nid, "body": json.dumps(body), "by": by}


put(ME, {"kind": "Identity", "automation": FIRST, "shared": [SECOND]})
check("listed: shared", w.shared(SECOND, ME) is True)
check("not listed: not shared", w.shared(THIRD, ME) is False)
check("no node: not shared", w.shared(SECOND, u(0x99)) is False)
put(ME, {"kind": "Identity", "automation": FIRST})
check("no list: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": FIRST, "shared": "x"})
check("a list that is no list: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": FIRST, "shared": [SECOND]}, by=OTHER)
check("written by another than the operator: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": THIRD, "shared": [SECOND]})
check("the node is not at its first automation's key: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Group", "automation": FIRST, "shared": [SECOND]})
check("not an Identity: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": "x", "shared": [SECOND]})
check("an automation that is no id: not shared", w.shared(SECOND, ME) is False)
put(ME, {"kind": "Identity", "automation": FIRST, "shared": [SECOND]})
check("a listed automation may run as it", w.identity_problem(SECOND, ME, False) is None, w.identity_problem(SECOND, ME, False))
check("the guard never lets a sealed automation share", w.identity_problem(SECOND, ME, True) == "run_as is not the identity created with this automation")
check("an automation that is not listed may not", w.identity_problem(THIRD, ME, False) == "run_as is not the identity created with this automation")
print("worker shared: %d checked, %d wrong" % (OK[0] + len(BAD), len(BAD)))
for b in BAD: print("  WRONG", b)
sys.exit(1 if BAD else 0)
