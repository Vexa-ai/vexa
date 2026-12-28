"""A keyed create makes one record per key, and the package author learns at compile what a key may be.

Two keys: keyed(arg...) names the tool's inputs; own_key="<word>" is the caller's own record, per person. Pressed twice, a tool
makes one record; another person's press makes that person's own. A key the agent could choose, a key mixed with own_key, keyed()
in an Automation: refused by name, so no such release builds.

    python3 installer/pkg/tests/keyed_create_test.py
"""
import ast, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from fake import FakeBrain, ToolRefused                      # noqa: E402
from pkg.read import from_disk, Refused                      # noqa: E402
from pkg.release import compile_package                      # noqa: E402
from pkg.release.ids import with_ids                         # noqa: E402
from pkg.words.tool import read_tool                         # noqa: E402
from pkg.words.tool_record import tool_node                  # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

INPUTS = ('    campaign = Ref(Campaign, required=True)\n    step = Field(max=40, required=True)\n'
          '    person = Ref(Person, required=True)\n    meeting = Ref(Meeting, required=True)\n')
LINKS = {"Filed": ["in"], "About": 103}
SEED = "tool:meetings/allow_agent"


def compiled(steps, inputs=INPUTS, on=None):
    src = 'class T(Tool):\n    """A tool."""\n%s%s    steps = [%s]\n' % ("    on = %s\n" % on if on else "", inputs, steps)
    return tool_node(read_tool(ast.parse(src).body[0], "meetings.T"), "meetings.T", lambda n: n, LINKS.get, seed_key=SEED)


def refusal(steps, inputs=INPUTS):
    try:
        compiled(steps, inputs)
        return None
    except Refused as e:
        return str(e)


def installed(brain, steps):
    return json.loads(with_ids(json.dumps(compiled(steps)["calls"]), brain.sid))


# ── keyed by the tool's inputs ────────────────────────────────────────────────────────────────────────────────────────────
body = compiled('do.create(as_="r", key=keyed(arg.campaign, arg.step, arg.person), body={"kind": "Enrolment", "step": arg.step})')
check("a key by inputs names those inputs, in order",
      body["calls"] == [{"op": "node", "as": "r", "body": {"kind": "Enrolment", "step": {"$in": "step"}},
                         "key": {"args": ["campaign", "step", "person"]}}], body["calls"])
for steps, inputs, words, name in (
        ('do.create(as_="r", key=keyed(arg.person), body={"kind": "X"}), do.edit(on="r", set={"a": 1})', INPUTS, "keyed",
         "an edit of a keyed record by its as_ (it may be there already)"),
        ('do.create(as_="r", key=keyed(arg.campaign, arg.nope), body={"kind": "X"})', INPUTS, "declares no input nope", "an undeclared input"),
        ('do.create(as_="r", key=keyed(arg.person), body={"kind": "X"})', '    person = Ref(Person)\n', "required=True", "an optional input"),
        ('do.create(as_="r", key="literal", body={"kind": "X"})', INPUTS, "keyed(", "a literal key"),
        ('do.create(as_="r", key=keyed(), body={"kind": "X"})', INPUTS, "one or more", "no input"),
        ('do.create(as_="r", key=keyed(arg.person, arg.person), body={"kind": "X"})', INPUTS, "each once", "an input named twice"),
        ('do.create(as_="r", key=keyed(it), body={"kind": "X"})', INPUTS, "arg.<name>", "anything but arg.<name>"),
        ('do.create(as_="r", own_key="enrol", key=keyed(arg.person), body={"kind": "X"})', INPUTS, "never both", "a key mixed with own_key"),
        ('do.create(as_="r", key=keyed(arg.person), existing="unend", body={"kind": "X"})', INPUTS, "never both", "existing=unend with a key")):
    why = refusal(steps, inputs)
    check("refused: %s" % name, why and words in why, why)

# ── the caller's own record: own_key ──────────────────────────────────────────────────────────────────────────────────────
CREATE = 'do.create(as_="consent", own_key="agent-reads-my-calls", body={"kind": "AgentReadsMyCalls"})'
B = FakeBrain()
key = installed(B, CREATE)[0]["key"]
check("installed, an own key is in the tool's own prefix: tool:<its id>:<word>", key == "tool:%s:agent-reads-my-calls" % B.sid(SEED), key)
press = installed(B, CREATE)
first, second = B.call_tool(press, caller="ann"), B.call_tool(press, caller="ann")
check("the same person pressing twice makes one record; the second press answers it as existing",
      len(B.records) == 1 and second == [{"id": first[0]["id"], "rev": 1, "existing": True}], first, second)
