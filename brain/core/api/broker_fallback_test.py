"""broker_identity's deploy fallback (Deliver DoD A1, 9 Dec 2026), offline: server.core_setting answers the core setting when set and
BRAIN_BROKER_IDENTITY when it is unset; connections.first_grant still refuses an identity core_broker_ok refuses. One line; exit 1 on any failure."""
import importlib.abc, importlib.machinery, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
BROKER, OTHER, OP = "b0000000-0000-4000-8000-000000000001", "11111111-1111-4111-8111-111111111111", "0e000000-0000-4000-8000-000000000001"
os.environ["BRAIN_BROKER_IDENTITY"] = BROKER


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
import server
bad = []
def ok(c, w):
    if not c: bad.append(w)

server.core_settings = lambda defaults=False: {}
ok(server.core_setting("broker_identity") == BROKER, "unset setting: the deploy's broker identity")
server.core_settings = lambda defaults=False: {"broker_identity": OTHER}
ok(server.core_setting("broker_identity") == OTHER, "a set setting overrides the deploy's")
ok(server.core_setting("own_hosts") is None, "other settings have no deploy fallback")

import connections, signin
signin.S = types.SimpleNamespace(core_setting=server.core_setting, declared=lambda: {"account.first_grant": {"connection": "svc-x", "automation": OTHER, "days": 90}})
server.core_settings = lambda defaults=False: {}
connections.broker_ok = lambda b: b != OP
g = connections.first_grant()
ok(g and g["broker"] == BROKER, "first_grant with the setting unset uses the deploy's broker")
server.BROKER_IDENTITY_ENV = OP
ok(connections.first_grant() is None, "an identity core_broker_ok refuses (the operator) gives no Grant")
print("broker fallback: 5 checked, %d wrong%s" % (len(bad), "".join("\n  FAIL " + b for b in bad)))
sys.exit(1 if bad else 0)
