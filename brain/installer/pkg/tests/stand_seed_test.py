"""python3 installer/pkg/tests/stand_seed_test.py · shared/stand/fixtures/dev-stand/seed.py's package install (pkg.hot.everything) refuses an API
that is not a stand before any call: seed.py never marks its own API a stand ($VEXA_STAND_ORIGIN is the stand launcher's)."""
import importlib.util
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN                                   # noqa: E402  (makes `import pkg` work)
from pkg import hot, wire                                # noqa: E402

if not os.environ.get("PKG_SEED"):                        # seed.py imports the stand seed's load.py, which this tree does not hold
    LOADER = tempfile.TemporaryDirectory()
    with open(os.path.join(LOADER.name, "load.py"), "w") as f:
        f.write('"""a loader with the operator\'s id alone: the refusals come before anything else of it"""\nOP = "operator"\n')
    os.environ["PKG_SEED"] = LOADER.name

ROOT = OPEN                                              # shared/stand/fixtures/ beside installer/
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


class NoCall(Exception):
    pass


def seed_against(api, stand_env=None):
    """seed.install_packages() with BRAIN_API=api: (what it raised, every network call it tried)"""
    calls = []
    kept = {k: os.environ.get(k) for k in ("BRAIN_API", hot.STAND_ENV)}
    os.environ["BRAIN_API"] = api
    os.environ.pop(hot.STAND_ENV, None)
    if stand_env:
        os.environ[hot.STAND_ENV] = stand_env
    real_http, real_open = wire.http, wire.Mcp.open

    def http(*a, **k):
        calls.append(("http", a))
        raise NoCall()

    def opened(self):
        calls.append(("open", self.origin))
        raise NoCall()
    wire.http, wire.Mcp.open = http, opened
    try:
        sys.modules.pop("client", None)                  # core/api/client.py reads BRAIN_API at import
        spec = importlib.util.spec_from_file_location("stand_seed", os.path.join(ROOT, "shared", "stand", "fixtures", "dev-stand", "seed.py"))
        seed = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(seed)
        seed.token = lambda *a, **k: "t"                 # minted locally on a stand; no key needed to reach the refusal
        seed.call = lambda *a, **k: calls.append(("call", a)) or (500, {})
        try:
            seed.install_packages()
            return None, calls
        except (SystemExit, NoCall) as e:
            return e, calls
    finally:
        wire.http, wire.Mcp.open = real_http, real_open
        for k, v in kept.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


for api in ("https://brain.vexa.ai", "https://build.example:8443"):
    raised, calls = seed_against(api)
    check("seed.py against %s, $%s unset: refused «not a stand» before any call" % (api, hot.STAND_ENV),
          isinstance(raised, SystemExit) and "is not a stand" in str(raised) and calls == [] and hot.STAND_ENV not in os.environ,
          (raised, calls))
raised, calls = seed_against("https://brain.vexa.ai", stand_env="https://build.example:8443")
check("seed.py against brain.vexa.ai, the launcher's env naming another stand: refused before any call",
      isinstance(raised, SystemExit) and "is not a stand" in str(raised) and calls == [], (raised, calls))
raised, calls = seed_against("https://build.example:8443", stand_env="https://build.example:8443")
check("seed.py against the origin its launcher exported: let through (its first call is the MCP open)",
      calls[:1] == [("open", "https://build.example:8443")], (raised, calls))
raised, calls = seed_against("http://127.0.0.1:18640")
check("seed.py against loopback, no env: let through", calls[:1] == [("open", "http://127.0.0.1:18640")], (raised, calls))

for origin in ("https://brain.vexa.ai", "https://vexa.ai", "https://a.b.vexa.ai:8443", "https://BRAIN.VEXA.AI."):
    check("is_stand(%s) is False even when $%s names it" % (origin, hot.STAND_ENV),
          hot.is_stand(origin, {hot.STAND_ENV: origin}) is False)
check("is_stand: a host merely ending in vexa.ai (notvexa.ai) is judged as any other",
      hot.is_stand("https://notvexa.ai", {hot.STAND_ENV: "https://notvexa.ai"}) is True and not hot.is_stand("https://notvexa.ai", {}))
raised, calls = seed_against("https://brain.vexa.ai", stand_env="https://brain.vexa.ai")
check("seed.py against brain.vexa.ai with the env naming brain.vexa.ai itself: refused before any call",
      isinstance(raised, SystemExit) and "is not a stand" in str(raised) and calls == [], (raised, calls))

print("%d failed" % failures)
sys.exit(1 if failures else 0)
