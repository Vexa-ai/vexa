"""python3 installer/pkg/tests/contributions_test.py · the extension points Columns and PagePart (pkg/contributions.py): a package
(Custom) adds joined columns to another package's (App's) list and sections to its record page, compiled to records of ONE Type the Shell declares (Contribution, a slot
field), and the target never names the contributor (S3).

Fixture: tests/contrib (Shelf, the target; Extra, the contributor). The Shell declares Contribution from Shell 2.1.0 (C-4); until
the tree's Shell does, this test adds the same class to the Shell's package.py (SHELL_CONTRIBUTION), so it proves the compiler
against the Type as the Shell will declare it.

Proven: the record's shape (slot, on, part, package, layer, release), its key and its filing in the contributor's Setup; the
merged limits (the target's own and every contribution: at most 6 joined columns, each key once; each section title once),
at compile and at install against another package's live ones; every refusal by name; an upgrade that drops a contribution
ends it; pkg uninstall ends the release's contributions; a reinstall writes nothing; the target compiles the same with or
without a contributor; written_by = "install" stays Base's and the Shell's.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES, TESTS

import pkg.__main__ as pkg_main
from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.fits import fits
from pkg.hot import needs_words
from pkg.install import plan
from pkg.load import Refused
from fake import FakeBrain

CONTRIB = os.path.join(TESTS, "contrib")
DISK = from_disk(PACKAGES, SAMPLES, CONTRIB)

# The Shell's Type, as brain/packages/1_shell/package.py declares it from Shell 2.1.0 (the C-4 patch carries the same text)
SHELL_CONTRIBUTION = '''

class Contribution(Node):
    """What a package adds at an extension point of another package's list or record page (pkg's Columns and
    PagePart, pkg/contributions.py): Custom extends App, and App never names Custom (S3; each layer names only layers below it).
    One kind, a slot field: columns, joined columns on a list (part {joined}); section, titled sections on a record page (part
    {sections, read?}); planned: fields. The install alone writes it, at contribution:<folder>/<name>, filed in the
    contributor's Setup, with package, layer and release stamped. The Shell takes one the operator wrote (vouched), only while
    its package's Installed record is live and names that release, and merges it after the target's own: at most 6 joined
    columns on a list, each key once; each section title once on a page."""
    slot = Field(values=["columns", "section"], required=True, note="what it adds: columns to a list, a section to a page; a later slot is one more value")
    on = Field(max=80, required=True, note="the key of the Type whose list or page it adds to: type:<Name>; pkg writes it")
    part = Field(shape={}, required=True, note="columns: {joined: {kind, by, match, columns}}; section: {sections: [composition.v1 section], read?: a projection recipe}")
    package = Field(max=80, required=True, note="the package that adds it: pkg writes it")
    layer = Field(integer=True, min=0, max=9, required=True, note="that package's layer: pkg writes it; the Shell merges lower layers first")
    release = Field(max=120, required=True, note="<package>@<version> that wrote it: drawn only while that release is installed")

    class Meta:
        written_by = "install"
'''

failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def with_shell(files_of):
    """the Shell's sources with the Contribution Type, unless they declare it already"""
    def sources(folder):
        files = files_of(folder)
        if folder != "shell" or files is None:
            return files
        text = files["package.py"].decode()
        if "\nclass Contribution(" in text:
            return files
        at = text.index("\npackage = Package(")
        return dict(files, **{"package.py": (text[:at] + SHELL_CONTRIBUTION + text[at:]).encode()})
    sources.names = getattr(files_of, "names", None)
    return sources


SOURCES = with_shell(DISK)


def edited(folder, *pairs, base=SOURCES):
    """the sources with one package's package.py edited: each (old, new) replaced once, old required"""
    def sources(name):
        files = base(name)
        if name != folder:
            return files
        text = files["package.py"].decode()
        for old, new in pairs:
            assert old in text, (folder, old)
            text = text.replace(old, new, 1)
        return dict(files, **{"package.py": text.encode()})
    sources.names = getattr(base, "names", None)
    return sources


def refused(sources, name="extra"):
    try:
        compile_package(sources, name)
        return ""
    except Refused as e:
        return str(e)


def body(parts, path):
    return json.loads(parts[path])


# ── Compiled: one record per contribution, of the Shell's one kind ───────────────────────────────────────────────────────

