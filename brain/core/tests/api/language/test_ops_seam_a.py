"""Seam A: the op set's list, text, whole-number and exact-decimal ops in
core/api/language/ops/shape.py, each with what computes and what is absent; the closed op list in language.v2 equals the code's."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import forms
from core.api.language.ops import core
from core.api.language import values
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys
HERE = os.path.join(BRAIN, "core", "tests"); 

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

op = lambda name, *args: {"op": name, "args": list(args)}
ctx = {"record": {"rows": [{"a": 1}, {"a": 2}, {"b": 3}], "price": "19.99"}, "prev": {}, "fact": None, "node": "11111111-1111-4111-8111-111111111111"}
V = lambda x: values.value(x, ctx)
for x, want in (
    (op("list", 1, "a", None), [1, "a", None]), (op("reverse", [1, 2, 3]), [3, 2, 1]), (op("reverse", "ab"), None),
    (op("sort", [3, 1, 2]), [1, 2, 3]), (op("sort", ["b", "a"]), ["a", "b"]), (op("sort", [1, "a"]), None), (op("sort", []), []),
    (op("flatten", [[1, 2], 3, [4]]), [1, 2, 3, 4]), (op("flatten", 5), None), (op("compact", [1, None, 2]), [1, 2]),
    (op("index_of", [1, 2, 3], 2), 1), (op("index_of", [1, 2], 9), -1), (op("index_of", [1.0, 2], 1), 0), (op("index_of", "hello", "ll"), 2),
    (op("contains", [1, 2], 2), True), (op("contains", "abc", "d"), False), (op("contains", 5, 1), None),
    (op("pluck", {"op": "get", "args": ["record.rows"]}, "a"), [1, 2, None]), (op("pluck", "x", "a"), None),
    (op("ends_with", "abc", "bc"), True), (op("ends_with", "abc", 1), None),
    (op("pad_left", "7", 3, "0"), "007"), (op("pad_left", "1234", 3, "0"), "1234"), (op("pad_left", "7", 3, "00"), None), (op("pad_left", "7", 10 ** 6, "0"), None),
    (op("abs", -4), 4), (op("abs", "4"), None), (op("clamp", 15, 0, 10), 10), (op("clamp", -1, 0, 10), 0), (op("clamp", 1, 5, 0), None),
    (op("dec", "1.50"), "1.5"), (op("dec", 3), "3"), (op("dec", 1.5), None), (op("dec", "1e5"), None), (op("dec", "-0.0"), "0"),
    (op("dec_add", "0.1", "0.2"), "0.3"), (op("dec_add", {"op": "get", "args": ["record.price"]}, "0.01"), "20"),
    (op("dec_sub", "1", "0.75"), "0.25"), (op("dec_mul", "19.99", 3), "59.97"), (op("dec_mul", "0.000000001", "0.000000001", "0.1"), "0"),
    (op("dec_div", "10", "3", 4), "3.3333"), (op("dec_div", "2", "3", 2), "0.67"), (op("dec_div", "1", "0", 2), None), (op("dec_div", "1", "3", 19), None),
    (op("dec_round", "2.345", 2), "2.34"), (op("dec_round", "2.355", 2), "2.36"), (op("dec_cmp", "1.10", "1.1"), 0), (op("dec_cmp", "2", "10"), -1),
    (op("dec_int", "-7.9"), -7), (op("dec_int", "12"), 12), (op("dec_mul", "9" * 30, "9" * 30), None),
):
    got = V(x)
    check("%s%s -> %r" % (x["op"], json.dumps(x["args"])[:50], want), got == ((False, None) if want is None else (True, want)))

# the checker: a pluck's path is a literal, as field's
for bad, why in ((op("pluck", [1], {"op": "get", "args": ["record.p"]}), "computed pluck path"), (op("nope", 1), "an op outside the set")):
    try: core.check(bad, "t", lambda a, w: None, forms.MPATH); check(why + " refused", False)
    except forms.Bad: check(why + " refused", True)

# the closed list in language.v2 is the code's
sch = json.load(open(os.path.join(HERE, "..", "..", "shared", "contracts", "language.v2", "words.schema.json")))
named = set()
for alt in sch["$defs"]["op_call"]["anyOf"]:
    o = alt["properties"]["op"]; named |= set(o.get("enum", [])) | ({o["const"]} if "const" in o else set())
check("language.v2's op_call names exactly the code's ops", named == set(core.ARITY))
print("%d failed" % failed); sys.exit(1 if failed else 0)
