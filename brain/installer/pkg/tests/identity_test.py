"""Package(identity=...): a package's automations run as an identity the running brain already has, adopted in place.
Run: python3 installer/pkg/tests/identity_test.py"""
import json, os, re, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401
from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.load import Refused
from pkg.corepath import packages_root

HERE = os.path.dirname(os.path.abspath(__file__))
ADOPT = "automation-identity:acb15b69-53f5-87d7-a00e-577dbd9a9474"
ROWS = []
def check(name, ok, detail=""):
    ROWS.append(ok); print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  · %s" % str(detail)[:300]))

def compiled(identity):
    d = tempfile.mkdtemp()
    shutil.copytree(os.path.join(HERE, "packages"), os.path.join(d, "packages"))
    p = os.path.join(d, "packages", "1_feed", "package.py"); t = open(p).read()
    if identity is not None:
        t = re.sub(r"package = Package\(([^\n]*)\)", lambda m: "package = Package(%s, identity=%r)" % (m.group(1), identity), t, count=1)
        open(p, "w").write(t)
    try:
        return compile_package(from_disk(packages_root(), os.path.join(d, "packages")), "feed")
    finally:
        shutil.rmtree(d)

def runs_as(parts):
    return {json.loads(v)["run_as"] for k, v in parts.items() if k.startswith("automations/") and not k.endswith(".seed.json")}

plain = compiled(None)
check("without identity: the package's own identity, at its anchor", runs_as(plain) == {"@identity:automations:feed"}, runs_as(plain))
check("without identity: identity.json at automation-identity:@seed:automations:feed",
      json.loads(plain["identity.json.seed.json"])["key"] == "automation-identity:@seed:automations:feed")

a = compiled(ADOPT)
check("adopted: every automation runs as the adopted identity", runs_as(a) == {"@seed:" + ADOPT}, runs_as(a))
ident, iseed = json.loads(a["identity.json"]), json.loads(a["identity.json.seed.json"])
check("adopted: identity.json is written at the adopted key", iseed["key"] == ADOPT, iseed)
check("adopted: its automation stays the one it was made for", ident["automation"] == ADOPT.split(":", 1)[1], ident)
check("adopted: shared lists every automation of the package", ident["shared"] and all(s.startswith("@seed:automation:feed/") for s in ident["shared"]), ident)
text = lambda parts: "\n".join(v.decode() if isinstance(v, bytes) else v for v in parts.values())
holders = [k for k, v in plain.items() if '"@identity:automations:feed"' in (v.decode() if isinstance(v, bytes) else v) and not k.startswith(("automations/", "collections/"))]
check("adopted: what held the package's own identity now holds the adopted one, and no new anchor is named anywhere",
      holders and all("@seed:" + ADOPT in (a[k].decode() if isinstance(a[k], bytes) else a[k]) for k in holders)
      and "automations:feed" not in text(a).replace("automation:feed/", ""), holders)
for bad in ("automation-identity:nope", "f79d8f5b-c29e-862d-8413-30a78b2c73a1", 3):
    try: compiled(bad); check("refused identity %r" % (bad,), False)
    except Refused: check("refused identity %r" % (bad,), True)
print("identity: %d failed" % ROWS.count(False)); sys.exit(1 if False in ROWS else 0)