parts = compile_package(SOURCES, "extra")
cols, sec = body(parts, "contributions/book-reviews.json"), body(parts, "contributions/book-review-section.json")
manifest = body(parts, "release.json")
check("a Columns compiles to one Contribution, slot columns, on the Entry's Type",
      cols["kind"] == "Contribution" and cols["slot"] == "columns" and cols["on"] == "type:Book", cols)
check("its part is the joined dict as written", cols["part"] == {"joined": {"kind": "Review", "by": "isbn", "match": "isbn", "columns": [
      {"key": "review_stars", "label": "Stars", "field": "stars", "as": "number"},
      {"key": "review_written", "label": "Reviewed", "field": "written", "as": "when", "quiet": True}]}}, cols["part"])
check("pkg stamps package, layer and release", (cols["package"], cols["layer"], cols["release"]) == ("Extra", 3, "Extra@1.0.0"), cols)
check("a PagePart compiles to one Contribution, slot section, on the Type",
      sec["kind"] == "Contribution" and sec["slot"] == "section" and sec["on"] == "type:Book", sec)
s0 = sec["part"]["sections"][0]
check("its sections are composition nodes, titled", [s["c"] for s in sec["part"]["sections"]] == ["section"] and s0["p"]["title"] == "Reviews", sec["part"])
check("view.<field> in a section reads the part's own read", s0["kids"][0]["p"]["items"] == {"read": "pv", "of": "/0/reviews"}, s0)
rd = sec["part"]["read"]
check("its read is a projection recipe, as a View's", rd["reads"][0]["read"]["ends"] == ["Review"] and set(rd["shape"]) == {"reviews"}, rd)
seed = body(parts, "contributions/book-reviews.json.seed.json")
check("its key is contribution:<folder>/<name>, filed in the contributor's Setup, seen by all",
      seed["key"] == "contribution:extra/book-reviews" and seed["in"] == ["@seed:setup:extra/1.0.0"] and seed["see"] == ["all"], seed)
check("the release lists its contribution keys", manifest.get("contributions") == ["contribution:extra/book-review-section", "contribution:extra/book-reviews"],
      manifest.get("contributions"))
check("the Setup it is filed in is in the release", "setup.json" in parts)
shelf = compile_package(SOURCES, "shelf")
check("the target compiles the same with or without a contributor (it names none)",
      shelf == compile_package(with_shell(from_disk(PACKAGES, SAMPLES, CONTRIB)), "shelf") and "contributions" not in body(shelf, "release.json")
      and not any(p.startswith("contributions/") for p in shelf))
check("the target's package.py names no contributor (S3)", b"extra" not in DISK("shelf")["package.py"].lower().replace(b"extra:", b""))
check("a package with no contribution has no contributions key in its release", "contributions" not in body(compile_package(SOURCES, "sample"), "release.json"))

# ── Refused, each by name ──────────────────────────────────────────────────────────────────────────────────────────────

