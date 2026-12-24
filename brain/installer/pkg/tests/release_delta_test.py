"""release bodies kept against a base (install.release_body, installed_files): only what differs is written, read back whole"""
import json
import os, sys

import where  # noqa: F401  (makes `import pkg` work)
from pkg import install
from pkg.load import Refused

failures = 0


def check(what, ok, got=None):
    global failures
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else " %r" % (got,)))
    failures += not ok


class B:
    def __init__(self):
        self.held = {}

    def read(self, key):
        body = self.held.get(key)
        return None if body is None else {"id": key, "rev": 1, "body": json.dumps(body)}


def manifest(v, digest):
    return {"package": "Demo", "version": v, "digest": digest, "uses": {}, "types": [], "names": {}, "parts": []}


big = "x" * 10000
v1 = {"package.py": b"P1", "ui/a.js": big.encode(), "ui/b.js": (big + "b").encode(), "ui/c.css": b"c1"}
v2 = dict(v1, **{"package.py": b"P2", "ui/c.css": b"c2"})
brain = B()
first = install.release_body(manifest("1", "d1"), v1, brain)
check("no release installed: the files whole", "base" not in first and set(first["files"]) == set(v1))
brain.held["release:Demo@1"] = first
brain.held["installed:demo"] = {"package": "Demo", "release": "Demo@1", "digest": "d1"}
second = install.release_body(manifest("2", "d2"), v2, brain)
check("the next: only what differs (and package.py), the rest by sha256 against the whole one",
      second.get("base") == "release:Demo@1" and set(second["files"]) == {"package.py", "ui/c.css"}
      and set(second["same"]) == {"ui/a.js", "ui/b.js"}, second.get("files", {}).keys())
brain.held["release:Demo@2"] = second
brain.held["installed:demo"] = {"package": "Demo", "release": "Demo@2", "digest": "d2"}
check("read back whole, as installed", install.installed_files(brain, "demo") == v2)
v3 = dict(v2, **{"package.py": b"P3"})
third = install.release_body(manifest("3", "d3"), v3, brain)
check("kept against the whole one, never a chain", third.get("base") == "release:Demo@1")
v4 = {p: (c + b"!") for p, c in v3.items()}
fourth = install.release_body(manifest("4", "d4"), v4, brain)
check("more than half differs: whole again", "base" not in fourth and set(fourth["files"]) == set(v4))
os.environ["PKG_RELEASE_WHOLE"] = "other, DEMO"
whole = install.release_body(manifest("3", "d3"), v3, brain)
del os.environ["PKG_RELEASE_WHOLE"]
check("PKG_RELEASE_WHOLE names it: whole, no base", "base" not in whole and "same" not in whole and set(whole["files"]) == set(v3))
os.environ["PKG_RELEASE_WHOLE"] = "other"
check("PKG_RELEASE_WHOLE names another: kept against its base", install.release_body(manifest("3", "d3"), v3, brain).get("base") == "release:Demo@1")
del os.environ["PKG_RELEASE_WHOLE"]
bad = json.loads(json.dumps(second))
bad["same"]["ui/a.js"] = "0" * 64
brain.held["release:Demo@2"] = bad
try:
    install.installed_files(brain, "demo")
    check("a «same» file whose sha256 differs is refused", False)
except Refused:
    check("a «same» file whose sha256 differs is refused", True)
brain.held["release:Demo@2"] = second
brain.held["release:Demo@1"] = dict(first, base="release:Demo@0")
try:
    install.installed_files(brain, "demo")
    check("a base that is not whole is refused", False)
except Refused:
    check("a base that is not whole is refused", True)

for why, change in (("a base of another package", {"base": "release:Other@1"}),
                    ("a path both kept and named same", {"same": dict(second["same"], **{"package.py": "0" * 64})})):
    brain.held["release:Demo@1"] = first
    brain.held["release:Demo@2"] = dict(second, **change)
    try:
        install.installed_files(brain, "demo")
        check("%s is refused" % why, False)
    except Refused:
        check("%s is refused" % why, True)

leaks = install.release_leaks({"package.py": b"x = 'ana@acme.example', 'b@x.test', 'c@example.com', 'd@sub.example.org', 'e@vexa.ai'".decode(),
                                "practices/a.md": "write to mark@realco.com or Mark@RealCo.com, see linkedin.com/in/ana"})
check("release_leaks: reserved domains and vexa.ai pass, a real domain is named once, a profile link is not an email",
      leaks == ["practices/a.md: an email on realco.com"], leaks)
try:
    install.release_body(manifest("9", "d9"), {"package.py": b"P", "ui/x.js": b"// ask sam@bigco.com"}, None)
    check("a release with a real email is refused", False)
except Refused as e:
    check("a release with a real email is refused, naming file and domain", "ui/x.js: an email on bigco.com" in str(e), str(e))

