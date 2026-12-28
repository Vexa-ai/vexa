"""Five checks on the Types a package declares, worked out from the compiled package alone. They refuse nothing and ask nobody.

The rule they look for: a record says a thing once, and what it says about another record is a link.

    text    a text field that does not say why it is text: text="source" (someone's exact words), text="written" (the text is the
            thing itself) or text="why" (a reason nobody can compute, at most 300 characters)
    link    a field that holds another record's id or name, where a link belongs
    needs   a Type that names no link and does not say why it stands alone; a tool that makes a record without a link its Type requires,
            a Type of a package it uses included
    next    a stored next step: a field named next, state, waits_on or last_change
    words   every closed list of words, for a person to read: whether a word belongs to one trade only, no machine can tell

    findings(files_of, name, bodies) -> {check: [where, ...]}

What is read from what the package says of itself: a field's text=, on a Type or on its Flow, and a Type's Meta requires and
stands_alone. They are read here only and are in no compiled record, so saying them changes no record.
"""
import re

CHECKS = ("text", "link", "needs", "next", "words")
REASONS = ("source", "written", "why")
WHY_MAX = 300
NEXT = ("next", "state", "waits_on", "last_change")
NOT_TEXT = ("integer", "number", "at", "shape", "values", "of")                    # what makes a field something else than text
DATE = re.compile(r"\bRFC 3339\b|\bISO (?:8601|UTC|date)\b|\bYYYY-MM\b")               # a note that names the form of a date
ID = re.compile(r"\bids?\b")


def findings(files_of, name, bodies):
    """files_of(name) -> a package's files; bodies: the bodies of its compiled records, of which the Types and the Tools are read"""
    from . import seen_from
    package, known, layers_of, named, relations_of = seen_from(files_of, name)
    bodies = list(bodies)
    types = [b for b in bodies if b.get("kind") == "Type" and b["name"] in package.classes]
    out = {check: [] for check in CHECKS}
    required, needs_of = {}, lambda layers: [n for layer in layers for n in listed(layer.meta.get("requires"))]
    for kind, cls in known.items():
        needed = needs_of(layers_of(cls))
        relations = relations_of(cls) if needed else {}
        required[kind] = {n: relations[n] for n in needed if n in relations}
    for body in types:
        layers = layers_of(package.classes[body["name"]])
        said, own = declared(layers, named)
        relations = body.get("relations") or {}
        read_fields(out, body, body["fields"], said, own, known, relations)
        needed = needs_of(layers)
        alone = [layer.meta["stands_alone"] for layer in layers if layer.meta.get("stands_alone")]
        out["needs"] += ["%s requires %s, which is no relation of it" % (body["name"], n) for n in needed if n not in relations]
        if not (needed or alone or relations):
            out["needs"].append(body["name"])
    for tool in (b for b in bodies if b.get("kind") == "Tool"):
        out["needs"] += made_without(tool, required)
    return {check: sorted(set(found)) for check, found in out.items()}


def listed(value):
    return [v for v in value if isinstance(v, str)] if isinstance(value, (list, tuple)) else [value] if isinstance(value, str) else []


def declared(layers, named):
    """({path: its text= word}, the fields somebody wrote, on the Type or on its Flow): the stage and the due, which every Flow adds, are
    in neither"""
    said, own = {}, set()

    def read(layer, members, path):
        for _, what, payload in members:
            if what == "flow":
                for key, (keywords, _) in named(layer, payload).fields.items():
                    say(key, keywords)
            if what != "field":
                continue
            key, keywords = payload
            say(path + key, keywords)
            if "_list" in keywords:
                shape = named(layer, keywords["_list"])
                read(shape, shape.members, path + key + ".")

    def say(where, keywords):
        own.add(where)
        if "text" in keywords:
            said[where] = keywords["text"]
    for layer in layers:
        read(layer, layer.members, "")
    return said, own