other = B.call_tool(press, caller="bob")
check("another person's press makes that person's own record", len(B.records) == 2 and other[0]["id"] != first[0]["id"], other)
for steps, inputs, words, name in (
        ('do.create(as_="c", own_key="a", space="group:meetings", body={"kind": "X"})', "", "own space", "a space the package names"),
        ('do.create(as_="c", own_key=arg.k, body={"kind": "X"})', '    k = Field(required=True)\n', "literal", "an own_key the agent sends"),
        ('do.create(as_="c", own_key="Bad Key!", body={"kind": "X"})', "", "literal", "an own_key that is no short word"),
        ('do.create(as_="c", existing="unend", body={"kind": "X"})', "", "own_key", "existing without own_key"),
        ('do.create(as_="c", own_key="c", existing="keep", body={"kind": "X"})', "", "unend", "existing other than unend"),
        ('do.create(as_="c", own_key="c", body={"kind": "X"}), do.link(About, frm="c", to={"$account": "meetings"})', "", "$account",
         "{$account} but as the place a record is filed"),
        ('do.link(Filed, frm=arg.x, to={"$account": "meetings"})', '    x = Ref(Node, required=True)\n', "$account",
         "{$account} for a record this tool did not create")):
    why = refusal(steps, inputs)
    check("refused: %s" % name, why and words in why, why)

# ── given, taken back, given again: one record, one filing ────────────────────────────────────────────────────────────────
REPRESS = ('do.create(as_="consent", own_key="consent", existing="unend", body={"kind": "AgentReadsMyCalls"}), '
           'do.link(Filed, frm="consent", to={"$account": "meetings"})')
B2 = FakeBrain()
allow = installed(B2, REPRESS)
revoke = compiled('do.end(on=it, reason="revoked")', "", on="AgentReadsMyCalls")["calls"]
ACC = {("ann", "meetings"): "acct:ann/meetings", ("bob", "meetings"): "acct:bob/meetings"}
mine = B2.call_tool(allow, "ann", accounts=ACC)[0]["id"]
check("given: ann's own record, filed in her own meetings", (mine, "acct:ann/meetings", "in") in B2.links and mine not in B2.ended)
B2.call_tool(revoke, "ann", open_id=mine)
check("taken back: ended, its filing kept", mine in B2.ended and (mine, "acct:ann/meetings", "in") in B2.links)
again = B2.call_tool(allow, "ann", accounts=ACC)
check("given again: the same record, open again, one record and one link",
      again[0]["id"] == mine and mine not in B2.ended and len(B2.records) == 1 and len([l for l in B2.links if l[0] == mine]) == 1, again)
B2.call_tool(revoke, "ann", open_id=mine)
try:
    B2.call_tool(revoke, "bob", open_id=mine); why = None
except ToolRefused as e:
    why = e.status
check("another person cannot take back ann's record: 403, nothing written", why == 403 and mine in B2.ended, why)
for steps, name in (('do.end(on=arg.x, reason="r")', "another record than the open one"), ('do.end(on=it, reason=arg.r)', "a reason the agent sends")):
    src = 'class S(Tool):\n    """s"""\n    on = Node\n    x = Ref(Node, required=True)\n    r = Field(max=9, required=True)\n    steps = [%s]\n' % steps
    try:
        read_tool(ast.parse(src).body[0], "m.S"); why = None
    except Refused as e:
        why = str(e)
    check("refused: an end of %s" % name, why and "do.end" in why, why)

# ── in a whole package: compiles in a Tool, refused in an Automation ──────────────────────────────────────────────────────
real = from_disk(PACKAGES)
PKG = '''"""Outreach: one record per person per campaign step."""
from pkg import Field, Ref, Node, Access, Collection, Automation, Tool, do, arg, create_on, keyed, Package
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


def build(more=""):
    extra = {"outreach": {"package.py": PKG.replace("#MORE", more).encode()}}
    files_of = lambda name: extra[name] if name in extra else real(name)
    files_of.names = lambda: list(real.names()) + list(extra)
    try:
        return compile_package(files_of, "outreach"), None
    except Refused as e:
        return {}, str(e)


out, why = build()
def as_json(v):
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return None


tools = [b for b in map(as_json, out.values()) if isinstance(b, dict) and b.get("kind") == "Tool"]
check("a package whose Tool keys its create by its inputs builds, the key in its Tool",
      why is None and any(c.get("key") == {"args": ["campaign", "step", "person"]} for t in tools for c in t.get("calls", [])), why)
_, why = build(AUTOMATION)
check("keyed() in an Automation is refused: it keys by copy(...)", why and "keyed()" in why and "copy(" in why, why)
sys.exit(failed > 0)