ALL = install.EVERYONE
class G(B):
    """a brain whose releases carry grants, as thin_read keeps them"""
    def __init__(self):
        super().__init__(); self.grants = {}
    def get(self, record_id):                        # as wire's: by id, with its grants (read answers id, rev and body only)
        r = super().read(record_id)
        return r and dict(r, grants=self.grants.get(record_id, []))
    def of_kind_where(self, kind, where):
        assert kind == "PackageRelease" and where["all"][0]["value"] == "Demo", where
        return [self.get(k) for k in sorted(self.held) if k.startswith("release:")]
g = G()
for v in ("1", "2", "3"):
    g.held["release:Demo@" + v] = {"kind": "PackageRelease", "package": "Demo", "version": v}
    g.grants["release:Demo@" + v] = [{"holder": ALL, "kind": "see"}]
g.held["release:Other@1"] = {"kind": "PackageRelease", "package": "Other", "version": "1"}
g.grants["release:Other@1"] = [{"holder": ALL, "kind": "see"}]
g.held["installed:demo"] = {"package": "Demo", "release": "Demo@3"}
rep = {}
ops = install.unpublish_superseded(g, manifest("4", "d4"), ["release:Demo@4", None], rep)
check("unpublish: only the release it replaces loses «all»'s see",
      ops == [{"op": "unlink", "src": ALL, "dst": "release:Demo@3", "kind": "see"}] and rep == {"unpublished": ["release:Demo@3"]}, (ops, rep))
check("unpublish: the replaced one kept when it is the new one's base",
      install.unpublish_superseded(g, manifest("4", "d4"), ["release:Demo@4", "release:Demo@3"], {}) == [])
g.grants["release:Demo@3"] = [{"holder": ALL, "kind": "see", "until": "2026-12-17T00:00:00Z"}]
check("unpublish: an ended see gives no op", install.unpublish_superseded(g, manifest("4", "d4"), ["release:Demo@4"], {}) == [])
os.environ["PKG_UNPUBLISH_ALL"] = "demo"
ops = install.unpublish_superseded(g, manifest("4", "d4"), ["release:Demo@4", "release:Demo@2"], {})
del os.environ["PKG_UNPUBLISH_ALL"]
check("PKG_UNPUBLISH_ALL: every older release with a live see, never the base, never another package",
      [o["dst"] for o in ops] == ["release:Demo@1"], ops)

g.grants["release:Demo@3"] = [{"holder": ALL, "kind": "see"}]
g.held["installed:demo"] = {"package": "Demo", "release": "Demo@3"}
check("same version again, no sweep: nothing (the installed one is this one)",
      install.unpublish_superseded(g, manifest("3", "d3"), ["release:Demo@3", None], {}) == [])
os.environ["PKG_UNPUBLISH_ALL"] = "Demo"
ops = install.unpublish_superseded(g, manifest("3", "d3"), ["release:Demo@3", "release:Demo@2"], {})
del os.environ["PKG_UNPUBLISH_ALL"]
check("same version again with the sweep: the older ones but its base", [o["dst"] for o in ops] == ["release:Demo@1"], ops)

# a reinstall of an older version, after a newer install ended "all"'s see on it and its base: both get it back
g.grants["release:Demo@2"] = []
g.grants["release:Demo@1"] = [{"holder": ALL, "kind": "see", "until": "2026-12-17T10:00:00Z"}]
rep = {}
ops = install.republish(g, ["release:Demo@2", "release:Demo@1", None], rep)
check("republish: the reused release and its base get «all»'s see back, said under «republished»",
      ops == [{"op": "link", "src": ALL, "dst": "release:Demo@2", "kind": "see"}, {"op": "link", "src": ALL, "dst": "release:Demo@1", "kind": "see"}]
      and rep == {"republished": ["release:Demo@2", "release:Demo@1"]}, (ops, rep))
g.grants["release:Demo@2"] = [{"holder": ALL, "kind": "see"}]
check("republish: one still seen by «all» gives no op", install.republish(g, ["release:Demo@2"], {}) == [])

# the sweep's lean read (LiveBrain.release_sees): ids, versions and grants only; a release whose version was not read is skipped
class S(G):
    def release_sees(self, package):
        return [{"id": k, "version": (None if k == "release:Demo@3" else self.held[k]["version"]), "grants": self.grants.get(k, [])}
                for k in sorted(self.held) if k.startswith("release:") and self.held[k]["package"] == package]
s = S(); s.held, s.grants = g.held, g.grants
s.grants["release:Demo@1"] = [{"holder": ALL, "kind": "see"}]
s.grants["release:Demo@3"] = [{"holder": ALL, "kind": "see"}]
os.environ["PKG_UNPUBLISH_ALL"] = "Demo"
rep = {}
ops = install.unpublish_superseded(s, manifest("4", "d4"), ["release:Demo@4", "release:Demo@2"], rep)
del os.environ["PKG_UNPUBLISH_ALL"]
check("release_sees sweep: the older one with a live see, never the base, never one whose version was not read (reported)",
      [o["dst"] for o in ops] == ["release:Demo@1"] and rep.get("unpublish_unread") == ["release:Demo@3"], (ops, rep))

print("release_delta: %d failed" % failures)
sys.exit(1 if failures else 0)
