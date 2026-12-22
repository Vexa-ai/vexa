"""catalog.py · the view catalog's generic reader (the UI kinds seam, arch-ui-kinds.md, 17 Dec 2026).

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
import re

FILE = "view.catalog.json"                        # in the providing package's folder
PARTS = {"collection": "an Entry's view", "nav": "an Entry itself"}         # the parts pkg reads, and what each checks
CATALOG_BYTES, DEPTH, PATTERN_CHARS, STEPS, TEXT_CHARS = 512 * 1024, 32, 300, 20000, 2000   # TEXT_CHARS: the longest string a pattern runs on
KNOWN = {"$schema", "$id", "$comment", "$defs", "$ref", "title", "description", "type", "properties", "additionalProperties",
         "required", "enum", "const", "minLength", "maxLength", "pattern", "items", "minItems", "maxItems", "uniqueItems",
         "minProperties", "maxProperties", "propertyNames", "anyOf", "oneOf", "allOf", "not", "if", "then", "dependentRequired",
         "minimum", "maximum"}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}
NESTED = re.compile(r"\((?:[^()\\]|\\.)*[*+}](?:[^()\\]|\\.)*\)\s*[*+{]")   # (…a+…)+ / (…a*…){n}: a quantified group holding one


ELEMENTS = ("script|style|iframe|frame|frameset|object|embed|applet|img|image|svg|math|link|meta|base|form|input|button|textarea|"
            "select|option|a|area|map|video|audio|source|track|template|slot|html|head|body|div|span|p|b|i|u|s|em|strong|small|big|br|"
            "hr|table|thead|tbody|tr|td|th|ul|ol|li|dl|dt|dd|h[1-6]|pre|code|font|center|marquee|blink|details|summary|dialog|"
            "noscript|noembed|noframes|picture|portal|xmp|plaintext|listing|label|fieldset|legend|output|canvas|svg|use|"
            "foreignobject|animate|set|bgsound|keygen|isindex|param|basefont|nav|section|article|header|footer|main|aside")
HTML = re.compile(r"</?(?:(?:%s)(?![\w-])|[a-z][^\s/<>]*[\s/][^<>]*=)|<[!?]" % ELEMENTS, re.I)   # a tag opens only as <letter, </, <!, <?
SCRIPT = re.compile(r"^(?:javascript|vbscript|data):", re.I)   # as a link: the string opens with it (in a tag, HTML refuses it)
OTHER_ORIGIN = re.compile(r"^(?:(?!https://)(?:[a-z][a-z0-9+.-]*:)?//|(?:mailto|tel|sms|ftp|file|blob|filesystem|ws|wss|http|"
                          r"intent|about|chrome|view-source|ms-[\w-]+):)", re.I)
CONTROLS = re.compile(r"[\x00-\x20\x7f]+")


def unsafe(s):
    """why a string is not data (raw HTML, script, a link to another origin), or None. Never a limit: a guard (rule 5 allows them)"""
    if HTML.search(s):
        return "holds raw HTML"
    bare = CONTROLS.sub("", s).replace("\\", "/")     # browsers read \ as / in a link: /\host and \\host are //host
    if SCRIPT.search(bare):
        return "holds a script link (javascript:, vbscript: or data:)"
    if OTHER_ORIGIN.match(bare):
        return "links to another origin: a link is https:// or a path on this site"
    return None


def _data(v, at, d=0):
    """the first string in v (keys too) that is not data, as (pointer, sentence), or None"""
    if d > DEPTH:
        return at, "is nested deeper than %d" % DEPTH
    if isinstance(v, str):
        why = unsafe(v)
        return (at or "/", why) if why else None
    if isinstance(v, dict):
        for k, x in v.items():
            why = unsafe(str(k))
            if why: return at + "/" + esc(k), "is a key that " + why
            e = _data(x, at + "/" + esc(k), d + 1)
            if e: return e
    if isinstance(v, list):
        for i, x in enumerate(v):
            e = _data(x, "%s/%d" % (at, i), d + 1)
            if e: return e
    return None


class Misfit(Exception):
    """a refusal: pointer (RFC 6901) and one sentence"""
    def __init__(self, pointer, sentence):
        super().__init__("%s: %s" % (pointer or "/", sentence))
        self.pointer, self.sentence = pointer or "/", sentence


def esc(k):
    return str(k).replace("~", "~0").replace("/", "~1")


def _depth(x, at, d=0):
    """every value of the file, walked at most DEPTH deep (enum and const values too)"""
    if d > DEPTH:
        raise Misfit(at, "is nested deeper than %d" % DEPTH)
    if isinstance(x, dict):
        for k, v in x.items(): _depth(v, at + "/" + esc(k), d + 1)
    elif isinstance(x, list):
        for i, v in enumerate(x): _depth(v, "%s/%d" % (at, i), d + 1)


def _known(s, at, defs):
    if isinstance(s, bool):
        return
    if not isinstance(s, dict):
        raise Misfit(at, "is not a schema")
    extra = set(s) - KNOWN
    if extra:
        raise Misfit(at, "uses %s, which pkg does not check" % ", ".join(sorted(extra)))
    for k in ("minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties"):
        if k in s and not (isinstance(s[k], int) and not isinstance(s[k], bool) and s[k] >= 0):
            raise Misfit(at + "/" + k, "is a whole number from 0")
    for k in ("minimum", "maximum"):
        if k in s and not (isinstance(s[k], (int, float)) and not isinstance(s[k], bool)):
            raise Misfit(at + "/" + k, "is a number")
    if "uniqueItems" in s and not isinstance(s["uniqueItems"], bool):
        raise Misfit(at + "/uniqueItems", "is true or false")
    if "required" in s and not (isinstance(s["required"], list) and all(isinstance(x, str) for x in s["required"])):
        raise Misfit(at + "/required", "is a list of keys")
    if "enum" in s and not (isinstance(s["enum"], list) and s["enum"]):
        raise Misfit(at + "/enum", "is a list of at least one value")
    if "dependentRequired" in s and not (isinstance(s["dependentRequired"], dict) and all(
            isinstance(v, list) and all(isinstance(x, str) for x in v) for v in s["dependentRequired"].values())):
        raise Misfit(at + "/dependentRequired", "is {key: [keys]}")
    for k in ("properties", "$defs"):
        if k in s and not isinstance(s[k], dict):
            raise Misfit(at + "/" + k, "is {name: schema}")
    for k in ("anyOf", "oneOf", "allOf"):
        if k in s and not (isinstance(s[k], list) and s[k]):
            raise Misfit(at + "/" + k, "is a list of at least one schema")
    if "type" in s and s["type"] not in ("object", "array", "string", "boolean", "integer", "number"):
        raise Misfit(at + "/type", "is not one type pkg checks")
    if "pattern" in s:
        p = s["pattern"]
        if not (isinstance(p, str) and len(p) <= PATTERN_CHARS) or NESTED.search(p):
            raise Misfit(at + "/pattern", "is over %d characters or quantifies a group that holds a quantifier" % PATTERN_CHARS)
        try: re.compile(p)
        except re.error as e: raise Misfit(at + "/pattern", "is no regular expression (%s)" % e)
    if "$ref" in s:
        r = s["$ref"]
        if not (isinstance(r, str) and r.startswith("#/$defs/") and r[8:] in defs):
            raise Misfit(at + "/$ref", "points nowhere in this part's #/$defs (nothing is fetched)")
    for k in ("items", "additionalProperties", "propertyNames", "not", "if", "then"):
        if k in s: _known(s[k], at + "/" + k, defs)
    for k in ("properties", "$defs"):
        for n, x in (s.get(k) or {}).items(): _known(x, "%s/%s/%s" % (at, k, esc(n)), defs)
    for k in ("anyOf", "oneOf", "allOf"):
        for i, x in enumerate(s.get(k) or []): _known(x, "%s/%s/%d" % (at, k, i), defs)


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


class _Walk:
    def __init__(s, root):
        s.root, s.steps = root, 0

    def err(s, sc, v, at, d=0):
        """the first misfit of v against sc as (pointer, sentence), or None"""
        s.steps += 1
        if s.steps > STEPS: return at, "took more than %d schema steps to check" % STEPS
        if d > DEPTH: return at, "is nested deeper than %d" % DEPTH
        if sc is True: return None
        if sc is False: return at, "is not allowed here"
        if "$ref" in sc:
            e = s.err(s.root["$defs"][sc["$ref"][8:]], v, at, d + 1)
            if e: return e
        t = sc.get("type")
        if t and not _is(v, t): return at, "is not a%s %s" % ("n" if t[0] in "aeiou" else "", t)
        if "const" in sc and not (v == sc["const"] and type(v) is type(sc["const"])): return at, "must be %s" % json.dumps(sc["const"])
        if "enum" in sc and not any(v == x and type(v) is type(x) for x in sc["enum"]):
            return at, "is one of %s" % ", ".join(json.dumps(x) for x in sc["enum"])
        if isinstance(v, str):
            if len(v) < sc.get("minLength", 0): return at, "has at least %d characters" % sc["minLength"]
            if "maxLength" in sc and len(v) > sc["maxLength"]: return at, "has at most %d characters" % sc["maxLength"]
            if "pattern" in sc:
                if len(v) > TEXT_CHARS: return at, "is over %d characters, past what a pattern is run on" % TEXT_CHARS
                if not re.search(sc["pattern"], v): return at, "does not match %s" % sc["pattern"]
        if _is(v, "number"):
            if "minimum" in sc and v < sc["minimum"]: return at, "is at least %s" % sc["minimum"]
            if "maximum" in sc and v > sc["maximum"]: return at, "is at most %s" % sc["maximum"]
        if isinstance(v, list):
            if len(v) < sc.get("minItems", 0): return at, "holds at least %d items" % sc["minItems"]
            if "maxItems" in sc and len(v) > sc["maxItems"]: return at, "holds at most %d items" % sc["maxItems"]
            if sc.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in v}) != len(v): return at, "holds an item twice"
            if "items" in sc:
                for i, x in enumerate(v):
                    e = s.err(sc["items"], x, "%s/%d" % (at, i), d + 1)
                    if e: return e
        if isinstance(v, dict):
            if len(v) < sc.get("minProperties", 0): return at, "holds at least %d keys" % sc["minProperties"]
            if "maxProperties" in sc and len(v) > sc["maxProperties"]: return at, "holds at most %d keys" % sc["maxProperties"]
            for k in sc.get("required", []):
                if k not in v: return at, "needs %s" % k
            for k, need in sc.get("dependentRequired", {}).items():
                if k in v and any(n not in v for n in need): return at, "has %s, so it needs %s" % (k, ", ".join(need))
            props = sc.get("properties", {})
            for k, x in v.items():
                if "propertyNames" in sc:
                    e = s.err(sc["propertyNames"], k, at + "/" + esc(k), d + 1)
                    if e: return e[0], "is a key it may not be"
                sub = props.get(k, sc.get("additionalProperties", True))
                if sub is False: return at + "/" + esc(k), "is not a key it may hold"
                e = s.err(sub, x, at + "/" + esc(k), d + 1)
                if e: return e
        for x in sc.get("allOf", []):
            e = s.err(x, v, at, d + 1)
            if e: return e
        if "anyOf" in sc:
            es = [s.err(x, v, at, d + 1) for x in sc["anyOf"]]
            if all(es): return es[0] if len(es) == 1 else (at, "fits none of its %d forms" % len(es))
        if "oneOf" in sc and sum(s.err(x, v, at, d + 1) is None for x in sc["oneOf"]) != 1:
            return at, "must fit exactly one of its %d forms" % len(sc["oneOf"])
        if "not" in sc and s.err(sc["not"], v, at, d + 1) is None: return at, "is a value it may not be"
        if "if" in sc and "then" in sc and s.err(sc["if"], v, at, d + 1) is None:
            e = s.err(sc["then"], v, at, d + 1)
            if e: return e
        return None


def _is(v, t):
    if t == "integer": return isinstance(v, int) and not isinstance(v, bool)
    if t == "number": return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, TYPES[t])


def misfit(catalog, part, value, at=""):
    """None when value fits the catalog's part (or the catalog has no such part), else (JSON pointer, one sentence)"""
    sc = catalog["parts"].get(part)
    if sc is None:
        return None
    return _Walk(sc).err(sc, value, at) or _data(value, at)
