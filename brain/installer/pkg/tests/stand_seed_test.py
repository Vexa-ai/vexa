"""python3 installer/pkg/tests/stand_seed_test.py · shared/stand/fixtures/dev-stand/seed.py's package install refuses an API
that is not a stand before any call: seed.py never marks its own API a stand ($VEXA_STAND_ORIGIN is the stand launcher's)."""
import importlib.util
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN                                   # noqa: E402  (makes `import pkg` work)
from pkg.send import transport                           # noqa: E402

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


STAND_ENV = "VEXA_STAND_ORIGIN"


class NoCall(Exception):
    pass


def seed_against(api, stand_env=None, ask=None):
    """seed.install_packages() with BRAIN_API=api: (what it raised, every network call it tried)"""
    calls = []
    kept = {k: os.environ.get(k) for k in ("BRAIN_API", STAND_ENV)}
    os.environ["BRAIN_API"] = api
    os.environ.pop(STAND_ENV, None)
    if stand_env:
        os.environ[STAND_ENV] = stand_env

    def http(method, url, *a, **k):
        calls.append(url)
        raise NoCall()
    real_http, transport.http = transport.http, http
    try:
        sys.modules.pop("core.tests.client", None)                  # core/tests/client.py reads BRAIN_API at import
        spec = importlib.util.spec_from_file_location("stand_seed", os.path.join(ROOT, "shared", "stand", "fixtures", "dev-stand", "seed.py"))
        seed = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(seed)
        seed.call = lambda *a, **k: calls.append(("call", a)) or (500, {})
        seed.token = lambda *a, **k: "t"                 # minted locally on a stand; no key needed to reach the refusal
        if ask:
            return ask(seed)
        try:
            seed.install_packages()
            return None, calls
        except (SystemExit, NoCall) as e:
            return e, calls
    finally:
        transport.http = real_http
        for k, v in kept.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def stand_named(origin, named):
    """what seed.py says of an origin while the launcher names one"""
    return seed_against(origin, stand_env=named, ask=lambda seed: seed.is_stand(origin))


for api in ("https://brain.vexa.ai", "https://build.example:8443"):
    raised, calls = seed_against(api)
    check("seed.py against %s, $%s unset: refused as no stand before any call" % (api, STAND_ENV),
          isinstance(raised, SystemExit) and "is not a stand" in str(raised) and calls == [] and STAND_ENV not in os.environ,
          (raised, calls))
raised, calls = seed_against("https://brain.vexa.ai", stand_env="https://build.example:8443")
check("seed.py against brain.vexa.ai, the launcher's env naming another stand: refused before any call",
      isinstance(raised, SystemExit) and "is not a stand" in str(raised) and calls == [], (raised, calls))
raised, calls = seed_against("https://build.example:8443", stand_env="https://build.example:8443")
check("seed.py against the origin its launcher exported: let through",
      calls and calls[0].startswith("https://build.example:8443/"), (raised, calls))
raised, calls = seed_against("http://127.0.0.1:18640")
check("seed.py against loopback, no env: let through", calls and calls[0].startswith("http://127.0.0.1:18640/"), (raised, calls))

for origin in ("https://brain.vexa.ai", "https://vexa.ai", "https://a.b.vexa.ai:8443", "https://BRAIN.VEXA.AI."):
    check("is_stand(%s) is False even when $%s names it" % (origin, STAND_ENV),
          stand_named(origin, origin) is False)
check("is_stand: a host merely ending in vexa.ai (notvexa.ai) is judged as any other",
      stand_named("https://notvexa.ai", "https://notvexa.ai") is True and not stand_named("https://notvexa.ai", ""))
raised, calls = seed_against("https://brain.vexa.ai", stand_env="https://brain.vexa.ai")
check("seed.py against brain.vexa.ai with the env naming brain.vexa.ai itself: refused before any call",
      isinstance(raised, SystemExit) and "is not a stand" in str(raised) and calls == [], (raised, calls))


def written_when(**looked):
    """how many writes seed.install_packages() sends when the brain's look answers `looked`, the rest of it empty"""
    import types
    writes = []
    answer = types.SimpleNamespace(**{"in_the_way": [], "changes": [], "access": [], "marked": [], "digest": "d", **looked})
    fake_send = types.SimpleNamespace(HttpBrain=lambda *a, **k: "brain", look=lambda brain, changes: answer,
                                      write=lambda brain, changes, digest: writes.append(digest),
                                      Refused=Exception, NoAnswer=Exception)
    fake_install = types.SimpleNamespace(changes_for=lambda *a: [types.SimpleNamespace(package="base", version="1")])

    def ask(seed):
        seed.send, seed.install = fake_send, fake_install
        seed.install_packages()
        return len(writes)
    return seed_against("http://127.0.0.1:18640", ask=ask)


for looked, want in ((dict(), 0), (dict(changes=["a"]), 1), (dict(access=["a"]), 1), (dict(marked=["a"]), 1)):
    got = written_when(**looked)
    check("seed.py writes %d time(s) when the look answers %s, as `pkg install` does" % (want, looked or "nothing"), got == want, got)

print("%d failed" % failures)
sys.exit(1 if failures else 0)
