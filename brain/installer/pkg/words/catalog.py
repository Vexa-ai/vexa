"""Catalog.py · the view catalog's generic reader (the UI kinds seam).

The catalog is one file in the one package that says provides = ["view.catalog"] (the Shell): view.catalog.json,
    {"version": N, "parts": {"<part>": <schema>, ...}}
version a whole number that only goes up; each part a JSON Schema (2020-12) of one thing a package declares. pkg holds no view
words of its own (the core word gate): which part checks what is named in PARTS below, generically, and everything a view may say
is the catalog's. Two parts are read: "nav", an Entry itself, and "collection", its view (the list pages). The record pages' part comes with field
binding (step 4).

The reader checks exactly these keywords: type, properties, additionalProperties, required, enum, const, minLength, maxLength,
pattern, items, minItems, maxItems, uniqueItems, minProperties, maxProperties, propertyNames, anyOf, oneOf, allOf, not, if/then,
dependentRequired, minimum, maximum, $ref (to the part's own #/$defs only: nothing is fetched). Any other keyword refuses the
catalog, so it can never say more than is checked. An integer is never a bool. A refusal is a JSON pointer and one sentence.

Data only:
every string a value holds, its keys too, and every string of the catalog file itself (keys, const, enum, title, description,
$comment, pattern, the docs part: the whole file), is refused when it holds
- raw HTML: a tag of an HTML element (<script, <img, <a, </div ...), a tag that carries an attribute, <! or <?, each with
  nothing between < and the name, as a browser reads a tag (a < b is words); an attribute may follow a space or a /. A placeholder in
  angle brackets that names no element ("How many <kind>?", "<package>@<version>") is words, not HTML;
- script: a string that opens with javascript:, vbscript: or data:, as a link would (tabs, newlines and other controls removed
  first, as a browser does); "Your data: each service" is words;
- a link to another origin: a scheme with // that is not https://, a protocol-relative //host (\\ read as /, as browsers do: /\\host, \\/host), or a string that opens with a
  link scheme (mailto:, tel:, file:, blob:, ws: ...). A path (/v1/bytes/x, ?o=id, #part) is same-origin; "Note: it is" is words.
These run after the schema's own keywords, on a value that fits, so a catalog never lets more through than they allow.

Guards (not limits: they stop one oversized input from stalling a compile): the file at most CATALOG_BYTES, every walk of
it at most DEPTH deep, a pattern at most PATTERN_CHARS and never a quantified group that holds a quantifier (catastrophic
backtracking), a string a pattern runs on at most TEXT_CHARS, and at most STEPS schema steps per value checked. Every keyword's
value is checked for its type when the catalog is read, so a bad catalog is a refusal, never a traceback.
"""
import json

from .contract import CATALOG_BYTES, DEPTH, Misfit, _data, _known, esc

FILE = "view.catalog.json"                        # in the providing package's folder
PARTS = {"collection": "an Entry's view", "nav": "an Entry itself"}         # the parts pkg reads, and what each checks


def _depth(x, at, d=0):
    """every value of the file, walked at most DEPTH deep (enum and const values too)"""
    if d > DEPTH:
        raise Misfit(at, "is nested deeper than %d" % DEPTH)
    if isinstance(x, dict):
        for k, v in x.items(): _depth(v, at + "/" + esc(k), d + 1)
    elif isinstance(x, list):
        for i, v in enumerate(x): _depth(v, "%s/%d" % (at, i), d + 1)


def read(raw):
    """the catalog from the provider's file bytes, every part checked; Misfit (a pointer into the file) when it is not one"""
    if not isinstance(raw, (bytes, str)):
        raise Misfit("/", "is missing: the package provides view.catalog and has no %s" % FILE)
    if len(raw) > CATALOG_BYTES:
        raise Misfit("/", "is over %d bytes" % CATALOG_BYTES)
    try: c = json.loads(raw)
    except ValueError as e: raise Misfit("/", "is not JSON (%s)" % e)
    _depth(c, "")
    e = _data(c, "")                    # the whole file is data: no string of it, keys too, holds raw HTML, script or another origin
    if e:
        raise Misfit(e[0], e[1])
    if not isinstance(c, dict) or set(c) - {"$comment", "version", "parts"}:
        raise Misfit("/", "holds version, parts and $comment only")
    v = c.get("version")
    if not (isinstance(v, int) and not isinstance(v, bool) and v >= 1):
        raise Misfit("/version", "is a whole number from 1")
    if not isinstance(c.get("parts"), dict):
        raise Misfit("/parts", "is {part: schema}")
    for name, s in c["parts"].items():
        _known(s, "/parts/" + esc(name), (s.get("$defs") or {}) if isinstance(s, dict) else {})
    return c
