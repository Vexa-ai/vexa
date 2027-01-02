"""What a Field and a Ref say of a value: as a Kind keeps it, as the core checks it, and as somebody who calls a Tool fills it in."""
from installer import Refused
from installer.read.values import Call
from installer.to_nodes.names import ANY

SAYS = {"max", "min", "values", "required", "many", "integer", "pattern", "shape", "note", "html", "time"}
_DAY, _MOMENT = "[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])", "T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]([.][0-9]{1,6})?Z"
TIMES = {"day": (_DAY, "2030-01-31"), "moment": (_DAY + _MOMENT, "2030-01-31T10:00:00Z, in UTC"),       # how it is written, as core/sql/packages/kinds.sql has it, and how it is told
         "any": ("%s(%s)?" % (_DAY, _MOMENT), "2030-01-31, or 2030-01-31T10:00:00Z in UTC")}


def is_field(said): return isinstance(said, Call) and said.word in ("Field", "Ref")


def field(said, names):
    """{max, values, required, note ..}, with `of`, the Kind a Ref names. `shape`: what stands in one that is no plain text, in words"""
    unknown = sorted(set(said.named) - SAYS)
    if unknown: raise Refused("miswritten", "a %s does not say %s" % (said.word, ", ".join(unknown)), said.where)
    out = {word: value for word, value in said.named.items() if value is not None}
    if len(said.given) != (0 if said.word == "Field" else 1): raise Refused("miswritten", "Field(..) or Ref(<a Kind>, ..)", said.where)
    if said.word == "Ref": out["of"] = kind_named(said.given[0], names, said.where)
    for word, value in out.items():
        if isinstance(value, Call): raise Refused("miswritten", "%s of a %s stands there as it is, and is not worked out" % (word, said.word), said.where)
    values = out.get("values")
    if "values" in out and (not isinstance(values, list) or not values or any(values.count(one) > 1 for one in values)):
        raise Refused("miswritten", "values is a list of what it may be, each once", said.where)
    if "time" in out and (out["time"] not in TIMES or {"many", "integer", "values", "pattern", "shape", "html", "min", "max"} & set(out)):
        raise Refused("miswritten", "time is day, moment or any, and stands with required and note alone", said.where)
    return out


def kind_named(said, names, at):
    """Ref(Kind): any Node"""
    return "Node" if said == ANY else names.kind(said, at)


def fields_only(word):
    for name, said in word.own.items():
        if not is_field(said): word.refuse("%s is a Field or a Ref" % name)
        if said.named.get("html"): word.refuse("%s: html stands in the Kind that keeps it, for only there it is looked at" % name)
        yield name, said


def for_the_core(spec):
    """what the core checks at each write (core/sql/packages/kinds.sql). The rest of the field is for who reads it"""
    out = {"type": type_of(spec)}
    if isinstance(spec.get("max"), int) and out["type"] == "string": out["max"] = spec["max"]
    if "values" in spec and out["type"] != "array": out["values"] = spec["values"]
    if "time" in spec: out["time"] = spec["time"]
    for word in ("required", "html"):
        if spec.get(word): out[word] = True
    return out


def type_of(spec):
    if spec.get("many") or isinstance(spec.get("shape"), list): return "array"
    if isinstance(spec.get("shape"), dict): return "object"
    if spec.get("integer"): return "number"
    if spec.get("values") and all(isinstance(one, bool) for one in spec["values"]): return "boolean"
    return "string" if {"max", "of", "pattern", "time"} & set(spec) or all(isinstance(one, str) for one in spec.get("values") or [0]) else "any"


def for_who_fills_in(spec):
    """the same field in the JSON schema of a Tool"""
    kind = {"any": "string", "number": "integer"}.get(type_of(spec), type_of(spec))
    out, of_one = {"type": kind}, {}
    if kind == "array":
        out["items"] = of_one = {"type": "object" if "shape" in spec else "string"}
    elif kind == "string": of_one = out
    if of_one.get("type") == "string":
        for word, theirs in (("max", "maxLength"), ("pattern", "pattern")):
            if word in spec: of_one[theirs] = spec[word]
    if kind == "integer":
        for word, theirs in (("min", "minimum"), ("max", "maximum")):
            if word in spec: out[theirs] = spec[word]
    if "values" in spec: (of_one if kind == "array" else out)["enum"] = spec["values"]
    about = spec.get("note") or ("the id of a %s" % spec["of"] if "of" in spec else None)
    if "time" in spec:
        form, told = TIMES[spec["time"]]
        out["maxLength"], out["pattern"], about = 40, "^(%s)?$" % form, "%s. %s" % (about, told) if about else told
    if about: out["description"] = about
    return out
