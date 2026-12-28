"""predicate.v1's cases (shared/contracts/predicate.v1/golden/cases.json) through both evaluators: core_when_rec (core/sql/reading/conditions.sql) and
when.holds() (core/api/language/when.py). An evaluator case is {ctx, when, clock, expect}; both answer expect on every one. core_when_rec
gets each case's record as written in the file (a number keeps its exponent or fraction, as a stored body does); holds() gets json.loads, as
the worker reads a body. Every evaluator case's when also passes when.check_where, find's own check. A check case is {text, expect}:
a where as the find door gets it (JSON text, so NaN and Infinity can be written), read as the door reads it (json.loads refusing NaN,
Infinity and -Infinity, then check_where); expect false: refused (400, reason invalid); true: accepted, and its JSON casts to jsonb."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import compare
from core.api.language import when
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import importlib.util, json
from lib import *

TEXT = open(os.path.join(REPO, "shared", "contracts", "predicate.v1", "golden", "cases.json"), encoding="utf-8").read()


class Num(str): pass                                     # a JSON number as written: 1e3 and 1000.0 stay what they are


def dump(x):
    """x as JSON text, each number as the file wrote it"""
    if isinstance(x, Num): return str(x)
    if isinstance(x, dict): return "{" + ", ".join(json.dumps(k) + ": " + dump(v) for k, v in x.items()) + "}"
    if isinstance(x, list): return "[" + ", ".join(dump(v) for v in x) + "]"
    return json.dumps(x)


raw, cases = json.loads(TEXT, parse_float=Num, parse_int=Num), json.loads(TEXT)
checks = [c for c in cases if "text" in c]
raw, cases = [r for r in raw if "ctx" in r], [c for c in cases if "ctx" in c]
def no_constant(c): raise ValueError(c)
def door(text):
    """None when the find door accepts the where text (core/api/reads.py find), else why"""
    try: w = json.loads(text, parse_constant=no_constant, parse_float=compare.exact_number, parse_int=compare.exact_number)
    except ValueError as e: return "not JSON: %s" % e
    return when.check_where(w)
su, app = fresh_db("core_predicate"); C = Checks()
py_bad, sql_bad, chk_bad = [], [], []
for n, (c, r) in enumerate(zip(cases, raw)):
    clock = c["clock"]
    got = when.holds(c["when"], c["ctx"], clock=lambda: clock)
    if got is not c["expect"]: py_bad.append((n, got))
    b = dump(r["ctx"]["record"])
    got = su.execute("SELECT public.core_when_rec(public.b2_json(%s), %s, %s::jsonb, to_timestamp(%s))", (b, b, dump(r["when"]), clock)).fetchone()[0]
    if got is not c["expect"]: sql_bad.append((n, got))
    why = when.check_where(c["when"])
    if why is not None: chk_bad.append((n, why))
C.add("holds() answers every case's expect", not py_bad, "%d cases, %d wrong: %s" % (len(cases), len(py_bad), py_bad[:5]))
C.add("core_when_rec answers every case's expect, on the case as written", not sql_bad, "%d cases, %d wrong: %s" % (len(cases), len(sql_bad), sql_bad[:5]))
C.add("every case's when passes find's check (check_where)", not chk_bad, "%d refused: %s" % (len(chk_bad), chk_bad[:5]))
door_bad, cast_bad = [], []
for n, c in enumerate(checks):
    why = door(c["text"])
    if (why is None) is not c["expect"]: door_bad.append((n, why))
    if why is None:
        try: su.execute("SELECT %s::jsonb", (json.dumps(json.loads(c["text"])),)).fetchone()
        except Exception as e: su.rollback(); cast_bad.append((n, str(e).split("\n")[0]))
C.add("every check case: the door refuses or accepts it as expect says (NaN, Infinity, -Infinity, 1e400, 1e-400, digits a double loses, and 7 or 9 fraction digits refused, at any depth)",
      not door_bad and len(checks) >= 10, "%d check cases, %d wrong: %s" % (len(checks), len(door_bad), door_bad[:5]))
C.add("...and every accepted where casts to jsonb as the door sends it (no 500)", not cast_bad, "%s" % cast_bad[:3])
C.add("the cases pin nested booleans: true never equals 1, false never 0, at any depth, in both evaluators",
      sum(1 for c in cases if c["expect"] is False and any(isinstance(i.get("value"), (list, dict)) and i["op"] in ("eq", "in", "contains")
                                                           for i in next(iter(c["when"].values())) if "op" in i)) >= 4)
C.add("the cases pin a time written with an exponent and one with a fraction (1e3, 1000.0), each read as no time",
      any("1e3" in dump(r["ctx"]) and c["expect"] is False for c, r in zip(cases, raw))
      and any("1000.0" in dump(r["ctx"]) and c["expect"] is False for c, r in zip(cases, raw)))
su.close(); app.close()
finish("conditions", C, "predicate.v1: %d evaluator cases, holds() and core_when_rec each answer every expect; %d check cases as the door reads them" % (len(cases), len(checks)),
       {"cases": len(cases), "check_cases": len(checks), "holds_wrong": len(py_bad), "core_when_wrong": len(sql_bad), "check_where_refused": len(chk_bad),
        "door_wrong": len(door_bad)},
       "core/sql with reading/conditions.sql; core_when_rec called as the stand's superuser (no role is granted it); holds() from core/api/language/when.py")
