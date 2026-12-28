"""python3 installer/pkg/tests/used_range_test.py · a used package is checked against the range the using package declares.

Sample uses Shell in the range its package.py declares. The brain's installed Shell is what counts: a newer Shell on the author's disk inside that range is fine,
and Sample compiles against the installed release (what the brain runs), not those newer sources. A Shell outside the range, or
none, is refused by name.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES, used_range

from pkg.read import from_disk
from pkg.install.versions import satisfies, with_version
from pkg.read import Refused
from pkg.words import read_package as load
from in_memory import brain_with, look, put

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
check("^1.0 admits 1.42.7", satisfies("1.42.7", "^1.0"))
check("^0.30.6 admits 0.30.9, not 0.31.0", satisfies("0.30.9", "^0.30.6") and not satisfies("0.31.0", "^0.30.6"))
check("a bare version admits itself only", satisfies("1.2.3", "1.2.3") and not satisfies("1.2.4", "1.2.3"))
check("a range of another form is refused", "a range is" in (refusal(lambda: satisfies("1.0.0", ">=1.0")) or ""))

# ── not installed ──────────────────────────────────────────────────────────────────────────────────────────────────────────

brain = brain_with("base")
check("Sample with no Shell installed is refused by name", refusal(lambda: look(brain, SOURCES, "sample")) == "Sample uses Shell %s, this brain has none" % RANGE)

# ── in range, with newer sources ───────────────────────────────────────────────────────────────────────────────────────────

put(brain, SOURCES, "shell")
have = brain.read("installed:shell")["version"]
major, minor, patch = map(int, have.split("."))
newer = "%d.%d.0" % (major, minor + 1)


def ahead(folder):
    """the author's disk, with a Shell one minor ahead of the installed one"""
    files = SOURCES(folder)
    if folder != "shell":
        return files
    return dict(with_version(files, newer), **{"ui/shell.css": files["ui/shell.css"] + b"/* newer */"})


def digest(brain, sources):
    """of the release of Sample that would come into force"""
    (change,), _ = look(brain, sources, "sample")
    return next(one["body"]["digest"] for one in change.records if one["body"]["kind"] == "PackageRelease")


check("the disk's Shell is ahead of the brain's", load("shell", ahead("shell")).line["version"] == newer != have)
check("Sample installs while the disk's Shell is newer but the brain's is inside " + RANGE + ", and compiles to what it would against the installed release",
      digest(brain, ahead) == digest(brain, SOURCES))

# ── out of range ───────────────────────────────────────────────────────────────────────────────────────────────────────────

check("Sample's range admits the brain's Shell", satisfies(have, RANGE), (RANGE, have))
beyond = with_uses("sample", '"Shell": "%s"' % RANGE, '"Shell": "^%d.0"' % (major + 1))
check("Sample asking for a Shell above the brain's is refused by name",
      refusal(lambda: look(brain, beyond, "sample")) == "Sample uses Shell ^%d.0, this brain has %s" % (major + 1, have))

check("a version that is not numbers is refused, not a crash", "a version is" in (refusal(lambda: satisfies("1.x", "^1.0")) or ""))
check("a bare range pads like a caret one: 1.2 admits 1.2.0", satisfies("1.2.0", "1.2") and satisfies("1.2", "1.2.0"))


# ── a release kept without its modules: the folder stands in only when it makes that very release ──────────────────────────
MODULES = {"package.py": b"""\"\"\"Notes.\"\"\"
from pkg import Package
from .models import note
package = Package("Notes", "1.0.0", uses={"Base": "^1.0"})
""", "models/note.py": b"""from pkg import Field, Node, Access
from base import TheGroup


class Note(Node):
    \"\"\"a note\"\"\"
    text = Field(max=40)
    access = Access(see=TheGroup, change=TheGroup)
"""}
USER = {"package.py": b"""\"\"\"User of Notes.\"\"\"
from pkg import Ref, Node, Access, Package
from base import TheGroup
from notes import Note


class Remark(Node):
    \"\"\"a remark\"\"\"
    note = Ref(Note)
    access = Access(see=TheGroup, change=TheGroup)


package = Package("Remarks", "1.0.0", uses={"Base": "^1.0", "Notes": "^1.0"})
"""}


def two(notes=MODULES):
    def sources(folder):
        return {"notes": notes, "remarks": USER}.get(folder) or SOURCES(folder)
    sources.names = lambda: ["notes", "remarks"]
    return sources


def rewrite(brain, key, change):
    """a kept record's body changed in place, as if the brain held it so"""
    record = brain.records[brain.sid(key)]
    body = json.loads(record["body"])
    change(body)
    record["body"] = json.dumps(body)


def lacking():
    """a brain whose release of Notes is kept without its module"""
    brain = brain_with("base")
    put(brain, two(), "notes")
    kept = [path for path in brain.read("release:Notes@1.0.0")["files"] if path.endswith("models/note.py")]
    assert kept
    rewrite(brain, "release:Notes@1.0.0", lambda body: body["files"].pop(kept[0]))
    return brain


