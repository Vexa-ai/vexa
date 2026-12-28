"""A tool's expect={field: value} compiles to the core's exact-equality patch entry {path, is} and then a set (words/tool.py
checked_set), never to {path, old, new}: that only found old once somewhere in the text, so 4 rows of a 9-row section, "v1" in "v12"
or a stage name inside another passed, and the set then wrote over the whole field. The stand-in brain (fake.py) refuses as the core does.

    python3 installer/pkg/tests/expect_is_test.py
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from fake import FakeBrain, Refused409                       # noqa: E402
from pkg.release import compile_package                     # noqa: E402
from pkg.read import from_disk                               # noqa: E402
from pkg.words.tool import checked_set                            # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

# ---- 1. checked_set ---------------------------------------------------------------------------------------------------------------
out = checked_set({"section": {"$in": "new"}, "note": "x"}, {"section": {"$in": "old"}})
check("1 an expect is {path, is}, then the set", out == {"patch": [{"path": ["section"], "is": {"$in": "old"}},
                                                                    {"path": ["section"], "set": {"$in": "new"}}], "set": {"note": "x"}}, out)
check("1 no expect: the set alone", checked_set({"a": 1}) == {"set": {"a": 1}})
out = checked_set({"version": {"$in": "to"}, "stage": "done"}, {"version": {"$in": "version"}, "stage": "review"})
check("1 every expected field gets its own is entry, none is old/new",
      [e for e in out["patch"] if "is" in e] == [{"path": ["version"], "is": {"$in": "version"}}, {"path": ["stage"], "is": "review"}]
      and not any("old" in e for e in out["patch"]), out)

# ---- 2. compiled: a package Tool's expect and a Flow's generic move ---------------------------------------------------------------
real = from_disk(PACKAGES)
THINGS = '''"""Things: a record on a flow."""
from pkg import Field, Ref, Node, Access, Flow, Stage, Move, Tool, do, arg, Package
from base import TheGroup


class life(Flow):
    """open, then closed."""
    open = Stage("active", start=True)
    closed = Stage("final")
    close = Move(frm="open", to="closed")


class Thing(Node):
    """a thing"""
    flow = life
    name = Field(max=40)
    text = Field(max=4000)
    access = Access(see=TheGroup, change=TheGroup)


class EditText(Tool):
    """Replace a thing's text, if it is still what the caller read."""
    thing = Ref(Thing, required=True)
    old = Field(max=4000, required=True)
    new = Field(max=4000, required=True)
    steps = [do.edit(on=arg.thing, set={"text": arg.new}, expect={"text": arg.old})]

package = Package("Things", "1.0.0", uses={"Base": "^1.0"})
'''


def files_of(name):
    return {"package.py": THINGS.encode()} if name == "things" else real(name)
files_of.names = lambda: list(real.names()) + ["things"]

built = compile_package(files_of, "things")
edit_text = json.loads(built["tools/edit_text.json"])["calls"][0]
check("2 a Tool's expect compiles to is", edit_text["patch"] == [{"path": ["text"], "is": {"$in": "old"}},
                                                                {"path": ["text"], "set": {"$in": "new"}}], edit_text)
close = json.loads(built["tools/close_life.json"])["calls"][0]
check("2 a Flow's move compiles its from-stage to is", {"path": ["stage"], "is": "open"} in close.get("patch", [])
      and not any("old" in e for e in close.get("patch", [])), close)


# ---- 3. on the fake core: a part refused, the whole value passes ------------------------------------------------------------------
def fill(v, args):
    if isinstance(v, dict):
        return args[v["$in"]] if set(v) == {"$in"} else {k: fill(x, args) for k, x in v.items()}
    return [fill(x, args) for x in v] if isinstance(v, list) else v


table = "\n".join("| %s | %d |" % (c, i) for i, c in enumerate("abcdefghi", 1))
four = "\n".join(table.split("\n")[2:6])
b = FakeBrain()
rid = b.add("thing:1", {"kind": "Thing", "name": "t", "text": table, "stage": "open", "version": "v12"})


def edit(args, op=edit_text):
    try:
        b.write([fill(dict(op, id=rid, rev=b.records[rid]["rev"]), dict(args, thing=rid))]); return "ok"
    except Refused409:
        return 409


check("3 4 rows of 9 are refused, the text stays whole", edit({"old": four, "new": "four"}) == 409
      and json.loads(b.records[rid]["body"])["text"] == table)
check("3 the whole text passes and the set writes", edit({"old": table, "new": "new"}) == "ok"
      and json.loads(b.records[rid]["body"])["text"] == "new")
ver = dict(edit_text, patch=[{"path": ["version"], "is": "v1"}, {"path": ["version"], "set": "v2"}])
check("3 v1 is not v12", edit({}, ver) == 409 and json.loads(b.records[rid]["body"])["version"] == "v12")
st = dict(edit_text, patch=[{"path": ["stage"], "is": "pen"}, {"path": ["stage"], "set": "closed"}])
check("3 a stage name inside another is refused", edit({}, st) == 409 and json.loads(b.records[rid]["body"])["stage"] == "open")


# ---- 4. on the core's own guard: a move is refused on a record of another kind in the same stage ----------------------------------
from where import OPEN                                        # noqa: E402
sys.path.append(OPEN)
from core.api.language import computed_fields                # noqa: E402


class Fail(Exception):
    pass


def fail(status, message, reason):
    raise Fail(reason)


def move_on(record):
    bound = computed_fields.bind([dict(close, id=rid, rev=1)], lambda v: v)[0]
    try:
        computed_fields.resolved(bound, json.dumps(record), fail); return "ok"
    except Fail as e:
        return str(e)


check("4 the core takes the move tool's guard as it is written", computed_fields.step_problems(0, close) == [],
      computed_fields.step_problems(0, close))
check("4 a record of another kind in the same stage is refused", move_on({"kind": "Other", "stage": "open"}) == "guard_failed")
check("4 a Thing in the stage passes the guard", move_on({"kind": "Thing", "stage": "open"}) == "ok")

print("expect_is: %s" % ("FAILED %d" % failed if failed else "ok"))
sys.exit(1 if failed else 0)
