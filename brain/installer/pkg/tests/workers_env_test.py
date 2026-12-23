"""python3 installer/pkg/tests/workers_env_test.py · VEXA_PKG_WORKERS sets how many records pkg reads at once (1..16, else 8)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (makes `import pkg` work)
from pkg import wire

ROWS = []
for env, want in (({}, 8), ({"VEXA_PKG_WORKERS": "2"}, 2), ({"VEXA_PKG_WORKERS": "16"}, 16), ({"VEXA_PKG_WORKERS": "0"}, 8),
                  ({"VEXA_PKG_WORKERS": "17"}, 8), ({"VEXA_PKG_WORKERS": "-1"}, 8), ({"VEXA_PKG_WORKERS": "two"}, 8), ({"VEXA_PKG_WORKERS": ""}, 8)):
    got = wire.workers_from_env(env); ROWS.append(got == want)
    print(("ok   " if got == want else "FAIL ") + "%r -> %d" % (env, got))
print("workers env: %s" % ("all hold" if all(ROWS) else "%d FAILED" % ROWS.count(False)))
sys.exit(0 if all(ROWS) else 1)
