"""A value against a schema, read with one small reader that knows the words of JSON Schema that KNOWN lists and refuses a schema that
uses any other, and a string against what only data may hold: no HTML, no script, no link to another origin."""
import json
import re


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
            "noscript|noembed|noframes|picture|portal|xmp|plaintext|listing|label|fieldset|legend|output|canvas|use|"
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
    """None when value fits the catalog's part, else (JSON pointer, one sentence); a part the catalog lacks fits nothing"""
    sc = catalog["parts"].get(part)
    if sc is None:
        return _data(value, at) or (at or "/", "the catalog has no part %s" % part)
    return _Walk(sc).err(sc, value, at) or _data(value, at)