cases = [
    ("the Shell declares no Contribution Type", refused(DISK), "the Shell declares no Contribution"),
    ("a contributor that does not use the Shell", refused(edited("extra", ('"Shell": "^2.0", ', ""))), "add Shell to the package's uses"),
    ("an entry not imported", refused(edited("extra", ("from shelf import Books, Book", "from shelf import Book"), ("    entry = Books", "    entry = Book"))),
     "no Entry of Shelf"),
    ("an entry name that is no import", refused(edited("extra", ("    entry = Books", "    entry = Shelves"))), "is not imported"),
    ("a class of a package it does not use", refused(edited("extra", ('"Shelf": "^1.0"', '"Sample": "^1.0"'))), "does not use"),
    ("a joined kind of no package it uses", refused(edited("extra", ('"kind": "Review"', '"kind": "Story"'))), "joined kind Story is no Type"),
    ("joined by no field", refused(edited("extra", ('"by": "isbn"', '"by": "code"'))), "joined by = code"),
    ("joined match neither id nor a row field", refused(edited("extra", ('"match": "isbn"', '"match": "code"'))), "joined match = code"),
    ("a column reading no field", refused(edited("extra", ('"field": "stars"', '"field": "rating"'))), "reads rating"),
    ("a column key named as a row field", refused(edited("extra", ('"key": "review_stars"', '"key": "isbn"'))), "a joined key names no field"),
    ("a column key the target's own list has", refused(edited("extra", ('"key": "review_stars"', '"key": "loan_until"'))), "'loan_until' is already on type:Book (its own)"),
    ("a joined that is no joined", refused(edited("extra", ('"as": "number"', '"as": "money"'))), "joined = {kind, by, match"),
    ("a Columns with no joined", refused(edited("extra", ('    joined = {"kind": "Review"', '    xjoined = {"kind": "Review"'))), "a Columns holds entry and joined"),
    ("a section title the target's page has", refused(edited("extra", ('title="Reviews"', 'title="Notes"'))), "section 'Notes' is already on type:Book (its own)"),
    ("a kid that is no section", refused(edited("extra", ('kids = [ui.section(title="Reviews", kids=[ui.thread(items=view.reviews, empty="None")])]',
                                                          'kids = [ui.thread(items=view.reviews, empty="None")]'))), "kids holds ui.section(...) only"),
    ("a section with no title", refused(edited("extra", ('ui.section(title="Reviews", kids=', 'ui.section(kids='))), "has a title"),
    ("a PagePart on a Type with no page", refused(edited("extra", ("from shelf import Books, Book", "from shelf import Books, Book, Loan"), ("    on = Book", "    on = Loan"))),
     "draws no page"),
    ("a PagePart reading through a connection", refused(edited("extra", ("    reviews = each(", '    usage = connection("x", "y")\n    reviews = each('))), "reads through connection"),
    ("a PagePart naming no read field", refused(edited("extra", ("items=view.reviews", "items=view.nothing"))), "no field of the read"),
    ("a PagePart with no kids", refused(edited("extra", ('    kids = [ui.section(', '    xkids = [ui.section('))), "needs on and kids"),
]
OWN = '''

class OwnColumns(Columns):
    entry = Reviews
    joined = {"kind": "Review", "by": "isbn", "match": "isbn", "columns": [{"key": "self_stars", "label": "Self", "field": "stars"}]}


class Reviews(Entry):
    label = "Reviews"
    kind = Review
'''
cases.append(("a contribution to its own list", refused(edited("extra", ("from pkg import Field, ", "from pkg import Entry, Field, "),
                                                                ("\n\npackage = Package(", OWN + "\n\npackage = Package("))), "is not imported"))
SIX = ", ".join('{"key": "more_%d", "label": "More %d", "field": "stars"}' % (i, i) for i in range(4))
cases.append(("more than 6 joined columns on the merged list (its own 1, added 7)", refused(edited("extra",
              ('{"key": "review_written"', SIX + ', {"key": "review_written"'))), "would draw 7 joined columns, its own 1 and 6 added: at most 6"))
TWICE = '''

class BookReviewsAgain(Columns):
    entry = Books
    joined = {"kind": "Review", "by": "isbn", "match": "isbn", "columns": [{"key": "review_stars", "label": "Stars", "field": "stars"}]}
'''
cases.append(("one key added twice by the same package", refused(edited("extra", ("\n\npackage = Package(", TWICE + "\n\npackage = Package("))),
              "'review_stars' is already on type:Book (BookReviews)"))
cases.append(("written_by = \"install\" outside Base and the Shell", refused(edited("shelf", ('    notes = Field(max=400, many=True)\n',
              '    notes = Field(max=400, many=True)\n\n    class Meta:\n        written_by = "install"\n')), "shelf"),
              "is Base's and the Shell's only"))
for name, why, want in cases:
    check("refused: " + name, want in why, why or "(compiled)")

# ── Installed on the fake brain ────────────────────────────────────────────────────────────────────────────────────────

def install(brain, name, sources):
    result = plan(name, sources(name), brain, deps=sources)
    brain.apply(result["ops"])
    return result


brain = FakeBrain()
for name in ("base", "shell", "shelf"):
    install(brain, name, SOURCES)
result = install(brain, "extra", SOURCES)
rec = brain.read("contribution:extra/book-reviews")
setup = brain.read("setup:extra/1.0.0")
check("the install writes each contribution at its key", rec is not None and brain.read("contribution:extra/book-review-section") is not None,
      result["report"]["created"])
check("filed in the contributor's Setup", setup is not None and (rec["id"], setup["id"], "in") in brain.links)
check("the record fits the Shell's Contribution Type", fits(json.loads(rec["body"]), json.loads(brain.read("type:Contribution")["body"])) == [])
check("the release record lists them", json.loads(brain.read("release:Extra@1.0.0")["body"]).get("contributions") == manifest["contributions"])
check("a reinstall writes nothing", not plan("extra", SOURCES("extra"), brain, deps=SOURCES)["ops"])

