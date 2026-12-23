"""A tool input Field(many=True) is a bounded list: max_items compiles to the array's maxItems, and max and pattern bound each
item (items.maxLength, items.pattern), as they bound a single string. A plain string takes pattern too. Generic, in pkg/tools.py
input_schema; Objectives' cites is the first user.

    python3 installer/pkg/tests/many_bounds_test.py
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg.tools import Input, input_schema                    # noqa: E402
from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
import json                                                  # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

s = input_schema([Input("ids", False, None, {"many": True, "max": 80, "max_items": 20, "pattern": "^[a-z0-9-]+$", "required": True}),
                  Input("key", False, None, {"max": 40, "pattern": "^[a-z0-9_]{1,40}$"}),
                  Input("tags", False, None, {"many": True}),
                  Input("rows", False, None, {"many": True, "shape": {}, "max_items": 3, "max": 9})], lambda t: t)["properties"]
check("many=True with max_items: an array with maxItems, each item a string of at most max, of its pattern",
      s["ids"] == {"type": "array", "items": {"type": "string", "maxLength": 80, "pattern": "^[a-z0-9-]+$"}, "maxItems": 20}, s["ids"])
check("a plain string takes pattern beside maxLength", s["key"] == {"type": "string", "maxLength": 40, "pattern": "^[a-z0-9_]{1,40}$"}, s["key"])
check("many=True with nothing more stays as it was: an unbounded string array", s["tags"] == {"type": "array", "items": {"type": "string"}}, s["tags"])
check("a list of shapes takes maxItems; max does not reach into an object", s["rows"] == {"type": "array", "items": {"type": "object"}, "maxItems": 3}, s["rows"])

parts = compile_package(from_disk(PACKAGES), "objectives")
tools = {json.loads(v)["name"]: json.loads(v) for k, v in parts.items() if k.startswith("tools/") and not k.endswith(".seed.json")}
cites = tools["rewrite_section"]["input_schema"]["properties"]["cites"]
check("Objectives' rewrite_section cites: at most 20 ids, each at most 80", cites.get("maxItems") == 20 and cites["items"] == {"type": "string", "maxLength": 80}, cites)
check("write_section's key: a-z, 0-9, _, 1 to 40", tools["write_section"]["input_schema"]["properties"]["key"].get("pattern") == "^[a-z0-9_]{1,40}$")
print("\n%s" % ("all passed" if not failed else "%d FAILED" % failed)); sys.exit(1 if failed else 0)
