"""A Type's Meta written_by = ["<Tool>", ...] (words/written_by.py): only those tools of its own package write its
records. Every other tool, and every automation and mapping of any package, that makes, edits, ends or unends one is refused at
compile, so no release that does it builds. A person's own consent (Meetings' AgentReadsMyCalls) is the first such Type.

    python3 installer/pkg/tests/written_by_test.py
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg.release import compile_package     # noqa: E402
from pkg.words import guard_behaviour
from pkg.read import from_disk                               # noqa: E402
from pkg.read import Refused                                 # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

real = from_disk(PACKAGES)

CONSENTS = '''"""Consents: a person's own yes, which only its own two tools write."""
from pkg import Field, Node, Access, Tool, do, it, Package
from base import TheGroup, Filed


class Choice(Node):
    """A person's own yes: made by Allow, ended by Stop, and by nothing else."""
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        written_by = ["Allow", "Stop"]


class Allow(Tool):
    """Say yes."""
    steps = [do.create(as_="choice", own_key="choice", existing="unend", body={"kind": "Choice"}),
             do.link(Filed, frm="choice", to={"$account": "meetings"})]


class Stop(Tool):
    """Take the yes back."""
    on = Choice
    steps = [do.end(on=it, reason="revoked")]
#MORE

package = Package("Consents", "1.0.0", uses={"Base": "^1.0"})
'''

OTHER = '''"""Other: a package that does not use Consents, so can only name its kind as text."""
from pkg import Field, Node, Access, Collection, Automation, Tool, do, it, arg, record, copy, create_on, change_on, Package
from base import TheGroup


class Things(Collection): pass
#MORE

package = Package("Other", "1.0.0", uses={"Base": "^1.0"})
'''


def tree(consents="", other=None, written_by=None):
    """the brain's own packages, with Consents (and Other) beside them: written into the packages it lists"""
    c = CONSENTS.replace("#MORE", consents)
    if written_by is not None:
        c = c.replace('written_by = ["Allow", "Stop"]', written_by)
    extra = {"consents": {"package.py": c.encode()}}
    if other is not None:
        extra["other"] = {"package.py": OTHER.replace("#MORE", other).encode()}
    def files_of(name):
        return extra[name] if name in extra else real(name)
    files_of.names = lambda: list(real.names()) + list(extra)
    return files_of


def refusal(files_of, name):
    try:
        compile_package(files_of, name)
        return None
    except Refused as e:
        return str(e)


# ── the Type and its own writers ─────────────────────────────────────────────────────────────────────────────────────────
why = refusal(tree(), "consents")
check("1 a Type whose own Allow and Stop write it compiles", why is None, why)
import json                                                  # noqa: E402
types = {k: json.loads(v) for k, v in compile_package(tree(), "consents").items() if k.startswith("types/") and not k.endswith(".seed.json")}
check("2 its Type body names its writers", any(t.get("name") == "Choice" and t.get("written_by") == ["allow", "stop"] for t in types.values()), types)
why = refusal(tree(written_by='written_by = ["Allow", "Stopp"]'), "consents")
check("3 a writer that is no Tool of the Type's own package is refused (a typo never opens the guard)",
      why and "Stopp" in why and "no Tool" in why, why)
why = refusal(tree(written_by='written_by = ["Allow", "Pin"]'), "consents")
check("4 a writer that is another package's Tool (Shell's Pin) is refused too", why and "Pin" in why and "no Tool" in why, why)
why = refusal(tree(written_by='written_by = []'), "consents")
check("5 an empty written_by is refused", why and "written_by" in why, why)
why = refusal(tree(written_by='written_by = "install"'), "consents")
check("6 written_by = \"install\" stays Base's and the Shell's only (the Shell's Contribution: words/extension.py)", why and "Base's and the Shell's only" in why, why)

# ── another tool of the same package ─────────────────────────────────────────────────────────────────────────────────────
why = refusal(tree('''

class Rename(Tool):
    """Rename the yes."""
    on = Choice
    steps = [do.edit(on=it, set={"note": "x"})]
'''), "consents")
check("7 another tool of the same package that edits the open record is refused", why and "Rename" in why and "Choice" in why, why)
why = refusal(tree('''

class Again(Tool):
    """Say yes another way."""
    steps = [do.create(as_="c", body={"kind": "Choice"})]
'''), "consents")
check("8 another tool of the same package that makes one is refused", why and "Again" in why and "makes a Choice" in why, why)
POKE = tree('''

class Poke(Tool):
    """Note on a yes."""
    choice = Ref(Choice, required=True)
    steps = [do.fact(on=arg.choice, body={"kind": "poked"})]
''')
why = refusal(lambda n: {"package.py": POKE(n)["package.py"].replace(b"Tool, do, it,", b"Tool, Ref, do, it, arg,")} if n == "consents" else POKE(n),
              "consents")
check("9 a tool that writes on the record a Ref names is refused", why and "Poke" in why, why)

# ── any other package ────────────────────────────────────────────────────────────────────────────────────────────────────
why = refusal(tree(other='''