# another package adding the same key, or past the merged cap, is refused at install
OTHER = '''"""Other · a second contributor to Shelf's Books list."""
from pkg import Field, Columns, Package
from base import Named
from shelf import Books


class Rating(Named):
    isbn = Field(max=20, required=True)
    stars = Field(max=2)


class BookRatings(Columns):
    entry = Books
    joined = {"kind": "Rating", "by": "isbn", "match": "isbn", "columns": [%s]}


package = Package("Other", "1.0.0", uses={"Base": "^1.0", "Shell": "^2.0", "Shelf": "^1.0"})
'''


def other(columns):
    def sources(name):
        if name == "other":
            return {"package.py": (OTHER % columns).encode()}
        return SOURCES(name)
    sources.names = SOURCES.names
    return sources


def install_refused(name, sources):
    try:
        plan(name, sources(name), brain, deps=sources)
        return ""
    except Refused as e:
        return str(e)


why = install_refused("other", other('{"key": "review_stars", "label": "Stars", "field": "stars"}'))
check("refused at install: a column key another package contributes", "review_stars on type:Book already contributed by Extra" in why, why)
four = ", ".join('{"key": "rate_%d", "label": "Rate %d", "field": "stars"}' % (i, i) for i in range(4))
why = install_refused("other", other(four))
check("refused at install: the merged list past 6 (own 1, others' 2, this 4)", "would draw 7 joined columns (its own 1, others' 2, this release's 4)" in why, why)
why = install_refused("other", other('{"key": "rate_one", "label": "Rate", "field": "stars"}'))
check("another package within the limits installs", why == "", why)

# an upgrade that drops a contribution ends it, never deletes it
# drop BookReviews: the class cut whole, and what only it imported
text = SOURCES("extra")["package.py"].decode()
start = text.index("\n\nclass BookReviews(Columns):")
end = text.index("\n\nclass BookReviewSection(PagePart):")
cut = text[:start] + text[end:]
cut = cut.replace('"Extra", "1.0.0"', '"Extra", "1.0.1"', 1).replace("from pkg import Field, Columns, PagePart,", "from pkg import Field, PagePart,", 1)
cut = cut.replace("from shelf import Books, Book", "from shelf import Book", 1)


def v101(name):
    return {"package.py": cut.encode()} if name == "extra" else SOURCES(name)
v101.names = SOURCES.names

result = install(brain, "extra", v101)
gone = brain.read("contribution:extra/book-reviews")
check("an upgrade that drops a contribution ends it, with a «retired by» fact", gone["id"] in brain.ended
      and any(f["body"].get("kind") == "retired" for f in brain.facts.get(gone["id"], [])), result["report"].get("retired_contributions"))
check("it is listed as retired_contributions", [r["key"] for r in result["report"].get("retired_contributions") or []] == ["contribution:extra/book-reviews"])
check("the one still declared stays live", brain.read("contribution:extra/book-review-section")["id"] not in brain.ended)
stops = needs_words(result, brain)
check("the real-data stop names it (retires, ends)", ("retires " + gone["id"]) in stops and ("ends " + gone["id"]) in stops, stops)

# pkg uninstall ends the release's contributions with the Installed record and the Setup


class Client:
    def call(self, tool, arguments):
        assert tool == "batch" and arguments["ops"][0] == {"op": "install"}
        brain.apply(arguments["ops"][1:])
        return {"ok": True}


real = pkg_main.wire.LiveBrain
pkg_main.wire.LiveBrain = lambda client: brain
try:
    done = pkg_main.uninstall(Client(), "extra")
finally:
    pkg_main.wire.LiveBrain = real
left = brain.read("contribution:extra/book-review-section")
check("pkg uninstall ends every contribution the installed release wrote", done.get("uninstalled") and left["id"] in brain.ended, done)
check("and the Installed record", brain.read("installed:extra")["id"] in brain.ended)
check("nothing of the target is touched", brain.read("installed:shelf")["id"] not in brain.ended and brain.read("type:Book")["id"] not in brain.ended)

print("%d failed" % failures if failures else "all passed")
sys.exit(1 if failures else 0)
