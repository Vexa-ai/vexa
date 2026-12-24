"""python3 installer/pkg/tests/used_range_test.py · a used package is checked against the range the using package declares.

Sample uses Shell in the range its package.py declares. The brain's installed Shell is what counts: a newer Shell on the author's disk inside that range is fine,
and Sample compiles against the installed release (what the brain runs), not those newer sources. A Shell outside the range, or
none, is refused by name.
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES, used_range

import pkg.install
from pkg.disk import from_disk
from pkg.install import plan, satisfies, with_version
from pkg.load import Refused, load
from fake import FakeBrain

SOURCES = from_disk(PACKAGES, SAMPLES)
RANGE = used_range("sample", "Shell")   # the range Sample's package.py declares, never typed here
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def refusal(run):
    try:
        run()
        return None
    except Refused as e:
        return str(e)


def install(brain, name, sources=SOURCES):
    result = plan(name, sources(name), brain, deps=sources)
    brain.apply(result["ops"])
    return result


def with_uses(name, old, new):
    """the sources with one package's uses changed"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != name:
            return files
        assert old.encode() in files["package.py"], old
        return dict(files, **{"package.py": files["package.py"].replace(old.encode(), new.encode(), 1)})
    return sources


# ── the range ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

check("^1.60.0 admits 1.60.0 and 1.61.3", satisfies("1.60.0", "^1.60.0") and satisfies("1.61.3", "^1.60.0"))
check("^1.60.0 admits neither 1.59.9 nor 2.0.0", not satisfies("1.59.9", "^1.60.0") and not satisfies("2.0.0", "^1.60.0"))
check("^1.0 admits 1.99.27", satisfies("1.99.27", "^1.0"))
check("^0.30.6 admits 0.30.9, not 0.31.0", satisfies("0.30.9", "^0.30.6") and not satisfies("0.31.0", "^0.30.6"))
check("a bare version admits itself only", satisfies("1.2.3", "1.2.3") and not satisfies("1.2.4", "1.2.3"))
check("a range of another form is refused", "a range is" in (refusal(lambda: satisfies("1.0.0", ">=1.0")) or ""))

# ── not installed ──────────────────────────────────────────────────────────────────────────────────────────────────────────

brain = FakeBrain()
install(brain, "base")
check("Sample with no Shell installed is refused by name",
      refusal(lambda: plan("sample", SOURCES("sample"), brain, deps=SOURCES)) == "Sample uses Shell %s, this brain has none" % RANGE)

# ── in range, with newer sources ───────────────────────────────────────────────────────────────────────────────────────────

install(brain, "shell")
have = json.loads(brain.read("installed:shell")["body"])["version"]
major, minor, patch = map(int, have.split("."))
newer = "%d.%d.0" % (major, minor + 1)


def ahead(folder):
    """the author's disk, with a Shell one minor ahead of the installed one"""
    files = SOURCES(folder)
    return with_version(files, newer) if folder == "shell" else files


check("the disk's Shell is ahead of the brain's", load("shell", ahead("shell")).line["version"] == newer != have)
result = refusal(lambda: plan("sample", SOURCES("sample"), brain, deps=ahead))
check("Sample installs while the disk's Shell is newer but the brain's is inside " + RANGE, result is None, result)
against_installed = plan("sample", SOURCES("sample"), brain)               # no deps: the installed releases only
check("Sample compiles to what it would against the installed Shell release",
      plan("sample", SOURCES("sample"), brain, deps=ahead)["report"]["digest"] == against_installed["report"]["digest"])

# ── out of range ───────────────────────────────────────────────────────────────────────────────────────────────────────────

check("Sample's range admits the brain's Shell", satisfies(have, RANGE), (RANGE, have))
beyond = with_uses("sample", '"Shell": "%s"' % RANGE, '"Shell": "^%d.0"' % (major + 1))
check("Sample asking for a Shell above the brain's is refused by name",
      refusal(lambda: plan("sample", beyond("sample"), brain, deps=beyond))
      == "Sample uses Shell ^%d.0, this brain has %s" % (major + 1, have))

check("a version that is not numbers is refused, not a crash", "a version is" in (refusal(lambda: satisfies("1.x", "^1.0")) or ""))
check("a bare range pads like a caret one: 1.2 admits 1.2.0", satisfies("1.2.0", "1.2") and satisfies("1.2", "1.2.0"))

# ── a release that cannot be read back whole: the sources stand in only when they compile to its digest ──────────────────

def rewrite(brain, key, change):
    """a stored record's body changed in place, as if the brain held it so"""
    record = brain.records[brain.sid(key)]
    body = json.loads(record["body"]) if isinstance(record["body"], str) else record["body"]
    change(body)
    record["body"] = json.dumps(body)


release_key = "release:" + json.loads(brain.read("installed:shell")["body"])["release"]
dropped = sorted(path for path in json.loads(brain.read(release_key)["body"])["files"]
                 if path != "package.py" and path in SOURCES("shell"))[0]          # a source file, not a generated part
short = copy.deepcopy(brain)                     # the Shell release carries one file less than its sources: no read-back whole
rewrite(short, release_key, lambda body: body["files"].pop(dropped))


def shell_edited(folder):
    """the disk with a Shell whose sources are not the installed release"""
    files = SOURCES(folder)
    return dict(files, **{"package.py": files["package.py"] + b"\n# not that release\n"}) if folder == "shell" else files


result = refusal(lambda: plan("sample", SOURCES("sample"), copy.deepcopy(short), deps=SOURCES))
check("stand-in: sources that compile to the installed digest stand in", result is None, result)
result = refusal(lambda: plan("sample", SOURCES("sample"), copy.deepcopy(short), deps=shell_edited)) or ""
check("stand-in: sources that compile to another digest are refused by name",
      result.startswith("Sample uses Shell %s, this brain has %s, whose release lacks %s" % (RANGE, have, dropped)), result)
nodigest = copy.deepcopy(short)
rewrite(nodigest, "installed:shell", lambda body: body.pop("digest"))
result = refusal(lambda: plan("sample", SOURCES("sample"), nodigest, deps=SOURCES)) or ""
check("stand-in: an Installed record with no digest is refused", "is not the release installed:shell names" in result, result)

unchecked = pkg.install.installed_files                # past the read-back check: the stand-in's own guard must hold too
pkg.install.installed_files = lambda B, name: {p: t.encode() for p, t in json.loads(
    B.read("release:" + json.loads(B.read("installed:" + name)["body"])["release"])["body"])["files"].items()}
try:
    broken = lambda folder: dict(SOURCES(folder), **{"stray.txt": b"x"}) if folder == "shell" else SOURCES(folder)
    result = refusal(lambda: plan("sample", SOURCES("sample"), copy.deepcopy(nodigest), deps=broken)) or ""
    check("stand-in: a refused compile against an Installed record with no digest is refused, never let through",
          "are not that release" in result, result)
finally:
    pkg.install.installed_files = unchecked

sys.exit(1 if failures else 0)
