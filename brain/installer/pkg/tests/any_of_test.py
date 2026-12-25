"""python3 installer/pkg/tests/any_of_test.py · an Automation's any_of: one rule with alternatives, compiled to one automation per set"""
import ast
import sys

import where  # noqa: F401  (makes `import pkg` work)
from pkg.load import Refused
from pkg.automations import read_automation, alternatives

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok: fails.append(name)


def sets(src):
    return alternatives(read_automation(ast.parse(src).body[0], "test"))


BASE = 'class J(Automation):\n    """j"""\n    scope = S\n    trigger = every(60)\n    steps = [do.set_field(on="record", field="a", value=1)]\n    interval = 60\n    any_of = %s\n'
got = sets(BASE % '{"": [do.require(on="record", field="x", value=1)], "On": [do.require(on="record", field="y", value=2)]}')
check("any_of: one spec per set, at the class and at the class with the suffix", sorted(got) == ["J", "JOn"], sorted(got))
check("any_of: a set's guards come first, then the rule's steps", [len(s.lines["steps"].elts) for s in got.values()] == [2, 2])
for bad, why in (('{"On": [do.require(on="record", field="x", value=1)]}', "no set at the class itself"),
                 ('{"": [do.set_field(on="record", field="x", value=1)]}', "a set that writes"),
                 ('{"": [do.require(on="record", field="x", value=1)], "on": [do.require(on="record", field="y", value=2)]}', "a suffix not CamelCase")):
    try:
        sets(BASE % bad); check("any_of refuses " + why, False)
    except Refused:
        check("any_of refuses " + why, True)

DOC = BASE.replace('"""j"""', '"""Sends the weekly digest"""')
named = sets(DOC % '{"": [do.require(on="record", field="x", value=1)], "Admins": [do.require(on="record", field="y", value=2)]}')
check("any_of: a name that fits keeps every word", named["JAdmins"].doc == "Sends the weekly digest · Admins", named["JAdmins"].doc)
long = sets(BASE.replace('"""j"""', '"""%s"""' % ("word " * 30).strip()) % '{"": [do.require(on="record", field="x", value=1)], "On": [do.require(on="record", field="y", value=2)]}')
check("any_of: a name that does not fit is cut at a word", len(long["JOn"].doc) <= 120 and long["JOn"].doc.endswith("word · On"), long["JOn"].doc)

print("any_of: %s" % ("%d failed" % len(fails) if fails else "all ok"))
sys.exit(1 if fails else 0)
