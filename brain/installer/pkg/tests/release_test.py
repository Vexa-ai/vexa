"""installer/pkg/release.py: a released copy of the installer, with no git history, installs the packages released with it or packages that
stand outside it, and only while its own files are the released ones. Run: python3 installer/pkg/tests/release_test.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.join(HERE, "..", "..")
failed = 0

# runs inside the copy: the boundary's verdict on a package folder, what the plan's cache key reads, and whether a brain runs a feature
ASK = """
import json, sys
from pkg import __main__ as pkg, hot, livecore, plancache, source
try: source.packages_only([sys.argv[1], hot.HERE]); said = ""
except source.NotMain as e: said = str(e)
class Brain:
    def read(self, key): return None
    def sid(self, key): return key
fact = pkg.install_fact(None, Brain(), [sys.argv[1].rpartition("/")[0]], "one", {"package": "One", "version": "1.0.0", "digest": "d"})
livecore.LIVE.update(origin="https://brain.example.com", build=sys.argv[2])
print(json.dumps({"said": said, "tree": hot.tree_state(sys.argv[1], fetch=False), "head": plancache.head_of(sys.argv[1]), "fact": fact.get("op", fact),
                  "runs": livecore.runs("api/feature.py", "def feature(")}))
"""


def check(name, cond, got=None):
    global failed
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else ": %r" % (got,)))
    failed += 0 if cond else 1


with tempfile.TemporaryDirectory() as d:
    d = os.path.realpath(d)
    brain, packages = os.path.join(d, "brain"), os.path.join(d, "packages")
    one = os.path.join(packages, "1_one")
    shutil.copytree(os.path.join(INSTALLER, "pkg"), os.path.join(brain, "installer", "pkg"), ignore=shutil.ignore_patterns("tests", "__pycache__"))
    os.makedirs(os.path.join(brain, "core", "api"))
    with open(os.path.join(brain, "core", "api", "feature.py"), "w") as f:
        f.write("def feature(): pass\n")
    shipped, other = os.path.join(brain, "packages"), os.path.join(brain, "shared", "packages")     # the tree's own, and another inside it
    for folder in (packages, shipped, other):
        os.makedirs(os.path.join(folder, "1_one"))
        with open(os.path.join(folder, "1_one", "package.py"), "w") as f:
            f.write("x = 1\n")
    bare = os.path.join(d, "bin")                          # a PATH with no git on it
    os.makedirs(bare)

    def run(*args, packages=packages, path=None):
        env = dict(os.environ, PKG_PACKAGES=packages, PYTHONDONTWRITEBYTECODE="1", GIT_CEILING_DIRECTORIES=d)
        env.pop("VEXA_PKG_BASE", None)
        if path:
            env["PATH"] = path
        return subprocess.run([sys.executable, *args], cwd=os.path.join(brain, "installer"), env=env, capture_output=True, text=True)

    def ask(folder=one, build="v1", **kw):
        done = run("-c", ASK, folder, build, **kw)
        return json.loads(done.stdout) if done.returncode == 0 else {"said": done.stderr, "runs": None}

    got = ask()
    check("no git and no list: refused", "no release.json" in got["said"], got)
    done = run("-m", "pkg.release", "v1")
    check("the list is written", done.returncode == 0 and os.path.exists(os.path.join(brain, "release.json")), done.stderr)
    for words, path in (("outside a work tree", None), ("git not installed", bare)):
        got = ask(path=path)
        check(words + ": installs, with no commit to name", got["said"] == "" and got["tree"] == {"git": False} and got["head"] == "", got)
        check(words + ": the install's fact is written, its commit left empty", got["fact"].get("op") == "fact" and got["fact"]["body"]["commit"] == ""
              and got["fact"]["body"]["version"] == "1.0.0" and got["fact"]["source"].startswith("git:nogit:"), got.get("fact"))
        check(words + ": the brain of this very build runs what this core holds", got["runs"] is True, got)
        check(words + ": a brain of another build, or of none, is not said to", ask(build="v2", path=path)["runs"] is False
              and ask(build="", path=path)["runs"] is False)
    with open(os.path.join(one, "package.py"), "a") as f:
        f.write("y = 2\n")
    check("a package changed: installs", ask()["said"] == "")
    check("a folder outside the packages folder: refused", "outside the packages folder" in ask(folder=d)["said"])
    inside = os.path.join(brain, "core")
    check("a packages folder inside the tree: refused", "outside the released tree" in ask(folder=inside, packages=inside)["said"])
    linked = os.path.join(d, "linked")
    os.symlink(other, linked)
    for words, folder in (("another folder of packages inside the tree", other), ("a link outside that leads to one", linked)):
        check(words + ": refused", "outside the released tree" in ask(folder=os.path.join(folder, "1_one"), packages=folder)["said"])
    mine = dict(folder=os.path.join(shipped, "1_one"), packages=shipped)
    for words, path in (("outside a work tree", None), ("git not installed", bare)):
        check(words + ": the tree's own packages folder installs", ask(path=path, **mine)["said"] == "")
    with open(os.path.join(shipped, "1_one", "package.py"), "a") as f:
        f.write("y = 2\n")
    check("a package of the tree changed: refused by name", "packages/1_one/package.py" in ask(**mine)["said"])
    os.rename(shipped, os.path.join(d, "kept"))
    os.symlink(os.path.join("shared", "packages"), shipped)
    check("the tree's own packages folder made a link: refused", "differ from the release" in ask(**mine)["said"])
    done = run("-m", "pkg.release", "v1")
    check("and released as a link to another folder inside: refused", done.returncode == 0 and "outside the released tree" in ask(**mine)["said"])
    os.remove(shipped)
    os.rename(os.path.join(d, "kept"), shipped)
    with open(os.path.join(shipped, "1_one", "package.py"), "w") as f:
        f.write("x = 1\n")
    check("and put back: installs", run("-m", "pkg.release", "v1").returncode == 0 and ask(**mine)["said"] == "")
    check("a packages folder that holds the tree: refused", "PKG_PACKAGES" in ask(packages=d)["said"])

    feature = os.path.join(brain, "core", "api", "feature.py")
    stray = os.path.join(brain, "installer", "pkg", "stray.py")
    with open(feature, "a") as f:
        f.write("# edited\n")
    check("a file of the tree edited: refused by name", "core/api/feature.py" in ask()["said"])
    check("and with the tree's own packages folder too", "core/api/feature.py" in ask(**mine)["said"])
    with open(feature, "w") as f:
        f.write("def feature(): pass\n")
    check("and put back: installs", ask()["said"] == "")
    with open(stray, "w") as f:
        f.write("")
    check("a file added: refused by name", "installer/pkg/stray.py" in ask()["said"])
    os.remove(stray)
    os.symlink(d, os.path.join(brain, "installer", "pkg", "link"))
    check("a link to a folder added: refused by name", "installer/pkg/link" in ask()["said"])
    os.remove(os.path.join(brain, "installer", "pkg", "link"))
    os.remove(feature)
    check("a file gone: refused by name", "core/api/feature.py" in ask()["said"])
    with open(os.path.join(brain, "release.json"), "w") as f:
        f.write("[]")
    check("a list that is none: refused", "not a release list" in ask()["said"])

    g = lambda *a: subprocess.run(["git", "-C", brain, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
    g("init", "-q", "-b", "main")
    done = run("-m", "pkg.release", "v1")
    check("in a git work tree no list is written", done.returncode != 0 and "git work tree" in done.stderr, done.stderr)
    check("and a list there does not stand in for its history", ask()["said"].startswith("git "), ask())

print("release: %d failed" % failed)
sys.exit(1 if failed else 0)
