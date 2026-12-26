"""broker_identity's deploy fallback, offline: server.core_setting answers the core setting when set and
BRAIN_BROKER_IDENTITY when it is unset; connections.first_grant still refuses an identity core_broker_ok refuses. One line; exit 1 on any failure."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)
os.environ["BRAIN_BROKER_IDENTITY"] = "b0000000-0000-4000-8000-000000000001"      # read when the API's files are loaded

from core.api.connections import calls
from core.api.connections import grants
from core.api.records import settings
from core.api.request import context
from core.api.server import calls as server_calls
from core.tests.api.stand_in import stand_in
import importlib.abc, importlib.machinery, os, sys, types
BROKER, OTHER, OP = "b0000000-0000-4000-8000-000000000001", "11111111-1111-4111-8111-111111111111", "0e000000-0000-4000-8000-000000000001"


class Any(types.ModuleType):                     # psycopg and friends are absent offline: any name is a harmless stand-in
    def __getattr__(s, k):
        if k.startswith("__"): raise AttributeError(k)
        return type(k, (Exception,), {"__init__": lambda *a, **kw: None, "__call__": lambda *a, **kw: None})


class Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(s, name, path, target=None):
        if name.split(".")[0] in s.ROOTS:
            try:
                if name not in sys.modules and importlib.machinery.PathFinder.find_spec(name.split(".")[0]): return None
            except Exception: pass
            return importlib.machinery.ModuleSpec(name, s, is_package=True)
    def create_module(s, spec): return Any(spec.name)
    def exec_module(s, m): m.__path__ = []


sys.meta_path.insert(0, Stub())
bad = []
def ok(c, w):
    if not c: bad.append(w)

OPEN, MOST, REFUSED = [0], [0], set()      # connections held now, the most at once; the identities the database refuses


class Tx:                                  # one transaction of a pool that counts who holds a connection
    def __init__(s, caller): pass
    def __enter__(s): OPEN[0] += 1; MOST[0] = max(MOST[0], OPEN[0]); return s
    def __exit__(s, *a): OPEN[0] -= 1
    def execute(s, sql, args=()):
        r = args[0] not in REFUSED if "core_broker_ok" in sql else {"key": args[0], "value": None, "default": None} if "core_setting_get" in sql else None
        return types.SimpleNamespace(fetchone=lambda: (r,), fetchall=lambda: [])


real_settings, settings.transaction = settings.core_settings, types.SimpleNamespace(tx=Tx, ALL="all")
server_calls.transaction = settings.transaction
settings.core_settings = lambda defaults=False: {}
ok(settings.core_setting("broker_identity") == BROKER, "unset setting: the deploy's broker identity")
settings.core_settings = lambda defaults=False: {"broker_identity": OTHER}
ok(settings.core_setting("broker_identity") == OTHER, "a set setting overrides the deploy's")
ok(settings.core_setting("own_hosts") is None, "other settings have no deploy fallback")
settings.core_settings = lambda defaults=False: {}; REFUSED.add(BROKER); settings._DEPLOYS[1] = 0.0
ok(settings.core_setting("broker_identity") is None, "the deploy's broker, refused by the database, is not answered")
REFUSED.clear(); settings._DEPLOYS[1] = 0.0; settings.core_settings = real_settings; settings._SETTINGS[1] = 0.0; MOST[0] = 0
said = []
server_calls.Calls.v_setting_get(types.SimpleNamespace(send=lambda st, out: said.append((st, out))), "GET", [], {"key": ["broker_identity"]}, OP)
ok(said == [(200, {"key": "broker_identity", "value": BROKER, "default": None})], "an unset setting is answered with the one in effect")
ok(MOST[0] == 1, "...with one connection held at a time, so a pool of one serves it")

stand_in(types.SimpleNamespace(declared=lambda: {"account.first_grant": {"connection": "svc-x", "automation": OTHER, "days": 90}}))
settings.core_settings = lambda defaults=False: {}
calls.broker_ok = calls.broker_ok_now = lambda b: b != OP
g = grants.first_grant()
ok(g and g["broker"] == BROKER, "first_grant with the setting unset uses the deploy's broker")
context.BROKER_IDENTITY_ENV = OP; settings._DEPLOYS[1] = 0.0
ok(grants.first_grant() is None, "an identity core_broker_ok refuses (the operator) gives no Grant")
print("broker fallback: 8 checked, %d wrong%s" % (len(bad), "".join("\n  FAIL " + b for b in bad)))
sys.exit(1 if bad else 0)
