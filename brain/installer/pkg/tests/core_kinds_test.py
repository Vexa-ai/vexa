"""python3 installer/pkg/tests/core_kinds_test.py · the installer reads the core's own record kinds from the one list the core keeps
(core/api/records/kinds.py), and its answer is that list: a name the core only borrows from it elsewhere never stops an install."""
import ast, os, sys

import where  # noqa: F401  (makes `import pkg` work)
from pkg.corepath import core_kinds, core_path

with open(core_path("api", "records", "kinds.py"), encoding="utf-8") as f:
    listed = next(frozenset(ast.literal_eval(n.value.args[0])) for n in ast.parse(f.read()).body
                  if isinstance(n, ast.Assign) and [getattr(t, "id", None) for t in n.targets] == ["CORE_KINDS"])
try: kinds, why = core_kinds(), ""
except Exception as e: kinds, why = frozenset(), "%s: %s" % (type(e).__name__, e)
failed = [name for name, ok in (
    ("the core's kinds are read %s" % why, not why),
    ("they are the core's one list and the installer's own", kinds == listed | {"Mapping", "GlobalDeclaration", "LinkKinds", "Node", "Connection"}),
) if not ok]
print("\n".join("FAIL " + name for name in failed) or "all passed")
sys.exit(1 if failed else 0)
