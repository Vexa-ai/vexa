"""Conditions use the value's ops: a when's condition may be an op tree {op, args}
over the fixed op set of core/api/language/ops/shape.py, evaluated by value(), the one evaluator; it holds only when its value is true.
Each existing comparison form gives the same result written as an op tree, over records of every type; the guard (always on) refuses a
65-node condition and answers one past it false; find's where (predicate.v1) takes none; the path readers (fact_only, toolsession) see
an op tree's paths."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import clock
from core.api.language import forms
from core.api.language.ops import bounds
from core.api.language import values
from core.api.language import when
from core.api.tools import offer
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, json, os, sys
HERE = os.path.join(BRAIN, "core", "tests"); 

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

op = lambda name, *args: {"op": name, "args": list(args)}
g = lambda p: op("get", p)
iso = lambda s: (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")
ep = lambda s: int(clock.now()) + s
H = lambda c, ctx: when.holds({"all": [c]}, ctx)

# the values a record's field takes: every JSON type, absent, and times on both sides of the clock
VALUES = [None, True, False, 0, 1, 1.0, 2, -3, 7.5, "", "a", "ab", "abc", "b", "open", "Open", [], [1], [1, 2], ["a", "b"], [None], {}, {"a": 1},
          iso(-7200), iso(-60), iso(3600), iso(86400 * 3), ep(-7200), ep(-60), ep(3600), ep(86400 * 3)]
CTXS = [{"record": {}}] + [{"record": {"x": v}} for v in VALUES]
P = "record.x"
present = op("coalesce", op("eq", g(P), g(P)), False)     # true when the path is there (null too), false when absent

# ---- each existing comparison form, written as an op tree ----
FORMS = []
for v in (0, 1, 2, "a", "ab", "open", None, True, [1], {"a": 1}):
    FORMS += [({"path": P, "op": "eq", "value": v}, op("eq", g(P), v)),
              ({"path": P, "op": "ne", "value": v}, op("not", op("eq", g(P), v)))]
for v in (1, 2, "ab", "b"):
    FORMS += [({"path": P, "op": "lt", "value": v}, op("lt", g(P), v)), ({"path": P, "op": "gt", "value": v}, op("gt", g(P), v)),
              ({"path": P, "op": "le", "value": v}, op("or", op("lt", g(P), v), op("eq", g(P), v))),
              ({"path": P, "op": "ge", "value": v}, op("or", op("gt", g(P), v), op("eq", g(P), v)))]
for v in ([1, 2], ["a", "open"], [None, "b"], []):
    FORMS.append(({"path": P, "op": "in", "value": v}, op("in", g(P), v)))
for v in ("a", "b", "ab"):
    FORMS.append(({"path": P, "op": "starts_with", "value": v}, op("starts_with", g(P), v)))
FORMS += [({"path": P, "op": "exists"}, present), ({"path": P, "op": "missing"}, op("not", present))]

for leaf, tree in FORMS:
    when._when({"all": [tree]}, 1, "when")      # each is a valid condition
    bad = [c["record"] for c in CTXS if H(leaf, c) != H(tree, c)]
    check("%s %s: same as %s" % (leaf["op"], json.dumps(leaf.get("value"))[:30], json.dumps(tree)[:70]), not bad)

# contains: on a list it is in with its args turned round; on a text, the text split by the value into more than one piece
for v in (1, "a", None):
    lists = [c for c in CTXS if isinstance(c["record"].get("x", 0), list)]
    check("contains %s on lists: same as in" % json.dumps(v),
          all(H({"path": P, "op": "contains", "value": v}, c) == H(op("in", v, g(P)), c) for c in lists))
for v in ("a", "b", "pe"):
    texts = [c for c in CTXS if isinstance(c["record"].get("x"), str)]
    check("contains %r on texts: same as split" % v,
          all(H({"path": P, "op": "contains", "value": v}, c) == H(op("gt", op("len", op("split", g(P), v)), 1), c) for c in texts))

# past / future (and the within forms): a time as text (UTC, Z, whole seconds) compared with now_plus; whole Unix seconds through time_of
def as_text(p): return op("if", op("coalesce", op("eq", op("to_text", op("to_int", p)), op("to_text", p)), False), op("time_of", p), p)   # whole seconds -> text
def when_text(c): x = c["record"].get("x"); return isinstance(x, str) and forms.TIME.match(x) or forms.is_int(x) and x > 10 ** 6
timed = [c for c in CTXS if when_text(c)]
t = as_text(g(P))
for leaf, tree in (({"path": P, "op": "past"}, op("not", op("gt", t, op("now_plus", 0)))),
                   ({"path": P, "op": "future"}, op("gt", t, op("now_plus", 0))),
                   # the within forms are two conditions of one all: an and around them would be 9 ops deep, past the guard
                   ({"path": P, "op": "past_within", "value": 3600}, [op("not", op("gt", t, op("now_plus", 0))), op("not", op("lt", t, op("now_plus", -3600)))]),
                   ({"path": P, "op": "future_within", "value": 86400}, [op("gt", t, op("now_plus", 0)), op("not", op("gt", t, op("now_plus", 86400)))])):
    w = {"all": tree if isinstance(tree, list) else [tree]}
    when._when(w, 1, "when")
    check("%s on times: same as %s" % (leaf["op"], json.dumps(tree)[:60]), all(H(leaf, c) == when.holds(w, c) for c in timed) and len(timed) == 8)
check("the guard holds on a condition 9 ops deep: an and around the within pair does not hold",
      not H(op("and", op("not", op("gt", t, op("now_plus", 0))), op("not", op("lt", t, op("now_plus", -3600)))), {"record": {"x": iso(-60)}}))
check("past and future: both sides are seen", sum(H({"path": P, "op": "past"}, c) for c in timed) == 4)

# all / any keep their own meaning around op-tree conditions (an absent one is false, as an absent comparison is)
W = {"any": [op("gt", g("record.n"), 5), {"all": [op("eq", op("lower", g("record.s")), "open"), {"path": "record.k", "op": "exists"}]}]}
WL = {"any": [{"path": "record.n", "op": "gt", "value": 5}, {"all": [{"path": "record.s", "op": "in", "value": ["open", "Open", "OPEN"]}, {"path": "record.k", "op": "exists"}]}]}
for r in ({}, {"n": 6}, {"n": 5}, {"s": "OPEN", "k": None}, {"s": "OPEN"}, {"n": "9", "s": "Open", "k": 1}, {"s": 3, "k": 1}):
    check("nested when %s: same as comparisons" % json.dumps(r), when.holds(W, {"record": r}) == when.holds(WL, {"record": r}))

# only true holds
for v in (1, "true", [True], {"a": True}, None):
    check("a value %s does not hold" % json.dumps(v), not H(op("coalesce", g(P), False), {"record": {"x": v}}))
check("true holds", H(op("coalesce", g(P), False), {"record": {"x": True}}))
check("an op tree reads the work item's other roots (failure.*, answer.*)", H(op("eq", g("failure.reason"), "drift"), {"failure": {"reason": "drift"}}))
check("a copied arg is a copy", H(op("eq", {"copy": "record.x"}, 2), {"record": {"x": 2}}))

# ---- and / or are three-valued (Kleene, as SQL's AND / OR with NULL); not of absent stays absent ----
ABS = g("record.no")
K = {True: True, False: False, None: ABS}
for a_ in (True, False, None):
    for b_ in (True, False, None):
        want_and = False if False in (a_, b_) else None if None in (a_, b_) else True
        want_or = True if True in (a_, b_) else None if None in (a_, b_) else False
        got_and, got_or = values.value(op("and", K[a_], K[b_]), {"record": {}}), values.value(op("or", K[a_], K[b_]), {"record": {}})
        check("kleene %s and/or %s: %s / %s" % (a_, b_, want_and, want_or),
              got_and == ((False, None) if want_and is None else (True, want_and)) and got_or == ((False, None) if want_or is None else (True, want_or)))
check("kleene over many args: and(true, absent, false) false, or(false, absent, true) true",
      values.value(op("and", True, ABS, False), {"record": {}}) == (True, False) and values.value(op("or", False, ABS, True), {"record": {}}) == (True, True))
check("not(absent) stays absent, not met", values.value(op("not", ABS), {"record": {}}) == (False, None) and not H(op("not", ABS), {"record": {}}))
check("or(a non-bool, true) is absent", values.value(op("or", "x", True), {}) == (False, None))
# the two security repros: a deny guard over data that is missing, or past the list cap, is never met
deny = op("not", op("or", op("in", "blocked", g("record.tags")), op("eq", g("record.state"), "banned")))
check("deny guard: tags missing is not met", not H(deny, {"record": {"state": "ok"}}))
check("deny guard: blocked past the list cap is not met", not H(deny, {"record": {"tags": ["x"] * bounds.LIST_TOP + ["blocked"], "state": "ok"}}))
check("deny guard: clean tags is met, blocked is not", H(deny, {"record": {"tags": ["x"], "state": "ok"}}) and not H(deny, {"record": {"tags": ["blocked"], "state": "ok"}}))

def refused(w, ops=forms.OPS):
    try: when._when(w, 1, "when", ops); return False
    except forms.Bad: return True
# ---- the whole-when guard: at most WHEN_NODES op-tree nodes in all, always on ----
tree = op("and", *([True] * 63))               # 64 nodes
under = {"all": [{"all": [tree] * 16}]}         # 1024
over = {"all": [{"all": [tree] * 16}, op("eq", 1, 1)]}   # 1027
check("a when of 1024 op nodes passes and is met", not refused(under) and when.holds(under, {}))
check("a when of 1027 op nodes is refused and not met", refused(over) and not when.holds(over, {}))
check("the whole-when guard takes no setting", when.WHEN_NODES == 1024 and not any(k.startswith("BRAIN_WHEN") for k in os.environ))
check("toolsession refuses it too", offer.when_problems(over) != [])

# ---- one clock per evaluation: the tree and past / future read the same time ----
T0 = 2000000000                                     # a fixed clock, 2033: far from the process's own
at = lambda s: datetime.datetime.fromtimestamp(T0 + s, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
fixed = lambda: T0
for s in (-1, 1, 3600):
    c = {"record": {"x": at(s)}}
    w = {"all": [{"path": P, "op": "future"}, op("gt", g(P), op("now_plus", 0))]}
    check("fixed clock, a time %+d s: future and the tree agree (%s)" % (s, s > 0),
          when.holds({"all": [{"path": P, "op": "future"}]}, c, fixed) == when.holds({"all": [op("gt", g(P), op("now_plus", 0))]}, c, fixed) == (s > 0)
          and when.holds(w, c, fixed) == (s > 0))
check("fixed clock: past_within and its tree pair agree", all(
    when.holds({"all": [{"path": P, "op": "past_within", "value": 60}]}, {"record": {"x": at(s)}}, fixed)
    == when.holds({"all": [op("not", op("gt", g(P), op("now_plus", 0))), op("not", op("lt", g(P), op("now_plus", -60)))]}, {"record": {"x": at(s)}}, fixed)
    for s in (-61, -60, -1, 0, 1)))
calls = []
when.holds({"all": [{"path": P, "op": "past"}, {"any": [op("gt", g(P), op("now_plus", 0)), {"path": P, "op": "future"}]}]}, {"record": {"x": at(0)}}, lambda: calls.append(1) or T0)
check("the clock is read once per evaluation", len(calls) == 1)

# ---- the guard: always on ----
def wide(nodes): return op("and", *([True] * (nodes - 1)))
def chain(depth):
    x = True
    for _ in range(depth): x = op("and", x, True)
    return x
def refused(w, ops=forms.OPS):
    try: when._when(w, 1, "when", ops); return False
    except forms.Bad: return True
check("64 nodes pass", not refused({"all": [wide(64)]}) and H(wide(64), {}))
check("65 nodes are refused", refused({"all": [wide(65)]}))
check("65 nodes do not hold at run time", not H(wide(65), {}))
check("8 deep passes, 9 is refused and does not hold", not refused({"all": [chain(8)]}) and H(chain(8), {}) and refused({"all": [chain(9)]}) and not H(chain(9), {}))
check("an op not in the fixed set is refused", refused({"all": [op("regex", g(P), "a")]}))
check("a wrong number of args is refused", refused({"all": [op("eq", g(P))]}))
check("a get of no path is refused", refused({"all": [op("get", "not a path")]}))
check("half a comparison, half an op tree is refused", refused({"all": [{"path": P, "op": "eq", "args": [1, 1]}]}))
check("find's where (predicate.v1) takes no op tree", refused({"all": [op("eq", g(P), 1)]}, forms.FIND_OPS) and when.check_where({"all": [op("eq", g(P), 1)]}) is not None)
check("an op tree counts as one condition of a when's 16", refused({"all": [op("eq", 1, 1)] * 17}) and not refused({"all": [op("eq", 1, 1)] * 16}))

# ---- the path readers ----
check("fact_only: an op tree over fact paths", when.fact_only({"all": [op("eq", op("lower", g("fact.body.event")), "x"), {"path": "fact.kind", "op": "eq", "value": "y"}]}))
check("fact_only: not over a record path", not when.fact_only({"all": [op("eq", g("record.a"), {"copy": "fact.b"})]}))
check("fact_only: not with the clock", not when.fact_only({"all": [op("gt", g("fact.at"), op("now_plus", 0))]}) and not when.fact_only({"all": [op("gt", g("fact.at"), {"now": "time"})]}))
check("fact_only: a copied fact arg is fine", when.fact_only({"all": [op("eq", {"copy": "fact.a"}, 1)]}))
check("when_paths: comparisons and op trees", when.when_paths({"any": [{"path": "record.a", "op": "exists"}, {"all": [op("eq", g("record.b"), {"copy": "record.facts.Note.c"})]}]})
      == ["record.a", "record.b", "record.facts.Note.c"])
check("toolsession: an op tree's paths are checked", offer.when_problems({"all": [op("eq", g("fact.a"), 1)]}) != [] and offer.when_problems({"all": [op("eq", g("record.a"), 1)]}) == [])
check("toolsession: an op tree's fact kinds are read", offer.fact_kinds_read({"all": [op("eq", g("record.facts.Note.at"), 1)]}) == {"Note"})

# ---- automation.v1: checker and schema ----
B = {"kind": "Automation", "name": "w", "run_as": "11111111-1111-4111-8111-111111111111", "scope": "33333333-3333-4333-8333-333333333333",
     "trigger": {"on": "change", "kind": "Item"}, "when": {"all": [op("gt", g("record.n"), 5)]},
     "steps": [{"action": "set_field", "on": "record", "field": "f", "value": True}]}
check("automation: when takes an op tree", language_check.check_automation(B) is None)
check("automation: when refuses 65 nodes", language_check.check_automation(dict(B, when={"all": [wide(65)]})) is not None)
check("automation: for_each when takes an op tree", language_check.check_automation(dict(B, trigger={"every": 3600, "for_each": {"kind": "Item", "when": {"all": [op("eq", g("record.s"), "x")]}}})) is None)
check("automation: on_fail when takes an op tree", language_check.check_automation(dict(B, on_fail=[{"when": {"all": [op("eq", g("failure.reason"), "drift")]}, "step": B["steps"][0]}])) is None)
try:
    import jsonschema
    S = json.load(open(os.path.join(HERE, "..", "..", "shared", "contracts", "automation.v1", "automation.schema.json")))
    v = jsonschema.Draft202012Validator({"$ref": "#/$defs/when1", "$defs": S["$defs"]})
    for x, want in (({"all": [op("eq", g(P), 1)]}, True), ({"all": [{"any": [{"all": [op("not", op("eq", g(P), 1))]}]}]}, True),
                    ({"all": [op("http", g(P))]}, False), ({"all": [{"path": P, "op": "eq", "args": [1]}]}, False)):
        check("schema: when %s %s" % (json.dumps(x)[:60], "accepted" if want else "refused"), v.is_valid(x) == want)
except ImportError:
    print("skip schema checks: no jsonschema here (shared/checks/gates/contractgoldens runs them in shared/checks/check)")

print("%s: %d failed" % ("PASS" if not failed else "FAIL", failed))
sys.exit(1 if failed else 0)
