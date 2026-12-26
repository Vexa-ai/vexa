"""The multiplied value: {copy, by, times?, per?}: whole numbers multiplied, times
10^k, floor-divided by per; refused when a part is absent, not whole, negative or past 2^53; checked by the core's checker and schema"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import forms
from core.api.language import values
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys
HERE = os.path.join(BRAIN, "core", "tests"); 

failed = 0
def check(name, ok):
    global failed
    print(("ok   " if ok else "FAIL ") + name); failed += 0 if ok else 1

ctx = {"record": {"base": 1200, "count": 3, "text": "5", "neg": -1, "big": 2 ** 52, "frac": 1.5}}
P = lambda **k: dict({"copy": "record.base"}, **k)
check("amount x count", values.value(P(by=["record.count"]), ctx) == (True, 3600))
check("a year's amount brought to a twelfth, in hundredths (x100 / 12)", values.value(P(by=["record.count"], times=100, per=12), ctx) == (True, 30000))
check("floor division", values.value(P(per=7), ctx) == (True, 171))
check("a string of digits is whole", values.value(P(by=["record.text"]), ctx) == (True, 6000))
check("an absent part is not ok", values.value(P(by=["record.none"]), ctx)[0] is False)
check("a negative part is not ok", values.value(P(by=["record.neg"]), ctx)[0] is False)
check("a fraction is not ok", values.value(P(by=["record.frac"]), ctx)[0] is False)
check("past 2^53 is not ok", values.value({"copy": "record.big", "by": ["record.count"]}, ctx)[0] is False)
check("times stays as it was", values.value({"copy": "record.count", "times": 10}, ctx) == (True, 30))
check("a plain copy stays as it was", values.value({"copy": "record.count"}, ctx) == (True, 3))

def refused(v):
    try: language_check._value(v, "v"); return False
    except forms.Bad: return True
check("the checker takes a multiplied value", not refused(P(by=["record.count"], times=100, per=12)))
check("per 0 is refused", refused(P(per=0)))
check("times 3 is refused", refused(P(by=["record.count"], times=3)))
check("four by paths are refused", refused(P(by=["record.a", "record.b", "record.c", "record.d"])))
check("a multiplied value reads answer.* through by (each_linked's rule sees it)", language_check.copies({"x": P(by=["answer.n"])}, "answer"))

# the schema: a set_field with a multiplied value is accepted, a bad per refused
try:
    import jsonschema
    schema = json.load(open(os.path.join(HERE, "..", "..", "shared", "contracts", "automation.v1", "automation.schema.json")))
    v = jsonschema.Draft202012Validator({"$ref": "#/$defs/value", "$defs": schema["$defs"]})
    check("schema: a multiplied value", v.is_valid(P(by=["record.count"], times=100, per=12)))
    check("schema: per 0 refused", not v.is_valid(P(per=0)))
    check("schema: an unknown key refused", not v.is_valid(P(by=["record.count"], plus=1)))
except ImportError:
    print("skip schema checks (no jsonschema)")
print("value_multiplied: %s" % ("all ok" if not failed else "%d failed" % failed)); sys.exit(1 if failed else 0)