def read_fields(out, body, fields, said, own, known, relations, path=""):
    """one Type's fields, or the fields of a list inside it (path: the list's field and a dot)"""
    held = {}                                                                           # the fields that hold another record
    for name, spec in fields.items():
        why = holds_record(name, spec, body["name"], known)
        if why:
            held[name] = why
    for name, spec in fields.items():
        where = "%s.%s%s" % (body["name"], path, name)
        if not path and name not in own:
            continue                                                                    # the stage and the due every Flow adds
        for inner in spec["shape"] if isinstance(spec.get("shape"), list) else ():
            if isinstance(inner, dict):
                read_fields(out, body, inner, said, own, known, relations, path + name + ".")
        if words_of(spec):
            out["words"].append(where)
        if name in NEXT:
            out["next"].append(where)
        elif name in held or is_text(spec) and beside(name, held, body["name"], known, relations):
            out["link"].append(where)
        elif is_text(spec) and not is_key(name, spec, body, path) and not is_own_name(name, body, path) and not is_date(name, spec):
            reason = said.get(path + name)
            if reason not in REASONS or reason == "why" and not 0 < (spec.get("max") or 0) <= WHY_MAX:
                out["text"].append(where)


def words_of(spec):
    return [v for v in spec.get("values") or () if isinstance(v, str)]


def is_text(spec):
    return not any(word in spec for word in NOT_TEXT)


def spaced(name):
    """BillingAccount -> billing account"""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower()


def holds_record(name, spec, own_type, known):
    """whether a field says it holds a record: it is a Ref, its note says it holds the id of a record of a Type in reach, or it is
    called what a Type in reach is called"""
    if "of" in spec:
        return True
    if not is_text(spec):
        return False
    note = spec.get("note") or ""
    if ID.search(note) and names_type(note, own_type, known):
        return True
    return any(name == spaced(kind).replace(" ", "_") for kind in known if kind != own_type)


def names_type(note, own_type, known):
    """whether a note about an id says whose: "the record's id", "the person's id", "the id of its Meeting". An id of anything else is
    an outside system's, and that is a key"""
    if re.search(r"\brecord\b", note):
        return True
    for kind in known:
        said, written = re.escape(spaced(kind)), re.escape(kind)
        if re.search(r"\b%s's ids?\b|\bids? of (?:the|its|a|an|this|that|each) %s\b" % (said, said), note.lower()):
            return True
        if re.search(r"\bids of (?:the |its )?%ss\b" % written, note) or kind != own_type and re.search(r"\b%s\b" % written, note):
            return True
    return False


def beside(name, held, own_type, known, relations):
    """whether <thing>_name or <thing>_id stands beside a relation, a field or another Type for the same thing"""
    thing, _, last = name.rpartition("_")
    if not thing or last not in ("name", "id"):
        return False
    kinds = {spaced(kind).replace(" ", "_") for kind in set(known) | {r["kind"] for r in relations.values()} if kind != own_type}
    return thing in held or thing in relations or thing in kinds


def is_key(name, spec, body, path):
    """a value that finds a record or a thing outside: the Type's own key, an outside system's id, or a text of one written form"""
    return bool(not path and (body.get("key") or {}).get("field") == name or name.endswith("_id") or spec.get("pattern")
                or ID.search(spec.get("note") or ""))


def is_date(name, spec):
    return name.endswith("_at") or bool(DATE.search(spec.get("note") or ""))


def is_own_name(name, body, path):
    return not path and (name in ("name", "title") or name in body.get("title_fields", ()))


def made_without(tool, required):
    """the links a Type requires that a tool making a record of it does not make in the same call, or makes from an input that may be
    left out. Two relations of one link kind look the same here: one link answers for both"""
    out, calls = [], tool.get("calls") or []
    must = set((tool.get("input_schema") or {}).get("required") or ())
    for call in calls:
        body = call.get("body")
        kind = body.get("kind") if call.get("op") == "node" and isinstance(body, dict) else None
        for name, relation in (required.get(kind) or {}).items() if isinstance(kind, str) else ():
            mine, other = ("src", "dst") if relation["dir"] == "out" else ("dst", "src")
            made = [c.get(other) for c in calls if c.get("op") == "link" and c.get("kind") == relation["code"] and c.get(mine) == call.get("as")]
            sure = [end for end in made if not (isinstance(end, dict) and "$in" in end and end["$in"] not in must)]
            if not sure:
                out.append("tool %s makes %s without %s" % (tool["name"], kind, name))
    return out
