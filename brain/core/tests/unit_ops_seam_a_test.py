"""core/tests/unit_ops_seam_a_test.py · seam A (16 Dec 2026): the op set's list, text, whole-number and exact-decimal ops in
core/api/automations_ops.py, each with what computes and what is absent; the closed op list in automation.v1 equals the code's."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "api"))
import automations as A, automations_ops as O

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

op = lambda name, *args: {"op": name, "args": list(args)}
ctx = {"record": {"rows": [{"a": 1}, {"a": 2}, {"b": 3}], "price": "19.99"}, "prev": {}, "fact": None, "node": "11111111-1111-4111-8111-111111111111"}
V = lambda x: A.value(x, ctx)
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
    try: O.check(bad, "t", lambda a, w: None, A.MPATH); check(why + " refused", False)
    except A.Bad: check(why + " refused", True)

# the closed list in automation.v1 is the code's
sch = json.load(open(os.path.join(HERE, "..", "..", "shared", "contracts", "automation.v1", "automation.schema.json")))
named = set()
for alt in sch["$defs"]["op_tree"]["anyOf"]:
    o = alt["properties"]["op"]; named |= set(o.get("enum", [])) | ({o["const"]} if "const" in o else set())
check("automation.v1's op_tree names exactly the code's ops", named == set(O.ARITY))
print("%d failed" % failed); sys.exit(1 if failed else 0)
