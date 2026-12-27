"""What the installer asks of the brain, held to the API's own contract (shared/contracts/api.v1).

The API is checked against that contract on its side. Here the other side: every address the installer asks, with every name in its
query, is read out of its source and looked up there; what it sends to be written, what it needs of each answer, the words of a
refusal, and the tools the mover calls, too. So a door or a field that leaves the contract fails here before an install meets it."""
import ast
import glob
import json
import os
import re
from where import INSTALLER
from pkg import send
from pkg.__main__ import KINDS
from pkg.schema.records import Records
from pkg.schema import to_field, to_link
from pkg.send.http import BESIDE_IT, PARTS, refused
from pkg.send.say import NEXT

PKG = os.path.join(INSTALLER, "pkg")
CONTRACT = os.path.join(INSTALLER, "..", "shared", "contracts", "api.v1")


def contract(name):
    with open(os.path.join(CONTRACT, name + ".schema.json")) as f:
        return json.load(f)


ROUTES = contract("routes")["paths"]
SOURCES = {p: ast.parse(open(p).read()) for p in sorted(glob.glob(os.path.join(PKG, "**", "*.py"), recursive=True))
           if os.sep + "tests" + os.sep not in p}
APPLY = "/v1/apply"


class Function:
    """The dictionaries one function makes, as far as its source says them."""

    def __init__(self, module, node):
        self.returns = {f.name: f for f in module.body if isinstance(f, ast.FunctionDef)}
        self.node = node

    def keys(self, value, seen=()):
        """the names a dictionary written here holds; what comes in as an argument is not followed"""
        out = set()
        if isinstance(value, ast.Dict):
            for key, held in zip(value.keys, value.values):
                out |= self.keys(held, seen) if key is None else {key.value} if isinstance(key, ast.Constant) else set()
        elif isinstance(value, ast.IfExp):
            out = self.keys(value.body, seen) | self.keys(value.orelse, seen)
        elif isinstance(value, ast.Name) and value.id not in seen:
            for n in ast.walk(self.node):
                if isinstance(n, ast.Assign):
                    for target in n.targets:
                        if isinstance(target, ast.Name) and target.id == value.id:
                            out |= self.keys(n.value, (*seen, value.id))
                        if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == value.id \
                                and isinstance(target.slice, ast.Constant):
                            out.add(target.slice.value)
        elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
            if value.func.id == "dict":
                for a in value.args:
                    out |= self.keys(a, seen)
                for k in value.keywords:
                    out |= {k.arg} if k.arg else self.keys(k.value, seen)
            elif value.func.id in self.returns and value.func.id not in seen:
                made = self.returns[value.func.id]
                for n in ast.walk(made):
                    if isinstance(n, ast.Return) and n.value:
                        out |= Function(ast.Module(list(self.returns.values()), []), made).keys(n.value, (*seen, value.func.id))
        return out


def needs(owner):
    """(the names a function takes out of an answer as if they were always there, those it asks for)"""
    answers = {n.targets[0].elts[1].id for n in ast.walk(owner) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Tuple)
               and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Attribute) and n.value.func.attr == "ask"}
    taken, looked = set(), set()
    for n in ast.walk(owner):
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in answers and isinstance(n.slice, ast.Constant):
            taken.add(n.slice.value)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and isinstance(n.func.value, ast.Name) \
                and n.func.value.id in answers and isinstance(n.args[0], ast.Constant):
            looked.add(n.args[0].value)
    return taken, looked


def asks():
    """(where, method, address, the names in its query, what it needs of the answer) of each `ask` of the sender"""
    for path, module in SOURCES.items():
        for owner in [n for n in ast.walk(module) if isinstance(n, ast.FunctionDef)]:
            for n in ast.walk(owner):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "ask" and len(n.args) >= 2 \
                        and isinstance(n.args[0], ast.Constant) and n.args[0].value in ("GET", "POST"):
                    address, names = n.args[1], set()
                    if isinstance(address, ast.BinOp):
                        (given,), address = address.right.args, address.left
                        names = Function(module, owner).keys(given) | (
                            set() if isinstance(given, ast.Dict) else {t.elts[0].value for t in ast.walk(given) if isinstance(t, ast.Tuple)})
                    yield "%s:%d" % (os.path.basename(path), n.lineno), n.args[0].value, address.value.rstrip("?"), names, needs(owner)


sent = list(asks())
assert {address for _, _, address, *_ in sent} == {APPLY, "/v1/nodes", "/v1/find", "/v1/walk", "/v1/whoami", "/mcp"}, "the sender asks another address, or is not found: %s" % sent
for where_, method, address, names, (taken, looked) in sent:
    if address != "/mcp":                   # the mover's tools: below
        gives = ROUTES[address][method.lower()]["responses"]["200"]["content"]["application/json"]["schema"]
        assert taken and taken <= set(gives["required"]), "%s: %s does not always answer %s" % (where_, address, sorted(taken - set(gives["required"])))
        assert looked <= set(gives["properties"]), "%s: %s never answers %s" % (where_, address, sorted(looked - set(gives["properties"])))
    if address not in (APPLY, "/mcp"):
        known = {p["name"] for p in ROUTES[address][method.lower()].get("parameters", [])}
        assert names and names <= known, "%s: %s has no %s" % (where_, address, sorted(names - known))

