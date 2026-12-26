"""Reads as "all" kept in the process (server.pub_node), offline: no database. the server is loaded as
shared/checks/gates/seal loads it (psycopg, psycopg_pool, cryptography stubbed when absent); its tx() is replaced by a stand-in that counts
transactions over an in-memory node table, and its change listener by a stand-in the test drives as core/api/records/listener.py does.
It proves: a shell file served 100 times costs ONE transaction for the node read (settings, map, file and operator_wrote all from the
process); a change the listener names is seen on the next request; a change to "all" or "any" drops everything; a change named while
a read is in flight is answered but not kept; with the listener down every request reads the database; entries live at most PUB_TTL_S.
  python3 core/tests/api/records/test_pub_cache.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import bytes as records_bytes
from core.api.records import keys
from core.api.records import listener
from core.api.records import writers
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.tests import client
from core.tests.api.stand_in import stand_in
import importlib.abc, importlib.machinery, os, sys, threading, time, types

from core.tests.api import listen_standin   # the change listener's one stand-in, beside core/api


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] not in self.ROOTS: return None
        if importlib.machinery.PathFinder.find_spec(name.split(".")[0]) is not None: return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []; m.__getattr__ = lambda a: type(a, (Exception,), {}); return m
    def exec_module(self, m): pass


sys.meta_path.append(_Stub())
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")

C = client.Checks()
OP, X, F = keys.fid(9901), keys.fid(9902), keys.fid(9903)
NODES = {F: [True, OP, "console.log(1)"], X: [True, OP, "x"]}   # id -> [may "all" see it, writer, body]
TX = [0]
GATE = threading.Event(); GATE.set()


class FakeTx:
    def __init__(s, caller): pass
    def __enter__(s):
        TX[0] += 1; return s
    def __exit__(s, *a): return False
    def execute(s, sql, a):
        GATE.wait()
        r = NODES.get(str(a[0]))
        class R:
            def fetchone(_): return tuple(r) if r else None
        return R()


stand_in(types.SimpleNamespace(tx=FakeTx, listen=listen_standin.standin())); L = listener.L        # the change listener's one stand-in

for _ in range(100): records_bytes.get_bytes(None, F)
C.add("a file read as «all» 100 times: one transaction", TX[0] == 1, TX[0])
C.add("operator_wrote reads from the same copy (no transaction)", (records_bytes.pub_node(F)[1] == OP) and TX[0] == 1, TX[0])

NODES[F][2] = "console.log(2)"; L.tick([X])
C.add("a change elsewhere keeps the copy", records_bytes.get_bytes(None, F)[1] == b"console.log(1)" and TX[0] == 1, TX[0])
L.tick([F])
C.add("the listener names the file: the next request reads the new bytes", records_bytes.get_bytes(None, F)[1] == b"console.log(2)" and TX[0] == 2, TX[0])

NODES[F][0] = False; L.tick([transaction.ALL])
try: records_bytes.get_bytes(None, F); hidden = False
except errors.Fail as f: hidden = f.status == 404
C.add("a change to «all» drops everything: the file no longer shared answers 404", hidden, TX[0])
NODES[F][0] = True; L.tick(None)
C.add("«any» (a lost tick, a reconnect) drops everything", records_bytes.get_bytes(None, F)[1] == b"console.log(2)" and TX[0] == 4, TX[0])

GATE.clear(); out = {}
t = threading.Thread(target=lambda: out.setdefault("b", records_bytes.get_bytes(None, X)[1])); t.start(); time.sleep(0.1)
NODES[X][2] = "x2"; L.tick([X]); GATE.set(); t.join()
n0 = TX[0]; b2 = records_bytes.get_bytes(None, X)[1]
C.add("a change named while its read is in flight: answered, not kept (the next request reads again)", b2 == b"x2" and TX[0] == n0 + 1, (out, b2))

L.up = False; n0 = TX[0]
for _ in range(5): records_bytes.get_bytes(None, F)
C.add("listener down: every request reads the database", TX[0] == n0 + 5, TX[0] - n0)
L.up = True; L.tick(None)

records_bytes.PUB_TTL_S = 0.2; records_bytes.get_bytes(None, F); n0 = TX[0]; time.sleep(0.3); records_bytes.get_bytes(None, F)
C.add("an entry lives at most PUB_TTL_S (a grant's until passes with no write)", TX[0] == n0 + 1, TX[0] - n0)
# op_writer inside an automation's step (the worker's thread sets worker.LOCAL.cause, which tx() sets as core.cause): no writer is the
# operator there, as core_is_operator answers; nothing is read and nothing is kept, so the same writer outside a step is asked again
writers._OPW.clear(); n0 = TX[0]; context.LOCAL.cause = '{"automation": "%s", "rev": 1, "item": "%s", "depth": 1}' % (X, F)
try: inside = writers.op_writer(OP)
finally: context.LOCAL.cause = None
C.add("op_writer under an automation's cause: not the operator, no read, nothing kept", inside is False and TX[0] == n0 and OP not in writers._OPW,
      (inside, TX[0] - n0, dict(writers._OPW)))
C.done("pub cache (offline):")
