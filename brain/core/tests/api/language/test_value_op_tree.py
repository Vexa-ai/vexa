"""The op-tree value: {op, args} over the fixed op set of core/api/language/ops/shape.py.
Each op; nesting; the guard (always on: 64 nodes and 8 deep pass, 65 and 9 are refused by the checker and absent at run time); each
existing value form giving the same result written as ops; automation.v1 and mapping.v1 (checker and schema); the copy scanners see a get."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import convert
from core.api.language import forms
from core.api.language import mapping
from core.api.language.ops import bounds
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import values
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, json, os, sys
HERE = os.path.join(BRAIN, "core", "tests"); 

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

op = lambda name, *args: {"op": name, "args": list(args)}
g = lambda p: op("get", p)
ctx = {"record": {"base": 1200, "count": 3, "text": "5", "neg": -7, "ms": "1765700000123", "mail": "Ana <x>@Example.COM", "name": "  Ana Lee ",
                  "url": "https://Docs.Example.com:8443/a?b=1", "tags": ["a", "b", "a", None], "nums": [4, 9, 2], "big": 2 ** 53, "yes": True,
                  "who": {"name": "Ana"}, "nil": None}, "prev": {}, "fact": None, "node": "11111111-1111-4111-8111-111111111111"}
V = lambda x: values.value(x, ctx)
NO = (False, None)
now = lambda s=0: (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")

# ---- each op ----
for x, want in (
    (op("add", 1, 2, 3), 6), (op("sub", 1, 5), -4), (op("mul", 2, 3, 4), 24), (op("div", 7, 2), 3), (op("div", -7, 2), -3), (op("div", 1, 0), None),
    (op("mod", 7, 3), 1), (op("mod", -7, 3), -1), (op("mod", 1, 0), None), (op("min", 3, 1, 2), 1), (op("max", 3, 1, 2), 3),
    (op("add", 2 ** 53, 1), None), (op("mul", 2 ** 30, 2 ** 30), None), (op("add", 1, "2"), None), (op("add", 1, True), None), (op("add", 1.5, 1), None),
    (op("lower", "AbC"), "abc"), (op("upper", "AbC"), "ABC"), (op("trim", "  a b \n"), "a b"), (op("concat", "a", "b", "c"), "abc"),
    (op("concat", "a", 1), None), (op("split", "a,b,,c", ","), ["a", "b", "", "c"]), (op("split", "abc", ""), None),
    (op("join", ["a", "b"], "-"), "a-b"), (op("join", ["a", 1], "-"), None), (op("replace", "a.b.c", ".", "/"), "a/b/c"), (op("replace", "ab", "", "x"), None),
    (op("slice", "abcdef", 1, 3), "bc"), (op("slice", "abcdef", -2), "ef"), (op("slice", [1, 2, 3], 1), [2, 3]), (op("slice", 5, 1), None),
    (op("starts_with", "abc", "ab"), True), (op("starts_with", "abc", "b"), False),
    (op("url_host", "https://Docs.Example.com:8443/a?b=1"), "docs.example.com"), (op("url_host", "ftp://example.com/x"), None),
    (op("url_host", "not a url"), None), (op("url_host", "https://[::1/"), None),
    (op("email_domain", "ana@Example.COM"), "example.com"), (op("email_domain", "a@b@c.com"), None), (op("email_domain", "nobody"), None),
    (op("to_int", "42"), 42), (op("to_int", 3.0), 3), (op("to_int", "4.5"), None), (op("to_text", 5), "5"), (op("to_text", True), "true"), (op("to_text", [1]), None),
    (op("time_of", 0), "1970-01-01T00:00:00Z"), (op("time_of", 1765700000), "2025-12-14T08:13:20Z"), (op("time_of", -1), None), (op("time_of", 2 ** 40), None),
    (op("now_plus", 366 * 86400 + 1), None), (op("now_plus", "60"), None),
    (op("len", "abc"), 3), (op("len", [1, 2]), 2), (op("len", 5), None), (op("first", [7, 8]), 7), (op("last", [7, 8]), 8), (op("first", []), None),
    (op("at", [7, 8, 9], 1), 8), (op("at", [7, 8, 9], -1), 9), (op("at", [7], 3), None),
    (op("sum", [1, 2, 3]), 6), (op("sum", []), 0), (op("sum", [1, "2"]), None), (op("count", [1, None, "x"]), 2),
    (op("max_of", [3, 9, 2]), 9), (op("min_of", ["b", "a"]), "a"), (op("max_of", [1, "a"]), None), (op("max_of", []), None),
    (op("unique", ["a", "b", "a", 1, 1.0]), ["a", "b", 1]),
    (op("if", True, "y", "n"), "y"), (op("if", False, "y", "n"), "n"), (op("if", 1, "y", "n"), None),
    (op("coalesce", g("record.nope"), g("record.nil"), "d"), "d"), (op("coalesce", g("record.nope")), None),
    (op("eq", 1, 1.0), True), (op("eq", 1, True), False), (op("lt", 1, 2), True), (op("gt", "b", "a"), True), (op("lt", 1, "2"), False),
    (op("in", "a", ["a", "b"]), True), (op("in", "c", ["a"]), False), (op("in", "a", "abc"), None),
    (op("not", True), False), (op("not", 0), None), (op("and", True, True), True), (op("and", True, False), True and False),
    (op("or", False, True), True), (op("or", False, "x"), None),
    (op("and", g("record.nope"), True), None), (op("and", g("record.nope"), False), False), (op("or", g("record.nope"), True), True),
    (op("or", g("record.nope"), False), None), (op("not", g("record.nope")), None),
    (g("record.who.name"), "Ana"), (g("record.nope"), None),
):
    got = V(x)
    check("%s %s -> %r" % (x["op"], json.dumps(x["args"])[:60], want), got == ((True, want) if want is not None else NO))
check("now_plus 60 is the worker's clock a minute on", V(op("now_plus", 60)) in ((True, now(60)), (True, now(61))))
check("now_plus -60 a minute back", V(op("now_plus", -60)) in ((True, now(-60)), (True, now(-59))))
FIRST = {"add", "sub", "mul", "div", "mod", "min", "max", "lower", "upper", "trim", "concat",
      "split", "join", "replace", "slice", "starts_with", "url_host", "email_domain", "to_int", "to_text", "now_plus", "time_of", "epoch", "field", "len", "first",
      "last", "at", "sum", "count", "max_of", "min_of", "unique", "get", "if", "coalesce", "eq", "lt", "gt", "in", "not", "and", "or"}
check("the first set's 43 ops are all still in the set (seam A only adds)", FIRST <= set(core.ARITY) and len(FIRST) == 43)
check("an absent arg makes the op absent", V(op("add", 1, g("record.nope"))) == NO)
check("if reads only the branch taken", V(op("if", True, "y", op("div", 1, 0))) == (True, "y"))

# ---- nesting ----
check("nested: the domain of a trimmed, lowercased address", V(op("email_domain", op("lower", op("trim", "  Ana@Example.COM ")))) == (True, "example.com"))
check("nested: a copy, a literal and ops mixed", V(op("concat", op("upper", {"copy": "record.who.name"}), ":", op("to_text", op("len", g("record.tags"))))) == (True, "ANA:4"))
check("nested: unique tags, counted", V(op("count", op("unique", g("record.tags")))) == (True, 2))
check("nested: a cursor copy inside an op reads the kept cursor", values.value(op("concat", "p=", {"copy": "cursor"}), ctx, "c2") == (True, "p=c2"))

# ---- the guard: always on, no switch ----
def chain(depth):                      # depth ops, each holding the next, the last holding a literal
    x = 1
    for _ in range(depth): x = op("to_int", x)
    return x
def wide(nodes):                       # one add with nodes - 1 literal args
    return op("add", *([1] * (nodes - 1)))
def refused(x):
    try: language_check._value(x, "v"); return False
    except forms.Bad: return True
check("64 nodes pass the checker", not refused(wide(64)) and V(wide(64)) == (True, 63))
check("65 nodes are refused by the checker", refused(wide(65)))
check("65 nodes are absent at run time", V(wide(65)) == NO)
check("8 deep passes", not refused(chain(8)) and V(chain(8)) == (True, 1))
check("9 deep is refused by the checker", refused(chain(9)))
check("9 deep is absent at run time", V(chain(9)) == NO)
nested65 = op("add", *([op("add", 1, 1)] * 21), 1, 1)     # 1 + 21 * 3 + 2 = 66 nodes over nested ops
check("nodes are counted through nested ops", shape.too_big(nested65) is not None and refused(nested65))
check("the guard takes no setting", not any(k.startswith("BRAIN_OP") for k in os.environ) and not hasattr(core, "GUARD") and bounds.NODES == 64 and bounds.DEPTH == 8)
check("a huge args list is refused, not walked", refused(op("add", *([1] * 100000))))

# ---- the checker ----
check("an op not in the set is refused", refused(op("http_get", "https://x")))
check("a wrong number of args is refused", refused(op("sub", 1, 2, 3)) and refused(op("lower")))
check("get's arg is a copy path", refused(op("get", "node")) and refused(op("get", op("concat", "record.", "x"))) and not refused(g("answer.x")))
check("an arg that is a bad copy is refused", refused(op("lower", {"copy": "nowhere.x"})))
check("an object with op and another key stays a literal", not refused({"op": "nope", "args": [], "x": 1}) and V({"op": "nope", "args": [], "x": 1}) == (True, {"op": "nope", "args": [], "x": 1}))
check("a get is a copy to the answer rule", language_check.copies({"x": op("lower", g("answer.name"))}, "answer") and not language_check.copies({"x": op("lower", g("record.n"))}, "answer"))
check("the clock is seen for fingerprints", core.uses_clock(op("concat", op("now_plus", 0))) and not core.uses_clock(op("lower", "x")))

# ---- each existing form, written as ops, gives the same result ----
same = lambda a, b: values.value(a, ctx) == values.value(b, ctx)
check("{copy} == get", same({"copy": "record.who.name"}, g("record.who.name")) and same({"copy": "record.nope"}, g("record.nope")))
check("a literal == coalesce(literal)", same("lit", op("coalesce", "lit")) and same(42, op("coalesce", 42)))
check("{copy, times} == mul(to_int(get), 10^k)", same({"copy": "record.text", "times": 100}, op("mul", op("to_int", g("record.text")), 100)))
check("{copy, by, times, per} == div(mul(...), per)", same({"copy": "record.base", "by": ["record.count"], "times": 100, "per": 12},
      op("div", op("mul", op("to_int", g("record.base")), op("to_int", g("record.count")), 100), 12)))
check("{copy, per} == div(to_int(get), per)", same({"copy": "record.base", "per": 7}, op("div", op("to_int", g("record.base")), 7)))
check("{copy, as: epoch_ms} == time_of(div(to_int(get), 1000))", same({"copy": "record.ms", "as": "epoch_ms"}, op("time_of", op("div", op("to_int", g("record.ms")), 1000))))
check("{copy, as: at_host} == email_domain(get)", same({"copy": "record.mail", "as": "at_host"}, op("email_domain", g("record.mail")))
      and same({"copy": "record.who.name", "as": "at_host"}, op("email_domain", g("record.who.name"))))
nt = lambda v: values.value(v, ctx)[1][:16]                     # to the minute: two clock reads
check("{now} == now_plus(0)", nt({"now": "time"}) == nt(op("now_plus", 0)))
check("{now, plus_minutes} == now_plus(60 m)", nt({"now": "time", "plus_minutes": 5}) == nt(op("now_plus", 300)))
check("{now, plus_days} == now_plus(86400 d)", nt({"now": "time", "plus_days": 2}) == nt(op("now_plus", 2 * 86400)))
check("mapping int == to_int, string == to_text", convert.convert("int", "12") == V(op("to_int", "12")) and convert.convert("string", 1.5) == V(op("to_text", 1.5)))

# ---- mapping.v1 ----
M = {"kind": "Mapping", "each": "data[*]", "key": "id", "node": {"in": "@seed:x", "kind": "E", "match": "eid"},
     "fields": {"host": op("lower", op("url_host", g("links.home"))), "n": op("add", g("a"), 1), "t": op("coalesce", g("nope"), "x")}, "as": {"n": "string"}}
check("mapping: the checker takes an op field", language_check.check("mapping.schema.json#", M) is None)
got = mapping.apply_mapping(M, {"data": [{"id": "1", "links": {"home": "https://Ex.COM/p"}, "a": 2}, {"id": "2", "a": "z"}]}, 500)
check("mapping: op fields over each item, absent writes nothing", got[1] == [("1", {"host": "ex.com", "n": "3", "t": "x"}, []), ("2", {"t": "x"}, [])])
for f, why in ((op("coalesce", {"value": "x"}), "an object arg"), (op("get", "a[*]"), "a get with no item path"), (op("lower", "x" * 121), "a 121-character literal"),
               (wide(65), "65 nodes"), (chain(9), "9 deep")):
    check("mapping: %s is refused" % why, language_check.check("mapping.schema.json#", dict(M, fields={"f": f})) is not None)
check("mapping: 64 nodes and 8 deep pass", language_check.check("mapping.schema.json#", dict(M, fields={"f": wide(64), "g": chain(8)})) is None)

# ---- automation.v1 positions: set_field, create body, request args ----
B = {"kind": "Automation", "name": "op", "run_as": "11111111-1111-4111-8111-111111111111", "scope": "33333333-3333-4333-8333-333333333333",
     "trigger": {"on": "change", "kind": "Item"}, "steps": [{"action": "set_field", "on": "record", "field": "s", "value": op("upper", g("record.name"))}]}
check("automation: set_field takes an op", language_check.check_automation(B) is None)
check("automation: set_field refuses 65 nodes", language_check.check_automation(dict(B, steps=[dict(B["steps"][0], value=wide(65))])) is not None)

try:
    import jsonschema
    S = {n: json.load(open(os.path.join(HERE, "..", "..", "shared", "contracts", n + ".v1", n + ".schema.json"))) for n in ("automation", "mapping")}
    va = jsonschema.Draft202012Validator({"$ref": "#/$defs/value", "$defs": S["automation"]["$defs"]})
    for x, want in ((op("div", op("mul", g("record.a"), 100), 12), True), (op("nope", 1), False), (op("sub", 1), False), (op("get", "node"), False),
                    (op("lower", {"copy": "record.x"}), True), ({"op": "x", "args": [], "k": 1}, True)):
        check("schema: automation %s %s" % (json.dumps(x)[:50], "accepted" if want else "refused"), va.is_valid(x) == want)
    vm = jsonschema.Draft202012Validator(S["mapping"])
    check("schema: mapping op field accepted", vm.is_valid(M))
    check("schema: mapping object arg refused", not vm.is_valid(dict(M, fields={"f": op("coalesce", {"value": "x"})})))
except ImportError:
    print("skip schema checks: no jsonschema here (shared/checks/gates/contractgoldens runs them in shared/checks/check)")

# ---- the value guard, unique in one pass, keys, fingerprints ----
import time
L = "a" * 120
sq = op("replace", L, "a", L)                                  # 120 -> 14,400 characters
check("replace: 120 x 120 = 14,400 characters is within the guard", V(sq) == (True, "a" * 14400))
blow = L
for _ in range(4): blow = op("replace", blow, "a", L)          # 10 nodes: 120^5 = 24.9 G characters before the fix (207M at 4 levels)
t0 = time.time(); got = V(blow)
check("replace squared four times (the 10-node blowup) is absent, at once", got == NO and time.time() - t0 < 1)
four = op("replace", op("replace", op("replace", L, "a", L), "a", L), "a", L)
check("replace cubed (1.7M characters) is absent: measured before it is built", V(four) == NO)
big = "a" * 70000
check("a 70 KB literal is past the text guard as an arg", V(op("replace", big, "a", big)) == NO and V(op("lower", big)) == NO)
k64 = "a" * 32768
check("concat of two 32 KB texts (64 KB) passes; one character more is absent", V(op("concat", k64, k64)) == (True, k64 * 2) and V(op("concat", k64, k64, "b")) == NO)
dbl = "x" * 100
for _ in range(5): dbl = op("concat", dbl, dbl)               # doubling 5 deep (63 nodes): 3,200 characters
check("concat doubling 5 deep stays exact", V(dbl) == (True, "x" * 3200))
check("join is measured before it builds", V(op("join", [k64, k64], "")) == (True, k64 * 2) and V(op("join", [k64, k64], "-")) == NO)
check("split is measured before it builds: 10,000 items pass, 10,001 are absent", V(op("len", op("split", "," * 9999, ","))) == (True, 10000) and V(op("split", "," * 10000, ",")) == NO)
check("a list arg past 10,000 items is absent", V(op("len", list(range(10001)))) == NO and V(op("len", list(range(10000)))) == (True, 10000))
check("upper that grows a text past the guard is absent", V(op("upper", "\u00df" * 40000)) == NO)
t0 = time.time(); got = V(op("unique", list(range(10000)) * 1))
check("unique of 10,000 distinct ints is one pass (was 11 s at 3,000)", got == (True, list(range(10000))) and time.time() - t0 < 0.5)
check("unique keeps _same: 1 is 1.0, true is not 1, nested values compare by value", V(op("unique", [1, 1.0, True, [1], [1.0], [True], {"a": 1}, {"a": 1.0}, None, None, "1"])) == (True, [1, True, [1], [True], {"a": 1}, None, "1"]))
check("unique past 10,000 items is absent", V(op("unique", [0] * 10001)) == NO)
check("the value guard is fixed, not a setting", bounds.STR_TOP == 65536 and bounds.LIST_TOP == 10000)
# keys: the checker refuses an op tree in a create's or a snapshot's own key; the worker evaluates one that got there anyway
CB = dict(B, steps=[{"action": "create", "in": "@seed:x", "key": op("lower", "K"), "body": {"kind": "E"}}])
check("a create's own key as an op tree is refused by the checker", language_check.check_automation(CB) is not None)
check("key_value evaluates an op tree, never returns the object", values.key_value(op("concat", "k:", g("record.who.name")), ctx) == (True, "k:Ana")
      and values.key_value({"copy": "record.who.name"}, ctx) == (True, "Ana") and values.key_value("lit", ctx) == (True, "lit"))
from core.api.runs import chain
if True:
    T = op("concat", g("record.who.name"), "@", op("now_plus", 0))
    a1 = chain.stable(T, "x", ctx); a2 = chain.stable(T, "y", ctx)
    c2 = dict(ctx, record=dict(ctx["record"], who={"name": "Bo"}))
    check("stable: a clock tree is the same fingerprint run to run", a1 == a2)
    check("stable: a clock tree's data part counts (a changed copy is a new write)", a1 != chain.stable(T, "x", c2) and a1["data"] == (True, "Ana@1970-01-01T00:00:00Z"))
    check("stable: an op tree without the clock fingerprints its value", chain.stable(op("lower", g("record.who.name")), "ana", ctx) == "ana")
    check("stable: a body with a clock tree field keeps the other fields' values", chain.stable({"kind": "E", "t": T}, {"kind": "E", "t": "z"}, ctx)["kind"] == "E")

# ---- unique under colliding ints, the work budget, {now} inside a tree ----
P61 = 2 ** 61 - 1
coll = [k * P61 for k in range(1, 10001)]                     # every one hashes alike as an int
t0 = time.time(); got = V(op("unique", coll))
check("unique of 10,000 ints that collide as int hashes is absent (past 2^53), at once", got == NO and time.time() - t0 < 0.5)
small = [k * 2 ** 39 for k in range(1, 10001)]                # within 2^53: keyed as text, one pass
t0 = time.time(); got = V(op("unique", small))
check("unique of 10,000 large whole numbers within 2^53 is one pass", got == (True, small) and time.time() - t0 < 0.5)
fl = [float(k) * 2 ** 40 + 0.5 for k in range(1, 10001)]
t0 = time.time(); got = V(op("unique", fl))
check("unique of 10,000 fractions is one pass", got == (True, fl) and time.time() - t0 < 0.5)
many = op("concat", *[op("to_text", op("len", op("unique", list(range(10000))))) for _ in range(21)])   # 21 uniques of 10,000 in one tree
t0 = time.time(); got = V(many)
check("21 uniques of 10,000 in one tree: past the 100,000-visit budget, absent, at once", got == NO and time.time() - t0 < 2)
check("10 uniques of 10,000 fit the budget", V(op("add", *[op("len", op("unique", list(range(10000)))) for _ in range(10)])) == (True, 100000))
check("the budget is per evaluation", V(op("len", op("unique", list(range(10000))))) == (True, 10000) and V(op("len", op("unique", list(range(10000))))) == (True, 10000))
check("uses_clock sees a {now} arg inside a tree", core.uses_clock(op("concat", "at ", {"now": "time"})) and core.uses_clock(op("lower", op("concat", {"now": "time", "plus_days": 1}))))
if True:
    T2 = op("concat", g("record.who.name"), {"now": "time"})
    check("stable: a tree with a {now} arg keeps its template and data part", chain.stable(T2, "x", ctx) == chain.stable(T2, "y", ctx) and chain.stable(T2, "x", ctx) != chain.stable(T2, "x", c2))

# field: a path inside a computed value; its path is a literal
check("field reads inside a computed value", values.value(op("field", op("last", g("record.rows")), "who.id"), {"record": {"rows": [{"who": {"id": 1}}, {"who": {"id": 2}}]}}) == (True, 2))
check("field: a present null is present", values.value(op("field", g("record.o"), "x"), {"record": {"o": {"x": None}}}) == (True, None))
for what, x, p_ in (("a missing key", {"a": 1}, "b"), ("past a scalar", {"a": 1}, "a.b"), ("of a list", [1], "a"), ("of a text", "t", "a"), ("of null", None, "a")):
    check("field %s is absent" % what, values.value(op("field", g("record.o"), p_), {"record": {"o": x}}) == NO)
check("field of an absent value is absent", V(op("field", g("record.no"), "a")) == NO)
for what, p_ in (("a computed path", op("lower", "A")), ("a copy as path", {"copy": "record.o"}), ("an index", "a[0]"), ("an empty path", ""), ("a number", 1)):
    check("field with %s is refused" % what, refused(op("field", g("record.o"), p_)))
check("field: what its value reads is still seen", core.paths(op("field", g("record.o"), "fact.x")) == ["record.o"])

print("%s: %d failed" % ("PASS" if not failed else "FAIL", failed))
sys.exit(1 if failed else 0)