opened = {address for path in SOURCES for address in re.findall(r"origin \+ \"(/[A-Za-z0-9/_.-]*)\"", open(path).read())}
assert "/.well-known/oauth-authorization-server/api/oauth" in opened, "the addresses are not found any more: this check reads nothing"
assert opened <= set(ROUTES), "the contract has no %s" % sorted(opened - set(ROUTES))


class Keeps:
    """a brain that keeps what it is asked, and answers that all is well"""
    asked = []

    def apply(self, request):
        self.asked.append(set(request))
        return send.Answer("0", (), (), (), ())


for ask in (lambda b: send.look(b, []), lambda b: send.write(b, [], "0"), lambda b: send.write_only(b, [], ["new"])):
    ask(Keeps())
assert Keeps.asked == [{"releases", "dry_run"}, {"releases", "digest", "request_id"}, {"releases", "only", "request_id"}], Keeps.asked
post = ROUTES[APPLY]["post"]
takes = post["requestBody"]["content"]["application/json"]["schema"]
gives = post["responses"]["200"]["content"]["application/json"]["schema"]["required"]
for request in [*Keeps.asked, {"releases", "at"}]:
    assert set(takes["required"]) <= request <= set(takes["properties"]), request
assert {"digest", *PARTS} <= set(gives), gives

# a refusal: its schema holds only `error`; the reasons, and the kinds of change `only` takes, stand in the contract's text
with open(os.path.join(CONTRACT, "README.md")) as f:
    TEXT = f.read()
reasons = dict(re.findall(r"^\| `(\w+)[^`]*` \|.*409 `(\w+)`", TEXT, re.M))
assert set(reasons) == {"digest", "only"} and set(reasons.values()) <= set(NEXT), "no next step is said for one of %s" % reasons
assert all("`%s`" % part in TEXT for part in BESIDE_IT), "the contract does not say one of %s" % (BESIDE_IT,)
kinds = set(re.findall(r"`(\w+)`", re.search(r"^`only` takes ([^.]*)\.", TEXT, re.M).group(1)))
assert set(KINDS) <= kinds, "--only takes %s, the contract %s" % (KINDS, sorted(kinds))
assert contract("routes")["components"]["schemas"]["Error"]["required"] == ["error"]
no = refused(409, {"error": "it moved", "reason": reasons["digest"]})
assert (no.reason, no.why) == ("changed_since", "it moved"), (no.reason, no.why)


class Tools:
    """a brain whose tools give the mover one record with two pages of links, and keeps what each was called with"""
    def __init__(self):
        self.asked = []
        self.answers = {"find": [{"results": [{"id": "a"}], "cursor": "c"}, {"results": []}],
                        "get_nodes": [{"nodes": [{"id": "a", "body": "{}", "links": [], "links_next": "n"}], "missing": []}],
                        "get_node": [{"links": []}], "batch": [{"results": []}]}

    def ask(self, method, address, message):
        called = message["params"]
        self.asked.append((called["name"], dict(called["arguments"])))
        return 200, {"result": {"structuredContent": self.answers[called["name"]].pop(0)}}


# the mover writes and reads by the tools at /mcp: `batch` is /v1/batch under the name a person's sign-in may call
brain = Tools()
Records(brain).ever_of_kind("Loan")
step = {"id": "a", "rev": 1, "value": "b", "links": ["b"]}
Records(brain).write([*to_field.ops_of(step, {"field": "of", "to": "about"}, {}), {"op": "fact", "node": "a", "body": {"kind": "seen"}, "source": "a test"},
                      *to_link.ops_of(step, {"dir": "out", "link": 103})])
tools = contract("mcp")["tools"]
assert {tool for tool, _ in brain.asked} == {"find", "get_nodes", "get_node", "batch"}, brain.asked
for tool, given in brain.asked:
    schema = tools[tool]["inputSchema"]
    assert set(schema.get("required", ())) <= set(given) <= set(schema["properties"]), (tool, sorted(given))
written = brain.asked[-1][1]
assert re.search(tools["batch"]["inputSchema"]["properties"]["request_id"]["pattern"], written["request_id"]), written["request_id"]
assert [op["op"] for op in written["ops"]] == ["edit", "fact", "link"], written
for op in written["ops"]:
    fields = contract("writes")["ops"][op["op"]]
    named = set(op) - {"op"}
    assert {f for f in fields if not f.endswith("?")} <= named <= {f.rstrip("?") for f in fields}, (op, fields)
assert "results" in ROUTES["/v1/batch"]["post"]["responses"]["200"]["content"]["application/json"]["schema"]["required"]
print("api contract ok: %d requests, %d addresses, %d calls of tools" % (len(sent), len(opened), len(brain.asked)))
