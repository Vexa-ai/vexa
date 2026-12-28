"""python3 installer/pkg/tests/core_cap_test.py · a package is held at build time to the condition cap of the core it builds against:
what that core takes, the installer takes, and what it refuses is refused before an install meets it."""
import sys

import where  # noqa: F401  (makes `import pkg` work)
from pkg.read import core_max_conditions, core_automations

core = core_automations()
conditions = lambda n: {"all": [{"path": "record.x", "op": "exists"}] * n}
failed = [name for name, ok in (
    ("the installer's cap is the core's own", core_max_conditions() == core.MAX_CONDITIONS),
    ("a list of as many conditions as the cap is taken", core.check_where(conditions(core.MAX_CONDITIONS)) is None),
    ("one more is refused", bool(core.check_where(conditions(core.MAX_CONDITIONS + 1)))),
) if not ok]
print("\n".join("FAIL " + name for name in failed) or "all passed")
sys.exit(1 if failed else 0)
