"""The view catalog's generic reader (words/catalog.py): no view words of its own. The catalog is the providing package's file;
here a small one of the same keywords. Refusals are a JSON pointer and a sentence; the guards hold (size, depth, pattern cost,
steps); an integer is never a bool; a $ref is to the part's own #/$defs only."""

import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.words import catalog
from pkg.words import contract as c

failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


def refused(raw, where=None):
    try: catalog.read(raw if isinstance(raw, (bytes, str)) or raw is None else json.dumps(raw)); return False
    except c.Misfit as e: return where is None or e.pointer == where


part = {"type": "object", "additionalProperties": False, "$defs": {"secs": {"type": "integer", "minimum": 1}},
        "properties": {"a": {"type": "string", "maxLength": 3}, "n": {"$ref": "#/$defs/secs"},
                       "m": {"type": "object", "additionalProperties": {"enum": ["x", "y"]}},
                       "k": {"oneOf": [{"type": "string"}, {"type": "array", "minItems": 1}]}},
        "dependentRequired": {"n": ["a"]}}
cat = catalog.read(json.dumps({"version": 1, "parts": {"collection": part}}))
m = lambda v: c.misfit(cat, "collection", v, "/view")
check("a value that fits", m({"a": "ab", "n": 3}) is None)
check("a key it may not hold, as a pointer", m({"z": 1}) == ("/view/z", "is not a key it may hold"), m({"z": 1}))
check("a bool is no integer", m({"a": "x", "n": True}) == ("/view/n", "is not an integer"), m({"a": "x", "n": True}))
check("a $ref's minimum", m({"a": "x", "n": 0}) == ("/view/n", "is at least 1"))
check("dependentRequired", m({"n": 2}) == ("/view", "has n, so it needs a"))
check("enum under additionalProperties, ~ and / escaped", m({"m": {"a/b~": "z"}}) == ("/view/m/a~1b~0", 'is one of "x", "y"'), m({"m": {"a/b~": "z"}}))
check("oneOf", m({"k": []}) == ("/view/k", "must fit exactly one of its 2 forms"))
check("a part the catalog does not hold fits nothing", c.misfit(cat, "record", {"z": 1}) == ("/", "the catalog has no part record"))
check("version is a whole number from 1", refused({"version": True, "parts": {}}, "/version") and refused({"version": 0, "parts": {}}, "/version"))
check("only version, parts and $comment", refused({"version": 1, "parts": {}, "x": 1}, "/"))
check("a keyword it does not check", refused({"version": 1, "parts": {"p": {"format": "date"}}}, "/parts/p"))
check("a $ref outside #/$defs: nothing fetched", refused({"version": 1, "parts": {"p": {"$ref": "https://example.com/s.json"}}}, "/parts/p/$ref"))
check("a $ref to a missing $defs entry", refused({"version": 1, "parts": {"p": {"$ref": "#/$defs/none"}}}, "/parts/p/$ref"))
check("a nested-quantifier pattern", refused({"version": 1, "parts": {"p": {"pattern": "^(a+)+$"}}}, "/parts/p/pattern"))
check("a pattern over PATTERN_CHARS", refused({"version": 1, "parts": {"p": {"pattern": "a" * (c.PATTERN_CHARS + 1)}}}, "/parts/p/pattern"))
check("not a regular expression", refused({"version": 1, "parts": {"p": {"pattern": "("}}}, "/parts/p/pattern"))
check("not JSON, no file, over CATALOG_BYTES", refused(b"{") and refused(None) and refused(b" " * (c.CATALOG_BYTES + 1)))
deep = 1
for _ in range(c.DEPTH + 2): deep = [deep]
check("deep enum values are a refusal, never a RecursionError", refused({"version": 1, "parts": {"p": {"enum": [deep]}}}))
nest = {}
x = nest
for _ in range(c.DEPTH + 2): x["a"] = {}; x = x["a"]
loose = catalog.read(json.dumps({"version": 1, "parts": {"p": {"$defs": {"o": {"type": "object", "additionalProperties": {"$ref": "#/$defs/o"}}}, "$ref": "#/$defs/o"}}}))
check("a value deeper than DEPTH", "nested deeper" in (c.misfit(loose, "p", nest) or ("", ""))[1], c.misfit(loose, "p", nest))
blow = {"anyOf": [{"anyOf": [{"anyOf": [{"type": "string"}] * 8}] * 8}] * 8}
many = catalog.read(json.dumps({"version": 1, "parts": {"p": {"type": "array", "items": blow}}}))
check("at most STEPS schema steps per value", "schema steps" in (c.misfit(many, "p", ["x"] * 60) or ("", ""))[1], c.misfit(many, "p", ["x"] * 60))

