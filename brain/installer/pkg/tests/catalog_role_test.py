"""view.catalog is read by role from the brain (UI kinds G1): the installed package whose Installed record says provides
view.catalog holds it. A package that ships provides view.catalog of its own refuses unless it holds the role or none does
yet (the first provider, or a new version of the holder, checked against its new catalog); any other package's views are
checked against the holder's installed catalog. The installed record keeps provides. No brain: the folder's own rule."""

import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg import compiler, install
from pkg.load import Refused

failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


class P:                                                   # a loaded package: only what the role reads
    def __init__(self, name, version="1.0.0", provides=None):
        self.line = {"name": name, "version": version, **({"provides": provides} if provides else {})}


def refusal(f):
    try: f(); return None
    except Refused as e: return str(e)


shell, shell2, rogue, plain = P("Shell", "2.5.0", ["view.catalog"]), P("Shell", "2.6.0", ["view.catalog"]), P("Rogue", "1.0.0", ["view.catalog"]), P("Calls")
held = lambda: shell
none = lambda: None

check("a package that uses the catalog gets the installed holder", compiler.installed_provider(plain, held) is shell)
check("a new version of the holder is checked against its own new catalog", compiler.installed_provider(shell2, held) is shell2)
check("the first provider, while none is installed, is its own", compiler.installed_provider(rogue, none) is rogue)
r = refusal(lambda: compiler.installed_provider(rogue, held))
check("another package that provides view.catalog refuses", r == "Rogue: provides view.catalog, and Shell 2.5.0 is the installed provider; one package provides it", r)
check("no holder and no provides: nothing from the brain (the folder's rule then)", compiler.installed_provider(plain, none) is None)


class B:                                                   # the brain as catalog_holder reads it
    caller = "op"

    def __init__(self, records, files=None):
        self.records, self.files = records, files or {}

    def of_kind(self, kind):
        return self.records if kind == "Installed" else []

    def read(self, key):
        if key == "installed:base":
            return {"by": "op"}
        if key.startswith("installed:") and key[10:] in self.files:
            return {"body": json.dumps({"release": key[10:] + "@1", "digest": "d"})}
        if key.startswith("release:") and key[8:-2] in self.files:
            return {"body": json.dumps({"digest": "d", "files": self.files[key[8:-2]]})}
        return None


rec = lambda pkg, provides=None, by="op", ended=False: {"by": by, "ended": ended, "body": json.dumps(
    {"kind": "Installed", "package": pkg, **({"provides": provides} if provides else {})})}
install.load = lambda folder, files: ("loaded", folder, sorted(files))

b = B([rec("Shell", ["view.catalog"]), rec("Calls")], {"shell": {"package.py": "x"}})
check("the holder is read by role from the Installed records", install.catalog_holder(b, "calls", {}) == ("loaded", "shell", ["package.py"]),
      install.catalog_holder(b, "calls", {}))
check("the holder being installed reads its own new files", install.catalog_holder(b, "shell", {"new.py": b""}) == ("loaded", "shell", ["new.py"]))
check("no record says provides: None (the Installed records before provides was kept)", install.catalog_holder(B([rec("Shell"), rec("Calls")]), "calls", {}) is None)
check("a record another identity wrote does not hold the role", install.catalog_holder(B([rec("Rogue", ["view.catalog"], by="x")]), "calls", {}) is None)
check("an ended record does not hold the role", install.catalog_holder(B([rec("Rogue", ["view.catalog"], ended=True)]), "calls", {}) is None)
r = refusal(lambda: install.catalog_holder(B([rec("Shell", ["view.catalog"]), rec("Rogue", ["view.catalog"])]), "calls", {}))
check("two holders refuse", r == "view.catalog is provided by Rogue and Shell on this brain; one package provides it", r)
r = refusal(lambda: install.catalog_holder(B([rec("Shell", ["view.catalog"])]), "calls", {}))
check("a holder whose release cannot be read refuses", r == "Shell holds view.catalog on this brain, and its installed release cannot be read", r)
check("a brain with no of_kind (no role to read): None", install.catalog_holder(object(), "calls", {}) is None)

body = install.installed_body({"package": "Shell", "version": "2.6.0", "digest": "d", "sidebar": [], "provides": ["view.catalog"]}, "Shell@2.6.0")
check("the Installed record keeps provides", body.get("provides") == ["view.catalog"], body)
body = install.installed_body({"package": "Calls", "version": "1", "digest": "d", "sidebar": []}, "Calls@1")
check("a package that provides nothing keeps no provides", "provides" not in body, body)

print("catalog_role_test:", "FAILED %d" % failed if failed else "all passed")
sys.exit(1 if failed else 0)
