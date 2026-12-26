"""Offline: no database, no server. A declared tool's input door (core/api/tools/call.py check) refuses a value past the
bounds its Field states, with a 400 naming the input (a record_forecast stored p_target at 19 characters
against max=12, and change at 1020 against max=1000, because check read only type and enum):
  python3 core/tests/api/tools/test_input_max.py
  * the schema pkg compiles from Field(max=..) (installer/pkg/tools.py input_schema) carries maxLength, and the door refuses past it;
  * at the max, and under it, passes; a number past maximum, a string off its pattern, a list past maxItems or with an item past
    its maxLength are refused; a field the call leaves out (an edit that does not touch it) is not judged at all."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import errors
from core.api.tools import call
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import importlib.abc, importlib.machinery, os, sys, types
HERE = os.path.join(BRAIN, "core", "tests", "mcp")
sys.path.insert(0, os.path.join(BRAIN, "installer"))


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):   # as test_tool_door.py: server.py loads with no database driver
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] not in self.ROOTS: return None
        if importlib.machinery.PathFinder.find_spec(name.split(".")[0]) is not None: return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []; m.__getattr__ = lambda a: type(a, (Exception,), {}); return m
    def exec_module(self, m): pass


sys.meta_path.append(_Stub())
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")
from pkg.tools import Input, input_schema

C = client.Checks()


def door(sch, args):
    try: call.check(sch, args); return "ok"
    except errors.Fail as e: return (e.status, e.msg)


# ---- 1. the schema pkg compiles from the Fields record_forecast declares ------------------------------------------------------------
F = input_schema([Input("round", False, None, {"integer": True, "required": True}),
                  Input("p_target", False, None, {"max": 12, "required": True}),
                  Input("change", False, None, {"max": 1000, "required": True}),
                  Input("why", False, None, {"max": 20})], None)
C.add("1 Field(max=12) compiles to maxLength 12", F["properties"]["p_target"].get("maxLength") == 12, F["properties"]["p_target"])
ok = {"round": 48, "p_target": "0.96", "change": "x" * 1000}
C.add("1 within every max, the door lets the call through", door(F, ok) == "ok", door(F, ok))
r = door(F, dict(ok, p_target="0.96 by 31 Dec 2031"))
C.add("1 p_target at 19 characters past max 12: a 400 naming the input", r[0] == 400 and "'p_target'" in r[1] and "19" in r[1] and "12" in r[1], r)
r = door(F, dict(ok, change="x" * 1020))
C.add("1 change at 1020 past max 1000: a 400 naming the input", r[0] == 400 and "'change'" in r[1] and "1020" in r[1], r)
C.add("1 exactly at the max passes", door(F, dict(ok, p_target="x" * 12)) == "ok")
C.add("1 an optional input left out is not judged", door(F, ok) == "ok" and "why" not in ok)

# ---- 2. an edit that leaves an over-max field alone: the door judges only what is sent -------------------------------------------
E = input_schema([Input("record", True, "Node", {"required": True}), Input("title", False, None, {"max": 5}),
                  Input("detail", False, None, {"max": 10})], lambda t: t)
C.add("2 an edit that sends only detail (title, stored long before, untouched) passes",
      door(E, {"record": "3312f60b-599e-8aea-90b8-6a1365be1689", "detail": "short"}) == "ok")
r = door(E, {"record": "3312f60b-599e-8aea-90b8-6a1365be1689", "title": "much too long"})
C.add("2 an edit that sends title past its max is refused", r[0] == 400 and "'title'" in r[1], r)

# ---- 3. the other bounds the compiler writes ------------------------------------------------------------------------------------
B = input_schema([Input("n", False, None, {"integer": True, "max": 10, "min": 1}),
                  Input("day", False, None, {"max": 10, "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"}),
                  Input("tags", False, None, {"many": True, "max": 4, "max_items": 2})], None)
for why, args in (("a number past maximum", {"n": 11}), ("a number under minimum", {"n": 0}),
                  ("a string off its pattern", {"day": "19 Dec"}), ("a list past maxItems", {"tags": ["a", "b", "c"]}),
                  ("a list item past its maxLength", {"tags": ["abcde"]})):
    r = door(B, args)
    C.add("3 %s is refused with a 400" % why, r != "ok" and r[0] == 400, r)
C.add("3 within every bound passes", door(B, {"n": 10, "day": "2026-12-19", "tags": ["ab", "cd"]}) == "ok")

C.done("input_max_test")
