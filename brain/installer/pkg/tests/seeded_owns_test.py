"""python3 installer/pkg/tests/seeded_owns_test.py · a once-seeded record's owned fields (Seeded owns): the fields a later release still
moves, while the rest of the record is the person's. The database moves them; here is what a package may say, and what is sent.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused
from in_memory import records

fails = 0


def check(name, ok, why=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


tree = from_disk(PACKAGES, SAMPLES)
sent = records(tree, "calls")
practice = next(one for one in sent.values() if one["body"].get("kind") == "JobPractice")
check("a practice of the example Calls is sent as once, and owns its base", practice.get("once") is True and practice.get("owns") == ["base"], practice)

src = open(os.path.join(PACKAGES, "2_calls", "package.py")).read()


def bad(old, new):
    def sources(folder):
        files = tree(folder)
        return dict(files, **{"package.py": src.replace(old, new, 1).encode()}) if folder == "calls" else files
    try:
        compile_package(sources, "calls")
        return None
    except Refused as e:
        return str(e)


check("owns names fields of the body only", "owns =" in (bad('owns = ["base"]', 'owns = ["nope"]') or ""))
check("owns only with once", "owns =" in (bad('    once = True\n    owns', '    owns') or ""))
sys.exit(1 if fails else 0)
