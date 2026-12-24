"""python3 installer/pkg/tests/core_cap_test.py · pkg reads the condition cap from the core it builds against: the constant
MAX_CONDITIONS where the core has it, 16 for a core from before it (this core's automations.py with the number written in place)."""
import importlib.util
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN  # noqa: F401  (pkg importable)

from pkg.load import core_max_conditions, core_automations

REPO = OPEN                                              # core/ beside pkg/
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def module_at(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


with tempfile.TemporaryDirectory() as d:
    old = os.path.join(d, "automations.py")
    with open(os.path.join(REPO, "core", "api", "automations.py"), encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"(?m)^MAX_CONDITIONS = 16\b.*\n", "", text)
    with open(old, "w", encoding="utf-8") as f:
        f.write(re.sub(r"\bMAX_CONDITIONS\b", "16", text))
    sys.path.insert(0, os.path.join(REPO, "core", "api"))   # its own imports, from this checkout's core/api
    old_core = module_at(old, "automations_old")
    check("the older core names no MAX_CONDITIONS", not hasattr(old_core, "MAX_CONDITIONS"))
    check("against the older core the cap is 16", core_max_conditions(old_core) == 16, core_max_conditions(old_core))
    w = lambda n: {"all": [{"path": "record.x", "op": "exists"}] * n}
    check("...and that core itself takes 16 and refuses 17", old_core.check_where(w(16)) is None and old_core.check_where(w(17)))

new_core = module_at(os.path.join(REPO, "core", "api", "automations.py"), "automations_new")   # this commit's core
check("the new core names MAX_CONDITIONS", getattr(new_core, "MAX_CONDITIONS", None) == 16)
new_core.MAX_CONDITIONS = 7
check("against the new core the cap comes from its constant", core_max_conditions(new_core) == 7, core_max_conditions(new_core))
pinned = core_automations()
check("the pinned core (corepath) gives its own cap", core_max_conditions() == getattr(pinned, "MAX_CONDITIONS", 16))

print("all passed" if not failures else "%d failed" % failures)
sys.exit(failures > 0)
