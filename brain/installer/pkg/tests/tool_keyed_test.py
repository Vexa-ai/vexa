"""A tool's create keyed by its inputs (pkg/tools.py: keyed, keyed_by): what it compiles to, and what the compiler refuses: an
input the Tool does not declare, keyed_by on a Field, keyed() in an Automation, a key mixed with own_key.

    python3 installer/pkg/tests/tool_keyed_test.py
"""
import ast, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
from pkg.load import Refused                                 # noqa: E402
from pkg.tools import read_tool, tool_node, held             # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

INPUTS = ('    campaign = Ref(Campaign, required=True)\n    step = Field(max=40, required=True)\n'
          '    person = Ref(Person, required=True)\n    meeting = Ref(Meeting, required=True)\n')


def compiled(steps, inputs=INPUTS):
    src = 'class Enrol(Tool):\n    """Enrol a person."""\n%s    steps = [%s]\n' % (inputs, steps)
    tool = read_tool(ast.parse(src).body[0], "outreach.Enrol")
    return tool_node(tool, "outreach.Enrol", lambda n: n, {"About": 103}.get, seed_key="tool:outreach/enrol")


def refusal(steps, inputs=INPUTS):
    try:
        compiled(steps, inputs)
        return None
    except Refused as e:
        return str(e)


# ── compile output ───────────────────────────────────────────────────────────────────────────────────────────────────────
body = compiled('do.create(as_="r", key=keyed(arg.campaign, arg.step, arg.person), body={"kind": "Enrolment", "step": arg.step})')
check("1 keyed(arg.a, arg.b, arg.c) compiles to a node op whose key names those inputs, in order",
      body["calls"] == [{"op": "node", "as": "r", "body": {"kind": "Enrolment", "step": {"$in": "step"}},
                         "key": {"args": ["campaign", "step", "person"]}}], body["calls"])
body = compiled('do.create(as_="r", key=keyed(arg.person), body={"kind": "X"}), do.link(About, frm="r", to=arg.person)')
check("3 a keyed create's record is linked like any other as_", body["calls"][1] == {"op": "link", "src": "r", "dst": {"$in": "person"}, "kind": 103},
      body["calls"])
why = refusal('do.create(as_="r", key=keyed(arg.person), body={"kind": "X"}), do.edit(on="r", set={"a": 1})')
check("4 an edit of a keyed create's record by its as_ is refused (it may be there already, past rev 1)", why and "keyed" in why, why)
# ── keyed_by: its path rule is the pinned core's (toolstep.v1's key.field.path pattern, pkg.tools.key_path) ─────────────────
from pkg.tools import key_path                              # noqa: E402
import json as _json                                        # noqa: E402
from pkg.corepath import contract_path                          # noqa: E402
_schema = contract_path("toolstep.v1", "toolstep.schema.json")
_rule = _json.load(open(_schema))["$defs"]["create"].get("then", {}).get("properties", {}).get("key", {}).get("properties", {}) \
    .get("field", {}).get("properties", {}).get("path", {}).get("pattern")
check("16e keyed_by's path rule is read from the pinned core's toolstep.schema.json, not a copy",
      (key_path() is None and _rule is None) or (key_path() is not None and key_path().pattern == _rule), _rule)
if key_path() is None:                                      # the pinned core predates core/keyed-create: keyed_by waits for it
    for _src in ('keyed_by(arg.meeting, "vexa_id")', 'keyed_by(arg.nope, "vexa_id")', 'keyed_by(arg.step, "vexa_id")', 'keyed_by(arg.meeting, "Bad Path")', 'keyed(arg.step, keyed_by(arg.meeting, "vexa_id"))'):
        why = refusal('do.create(as_="r", key=%s, body={"kind": "X"})' % _src)
        check("16f before the core keys by inputs, %s is refused: it waits for the core" % _src, why and "waits for the pinned core" in why, why)
else:
    body = compiled('do.create(as_="r", key=keyed_by(arg.meeting, "vexa_id"), body={"kind": "Call"})')
    check("2 keyed_by(arg.ref, \"field\") compiles to key {field: {arg, path}}",
          body["calls"] == [{"op": "node", "as": "r", "body": {"kind": "Call"}, "key": {"field": {"arg": "meeting", "path": "vexa_id"}}}],
          body["calls"])
    why = refusal('do.create(as_="r", key=keyed_by(arg.nope, "vexa_id"), body={"kind": "X"})')
    check("7 keyed_by() on an undeclared input is refused", why and "declares no input nope" in why, why)
    why = refusal('do.create(as_="r", key=keyed_by(arg.step, "vexa_id"), body={"kind": "X"})')
    check("8 keyed_by() on a Field (not a Ref) is refused", why and "is a Field" in why, why)
    why = refusal('do.create(as_="r", key=keyed_by(arg.meeting, "Bad Path"), body={"kind": "X"})')
    check("16 keyed_by()'s path is a field name", why and "keyed_by(" in why, why)
    body = compiled('do.create(as_="r", key=keyed(arg.step, keyed_by(arg.meeting, "vexa_id")), body={"kind": "X"})')
    check("16b keyed(arg.a, keyed_by(arg.ref, \"f\")) compiles to a key with both parts (toolstep.v1 accept-09)",
          body["calls"][0]["key"] == {"args": ["step"], "field": {"arg": "meeting", "path": "vexa_id"}}, body["calls"])
    why = refusal('do.create(as_="r", key=keyed(arg.step, keyed_by(arg.step, "vexa_id")), body={"kind": "X"})')
    check("16c a keyed_by inside keyed() still reads a Ref only", why and "is a Field" in why, why)
    why = refusal('do.create(as_="r", key=keyed(keyed_by(arg.meeting, "a"), keyed_by(arg.person, "b")), body={"kind": "X"})')
    check("16d at most one keyed_by in a key", why and "at most one" in why, why)