class MakeOne(Tool):
    """Make a yes for someone."""
    steps = [do.create(as_="c", body={"kind": "Choice"})]
'''), "other")
check("10 a tool of a package that does not even use Consents, making one by its kind's name, is refused",
      why and "MakeOne" in why and "consents's allow, stop" in why, why)
EDIT = '''

class TouchChoice(Automation):
    """edits each new yes"""
    scope = Things
    trigger = create_on(kind="Choice")
    steps = [do.set_field(on="record", field="note", value="seen")]
    interval = 3600
'''
why = refusal(tree(other=EDIT), "other")
check("11 an automation that edits the record of the kind it triggers on is refused (one mutation: the set_field)",
      why and "touch-choice" in why and "set_field" in why, why)
why = refusal(tree(other=EDIT.replace('do.set_field(on="record", field="note", value="seen")', 'do.end(on="record", reason="gone")')), "other")
check("12 ... and one that ends it", why and "(end)" in why, why)
why = refusal(tree(other=EDIT.replace('do.set_field(on="record", field="note", value="seen")',
                                      'do.require(on="record", field="kind", value="Choice")')), "other")
check("13 one that only requires it (a read) compiles", why is None, why)
why = refusal(tree(other=EDIT.replace('trigger = create_on(kind="Choice")', 'trigger = create_on(kind="Note")')), "other")
check("14 the same set_field on another kind's record compiles", why is None, why)

# ── the rows a request on such a record maps (unit: the compiled bodies) ─────────────────────────────────────────────────
G = {"Choice": ("consents", {"allow", "stop"})}
P = type("P", (), {"dir": "meetings"})()
SWEEP = ("automation:meetings/sweep", {"trigger": {"every": 3600, "for_each": {"kind": "Choice", "grant": "c"}},
         "steps": [{"action": "require", "on": "record", "field": "kind", "value": "Choice"},
                   {"action": "request", "connection": "c", "call": "list", "as": {"copy": "node"}, "on": "record", "mapping": "@seed:mapping:meetings/rows"}]})
ROWS = {"@seed:mapping:meetings/rows": {"kind": "Mapping", "node": {"in": "@seed:x", "kind": "Row", "match": "id"}, "per_person": True}}
FILE = ("automation:meetings/file", {"trigger": {"on": "fact", "kind": "Row", "fact_kind": "mapped"},
        "steps": [{"action": "require", "on": {"copy": "fact.fields.on"}, "field": "kind", "value": "Choice"},
                  {"action": "create", "in": "@seed:x", "key": {"key": "k", "space": "@seed:g", "prefix": "job"}, "body": {"kind": "AgentJob"}}]})


def unit(autos, maps=ROWS):
    try:
        guard_behaviour(G, P, autos, maps); return None
    except Refused as e:
        return str(e)


check("15 a sweep over the kind that reads it, requests on it, and files jobs from its rows: allowed", unit([SWEEP, FILE]) is None, unit([SWEEP, FILE]))
bad = (FILE[0], dict(FILE[1], steps=FILE[1]["steps"] + [{"action": "set_field", "on": {"copy": "fact.fields.on"}, "field": "x", "value": 1}]))
check("16 one step more in the row automation, a set_field on the row's `on` (the record's id): refused", unit([SWEEP, bad]) and "set_field" in unit([SWEEP, bad]), unit([SWEEP, bad]))
bad = (FILE[0], dict(FILE[1], steps=FILE[1]["steps"] + [{"action": "end", "on": {"copy": "fact.fields.on"}, "reason": "x"}]))
check("17 ... or an end of it: refused", unit([SWEEP, bad]) and "(end)" in unit([SWEEP, bad]), unit([SWEEP, bad]))
bad = (SWEEP[0], dict(SWEEP[1], steps=SWEEP[1]["steps"] + [{"action": "write_fact", "on": {"copy": "node"}, "body": {"kind": "x"}}]))
check("18 a fact on the for_each's own record: refused", unit([bad, FILE]) and "write_fact" in unit([bad, FILE]), unit([bad, FILE]))
check("19 a mapping that makes the kind: refused",
      "makes a Choice" in (unit([], {"@seed:m": {"node": {"in": "@seed:x", "kind": "Choice", "match": "id"}}}) or ""))
bad = (SWEEP[0], dict(SWEEP[1], steps=[dict(SWEEP[1]["steps"][1], mapping="@seed:mapping:other/rows")]))
check("20 a request on the record whose rows another package maps (not followed): refused", unit([bad, FILE]) and "not its package's own" in unit([bad, FILE]), unit([bad, FILE]))

# ── the brain's own packages ─────────────────────────────────────────────────────────────────────────────────────────────
from pkg.read import folders                                  # noqa: E402
bad = [(n, refusal(real, n)) for n in sorted(folders(PACKAGES))]
bad = [(n, w) for n, w in bad if w]
check("21 every package in the packages folder compiles under the guard (what CI runs)", not bad, bad)
sys.exit(failed > 0)
