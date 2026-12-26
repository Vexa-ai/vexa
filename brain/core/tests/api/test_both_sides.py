"""What the API asks of the database, and what the Shell's page asks of the API, are in the contract of the side that answers. Offline.

  python3 core/tests/api/test_both_sides.py"""

import ast
import glob
import json
import os
import re
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, BRAIN)
from core.tests.client import Checks

C = Checks()


def words(path):
    """The string constants of a Python file, its descriptions left out."""
    tree = ast.parse(open(path).read())
    said = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in said]


MAY = os.path.join(BRAIN, "core", "sql", "api_may.json")


def answered():
    """The names the database lets the API call: its functions, and the tables whose names begin alike. None where the list is not there."""
    if not os.path.exists(MAY): return None
    said = json.load(open(MAY))
    return {k.split("(")[0] for k in said["functions"]} | set(said["tables"])


# a function the API only looks for is one it can do without
LOOKED_FOR = re.compile(r"to_regprocedure\('public\.(core_\w+)\(")
called, looked_for = {}, set()
for path in sorted(glob.glob(os.path.join(BRAIN, "core", "api", "**", "*.py"), recursive=True)):
    for text in words(path):
        looked_for |= set(LOOKED_FOR.findall(text))
        for name in re.findall(r"\b(core_[a-z_0-9]+)\s*\(", text): called.setdefault(name, os.path.relpath(path, BRAIN))
may = answered()
C.add("the API's statements call the database", len(called) > 50, len(called))
if may is None: print("not checked: the functions they call, since core/sql/api_may.json is not in this tree")
else:
    more = {n: p for n, p in called.items() if n not in may and n not in looked_for}
    C.add("each function they call is one the database lets the API call", not more, more)

shell = next(p for p in (os.path.join(BRAIN, "packages", n, "ui") for n in ("shell", "1_shell")) if os.path.isdir(p))
paths = [p.split("{")[0].rstrip("/") for p in json.load(open(os.path.join(BRAIN, "shared", "contracts", "api.v1", "routes.schema.json")))["paths"]]
asked = {m.rstrip("/") for f in glob.glob(os.path.join(shell, "**", "*.js"), recursive=True) for m in re.findall(r"[\"'`](/v1/[a-z_/-]+)", open(f).read())}
C.add("the Shell's page asks the API", len(asked) > 2, sorted(asked))
C.add("each path it asks is in the API's contract", not [a for a in asked if a not in paths], [a for a in asked if a not in paths])

C.done("the database and the API each answer what is asked of them")