from pkg.tools import core_keys_by_inputs                   # noqa: E402
why = held(compiled('do.create(as_="r", key=keyed(arg.step), body={"kind": "X"})'))
check("5 held for a keyed create exactly while the pinned core runs none (toolstep.v1 input_key)",
      ("the core takes no keyed create yet (core/keyed-create)" in why) != core_keys_by_inputs(), why)

# ── refusals ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
why = refusal('do.create(as_="r", key=keyed(arg.campaign, arg.nope), body={"kind": "X"})')
check("6 keyed() on an input the Tool does not declare is refused", why and "declares no input nope" in why, why)
why = refusal('do.create(as_="r", own_key="enrol", key=keyed(arg.person), body={"kind": "X"})')
check("9 a key mixed with own_key is refused", why and "never both" in why, why)
why = refusal('do.create(as_="r", key=keyed(arg.person), existing="unend", body={"kind": "X"})')
check("10 existing=\"unend\" with a key is refused (own_key only)", why and "never both" in why, why)
why = refusal('do.create(as_="r", key=keyed(arg.person), body={"kind": "X"})', '    person = Ref(Person)\n')
check("11 keyed() on an optional input is refused: it is required", why and "required=True" in why, why)
why = refusal('do.create(as_="r", key="literal", body={"kind": "X"})')
check("12 a literal key is still refused", why and "keyed(" in why, why)
why = refusal('do.create(as_="r", key=keyed(), body={"kind": "X"})')
check("13 keyed() with no input is refused", why and "one or more" in why, why)
why = refusal('do.create(as_="r", key=keyed(arg.person, arg.person), body={"kind": "X"})')
check("14 keyed() naming an input twice is refused", why and "each once" in why, why)
why = refusal('do.create(as_="r", key=keyed(it), body={"kind": "X"})')
check("15 keyed() names inputs only (arg.<name>)", why and "arg.<name>" in why, why)

# ── in a whole package: keyed() compiles in a Tool and is refused in an Automation ───────────────────────────────────────────
real = from_disk(PACKAGES)
PKG = '''"""Outreach: one record per person per campaign step."""
from pkg import Field, Ref, Node, Access, Collection, Automation, Tool, do, arg, fact, copy, create_on, keyed, keyed_by, Package
from base import TheGroup


class Enrolment(Node):
    """A person in a campaign's step."""
    step = Field(max=40)
    access = Access(see=TheGroup, change=TheGroup)


class Enrol(Tool):
    """Enrol a person in a campaign's step."""
    campaign = Ref(Enrolment, required=True)
    step = Field(max=40, required=True)
    person = Ref(Enrolment, required=True)
    steps = [do.create(as_="r", key=keyed(arg.campaign, arg.step, arg.person), body={"kind": "Enrolment", "step": arg.step})]
#MORE

package = Package("Outreach", "1.0.0", uses={"Base": "^1.0"})
'''
AUTOMATION = '''

class Things(Collection): pass


class Copy(Automation):
    """keyed in an automation"""
    scope = Things
    trigger = create_on(kind="Enrolment")
    steps = [do.create(in_=Things, key=keyed(arg.person), body={"kind": "Enrolment"})]
    interval = 3600
'''


def tree(more=""):
    extra = {"outreach": {"package.py": PKG.replace("#MORE", more).encode()}}
    def files_of(name):
        return extra[name] if name in extra else real(name)
    files_of.names = lambda: list(real.names()) + list(extra)
    return files_of


try:
    out = compile_package(tree(), "outreach"); why = None
except Refused as e:
    out, why = {}, str(e)
import json                                                  # noqa: E402
def as_json(v):
    try: return json.loads(v)
    except Exception: return None
tools = [b for b in map(as_json, out.values()) if isinstance(b, dict) and b.get("kind") == "Tool"]
check("17 a package whose Tool keys its create by its inputs compiles, the key in its Tool node",
      why is None and any(c.get("key") == {"args": ["campaign", "step", "person"]} for t in tools for c in t.get("calls", [])), why,
      list(out)[:20])
try:
    compile_package(tree(AUTOMATION), "outreach"); why = None
except Refused as e:
    why = str(e)
check("18 keyed() in an Automation is refused: it keys by copy(...)", why and "keyed()" in why and "copy(" in why, why)
sys.exit(failed > 0)