result = refusal(lambda: look(lacking(), two(), "remarks"))
check("stand-in: a folder that makes the installed release stands in", result is None, result)
edited = dict(MODULES, **{"models/note.py": MODULES["models/note.py"].replace(b"max=40", b"max=41")})
result = refusal(lambda: look(lacking(), two(edited), "remarks")) or ""
check("stand-in: a folder that makes another release is refused by name",
      result.startswith("this brain has Notes 1.0.0, whose release lacks models/note.py"), result)
nodigest = lacking()
rewrite(nodigest, "installed:notes", lambda body: body.pop("digest"))
result = refusal(lambda: look(nodigest, two(), "remarks")) or ""
check("an Installed record with no digest is refused", "is not the release that is in force" in result, result)


# ── a package in force that uses the one coming: the new version must stay inside its range ──────────────────────────────

def notes_at(version, line=b"max=40", remarks=USER):
    """Notes at another version, and Remarks as given"""
    notes = dict(MODULES, **{"package.py": MODULES["package.py"].replace(b'"1.0.0"', b'"%s"' % version.encode()),
                             "models/note.py": MODULES["models/note.py"].replace(b"max=40", line)})

    def sources(folder):
        return {"notes": notes, "remarks": remarks}.get(folder) or SOURCES(folder)
    sources.names = lambda: ["notes", "remarks"]
    return sources


from pkg import install                                                          # noqa: E402
from in_memory import folder_of                                                # noqa: E402


def users_in_force():
    brain = brain_with("base")
    put(brain, two(), "notes", "remarks")
    return brain


brain = users_in_force()
result = refusal(lambda: look(brain, notes_at("2.0.0"), "notes")) or ""
check("Notes 2.0.0 is refused while Remarks, in force, uses Notes ^1.0", result == "Remarks uses Notes ^1.0, and Notes 2.0.0 is outside it: "
      "install Remarks with a range that holds it in the same request, or end Remarks first, or name it in --outside-range", result)
with folder_of(notes_at("2.0.0"), ["notes"]) as folder:
    named = install.changes_for("install", ["notes"], brain, [folder], outside_range=["remarks"])
said = [note for one in named for note in one.notes if "outside it" in note]
check("named in --outside-range, Remarks is left using Notes outside its range, and that is said", [one.version for one in named] == ["2.0.0"]
      and said == ["Remarks uses Notes ^1.0, and Notes 2.0.0 is outside it: install Remarks with a range that holds it in the same request, "
                   "or end Remarks first"], said)
result = refusal(lambda: look(brain, notes_at("1.1.0", b"max=41"), "notes"))
check("Notes 1.1.0, inside Remarks' range, goes", result is None, result)
wider = dict(USER, **{"package.py": USER["package.py"].replace(b'"Notes": "^1.0"', b'"Notes": "^2.0"')})
result = refusal(lambda: look(brain, notes_at("2.0.0", remarks=wider), "notes", "remarks"))
check("Notes 2.0.0 goes when Remarks comes in the same request with a range that holds it", result is None, result)
brain = users_in_force()
held_read = brain.read
brain.read = lambda key, ended=False, here=False: None if key == "release:Remarks@1.0.0" else held_read(key, ended)   # a release it does not give back
result = refusal(lambda: look(brain, notes_at("1.1.0", b"max=41"), "notes")) or ""
check("a package in force whose release cannot be read is refused by name, not taken as using nothing",
      result == "Remarks is in force as Remarks@1.0.0, whose release this brain does not give back: which range it uses the coming packages "
                "by is not known; name it in --outside-range to go on", result)
with folder_of(notes_at("1.1.0", b"max=41"), ["notes"]) as folder:
    named = install.changes_for("install", ["notes"], brain, [folder], outside_range=["Remarks"])
check("named in --outside-range, it goes, and that is said", [n for one in named for n in one.notes if "does not give back" in n]
      == ["Remarks is in force as Remarks@1.0.0, whose release this brain does not give back: which range it uses the coming packages by is not known"],
      [one.notes for one in named])
exact = dict(USER, **{"package.py": USER["package.py"].replace(b'"Notes": "^1.0"', b'"Notes": "1.1.0"')})
brain = brain_with("base")
put(brain, two(), "notes")
put(brain, notes_at("1.1.0", b"max=41", remarks=exact), "notes", "remarks")
with folder_of(two(), ["notes"]) as folder:
    back = install.changes_for("back", ["notes@1.0.0"], brain, [folder])
said = [note for one in back for note in one.notes]
check("going back is never held by a user's range: Notes comes back as 1.1.1 though Remarks asks for 1.1.0 exactly, and that is said",
      [one.version for one in back] == ["1.1.1"] and said == ["Remarks uses Notes 1.1.0, and Notes 1.1.1 is outside it: "
                                                             "install Remarks with a range that holds it in the same request, or end Remarks first"], said)

sys.exit(1 if failures else 0)