check("a keyword value of the wrong type is a refusal", refused({"version": 1, "parts": {"p": {"minLength": "x"}}}, "/parts/p/minLength")
      and refused({"version": 1, "parts": {"p": {"required": "a"}}}, "/parts/p/required") and refused({"version": 1, "parts": {"p": {"anyOf": []}}}, "/parts/p/anyOf"))
pat = catalog.read(json.dumps({"version": 1, "parts": {"p": {"type": "string", "pattern": "^(a|aa)+$"}}}))
check("a pattern never runs on a string over TEXT_CHARS", (c.misfit(pat, "p", "a" * (c.TEXT_CHARS + 1)) or ("", ""))[1].startswith("is over"))
check("a pattern runs on a string within TEXT_CHARS", c.misfit(pat, "p", "aaaa") is None)

print("catalog_test:", "FAILED %d" % failed if failed else "all passed")
# data only: no raw HTML, no script link, no link to another origin, in a value (keys too) or the catalog's own const and enum
loose = catalog.read(json.dumps({"version": 1, "parts": {"collection": {"type": "object"}}}))
d = lambda v: c.misfit(loose, "collection", v, "/view")
for s in ["<script>x</script>", "<img src=x onerror=1>", "</div>", "<!-- x", "<b>bold", "<x a=1>", "<svg/onload=1>",
          "javascript:alert(1)", " Java\tScript:x", "vbscript:x", "data:text/html,x", "http://evil.example", "//evil.example",
          "mailto:a@b", "file:///etc/passwd", "/\\evil.example", "\\\\evil.example", "\\/evil.example", "http:\\\\evil.example",
          "<x/onfocus=alert(1) autofocus tabindex=1>", "<details/open/ontoggle=alert(1)>", "<x.y onclick=alert(1)>",
          "<a.b/onclick=1>", "<x:y.z\tonclick=1>"]:
    check("refused as not data: %r" % s, bool(d({"t": s})) and d({"t": s})[0] == "/view/t", d({"t": s}))
for s in ["How many <kind>?", "<package>@<version>", "a < b and c > d", "Your data: each service", "Note: it is",
          "https://vexa.ai/x", "HTTPS://vexa.ai", "/v1/bytes/1", "?o=1", "#part"]:
    check("words and same-origin links pass: %r" % s, d({"t": s}) is None, d({"t": s}))
check("a key is checked too", d({"<script>": 1}) == ("/view/<script>", "is a key that holds raw HTML"), d({"<script>": 1}))
check("a list item, with its pointer", d({"l": ["ok", "//x"]})[0] == "/view/l/1", d({"l": ["ok", "//x"]}))
check("a catalog const that is not data refuses the catalog", refused({"version": 1, "parts": {"collection": {"const": "javascript:x"}}}, "/parts/collection/const"))
check("a catalog enum that is not data refuses the catalog", refused({"version": 1, "parts": {"collection": {"enum": ["a", "<iframe>"]}}}, "/parts/collection/enum/1"))

# the raw-HTML guard is linear: a long value of a tag name and spaces with no = (quadratic under [\s/]+[^<>]*=) stays fast
import time
for s in ["<zq" + " " * 200000, "<zq" + "/ " * 100000, ("<zq " + "b " * 50) * 2000]:
    t0 = time.perf_counter(); r = c.unsafe(s); took = time.perf_counter() - t0
    check("a long value is judged fast (%d chars, %.3f s)" % (len(s), took), took < 0.5 and not r, (took, r))

sys.exit(1 if failed else 0)
