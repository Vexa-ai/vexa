"""A Mapping: how what a service said becomes Nodes, and how the next page of it is asked for."""

import datetime
import json

from core.api.language import check_value as form
from core.api.language import target
from core.api.language.condition import reads_the_clock
from core.api.language.functions import NOTHING, NUMBER, TEXT, TIME, is_a
from core.api.language.functions.read import at
from core.api.language.functions.time import BEGIN, microseconds
from core.api.language.value import paths_of, worked_out

OF_THE_BRAIN = ("kind", "source", "request_id", "mapping", "skipped")     # words of the Fact `mapped`: no answer of a service says these
OF_THE_PERSON = ("person", "on")                                          # nor, where one is asked for a person, for whom and about what
MOST_BESIDE = 2                                                           # Nodes for each thing beside its own: one page of a service may hold a thousand
LONGEST_PLACE = 2048                                                      # letters of what the next page is asked with: it goes in an address


# ---- From what a service said to Nodes

def nodes_from(answer, mapping, so_far, most):
    """* What each thing in the answer gives, in its order. Nothing is written here."""
    things, wrong = _things_in(answer, mapping)
    most = min(mapping.get("max_items", most), most)
    out = {"write": mapping.get("write", "facts"), "nodes": [], "unnamed": 0, "left_out": max(0, len(things) - most), "wrong": wrong}
    for thing in things[:most]:
        one = _One(thing, so_far)
        name = one.name(mapping["key"])
        if name is None: out["unnamed"] += 1
        else: out["nodes"] += _nodes_of(one, name, mapping, so_far)
    return out


def _things_in(answer, mapping):
    """(the list, what is wrong). Many services leave the list out, or say null, when there is none. Anything else is not the answer this was written for."""
    if "each" not in mapping: return [answer], None
    around, _, last = mapping["each"].rpartition(".")
    things, holder = at(mapping["each"], {"answer": answer}), at(around, {"answer": answer}) if around else None
    if isinstance(things, list): return things, None
    if isinstance(holder, dict) and holder.get(last) is None: return [], None
    return [], "the answer has no list at %s" % mapping["each"]


class _One:
    """One thing the service sent, and the values that read it."""

    def __init__(self, thing, so_far):
        self.thing, self.now, self.settings = thing if isinstance(thing, dict) else {}, so_far.get("now"), so_far.get("settings")

    def value(self, said): return worked_out(said, self.thing, self.now, self.settings)

    def name(self, said):
        """What the service calls it, as a text; None when it says nothing that could be a name."""
        value = self.value(said)
        return str(value) if value != "" and (is_a(NUMBER, value) or is_a(TEXT, value)) else None

    def fields(self, fields, as_fact):
        """(those that could be read, the names of those that were there and could not). What the service left out is neither."""
        read, unread = {}, []
        for name, said in fields.items():
            value = self.value(said)
            if value is NOTHING:
                if any(at(path, self.thing) not in (NOTHING, None) for path in paths_of(said)): unread.append(name)
            elif _is_single(value) or not as_fact and isinstance(value, list) and all(map(_is_single, value)): read[name] = value
            elif value is not None or as_fact: unread.append(name)
        return read, unread


def _is_single(value): return isinstance(value, (str, int, float, bool))


def _nodes_of(one, name, mapping, so_far):
    """Its own Node, and those beside it."""
    node, rules, write = mapping["node"], mapping.get("rules", {}), mapping.get("write", "facts")
    fields, unread = one.fields(mapping["fields"], as_fact=write == "facts")
    yield {"name": name, "prefix": node.get("key", {}).get("prefix"), "kind": node["kind"], "within": target.node_said(node["within"], so_far),
           "match": node["match"], "fields": fields, "unread": unread, "about": None,
           "once": [field for field, rule in rules.items() if "once" in rule],
           "newer": {field: {"field": rule["newer"], "at": _time_of(one.value(rule["at"]))} for field, rule in rules.items() if "newer" in rule}}
    for beside in mapping.get("nodes", []):
        fields, unread = one.fields(beside["fields"], as_fact=False)
        yield {"name": name, "prefix": beside["key"]["prefix"], "kind": beside["kind"], "within": target.node_said(beside["within"], so_far),
               "match": None, "fields": fields, "unread": unread, "about": _about(beside, one, so_far), "once": [], "newer": {}}


def _about(beside, one, so_far):
    """The Node it is about, by its name; None when the service does not say it."""
    name = one.name(beside["about"]["key"]) if "about" in beside else None
    return name and target.node_said({**beside["about"], "key": name}, so_far)


def _time_of(value):
    since = microseconds(value) if is_a(TIME, value) else NOTHING
    try: return None if since is NOTHING else BEGIN + datetime.timedelta(microseconds=since)
    except OverflowError: return None


# ---- The next page

def next_page(answer, mapping, sent=None):
    """* Is there more, and what to ask it with. The answer says the end: what cannot be told is wrong, and never taken for the end."""
    said, name, things = mapping["next"], mapping["next"]["input"], _things_in(answer, mapping)[0]
    reads = {"answer": answer, "items": things}
    if things: reads["last"] = things[-1]
    if sent and name in sent: reads["sent"] = sent[name]
    state, value = _place(said["value"], reads)
    if state == "more" and value != reads.get("sent"): return {"state": "more", "send": {name: value}, "keep": json.dumps(value), "why": None}
    if state != "end": return _wrong_page("the answer does not say whether there is more, or it names the same page again")
    state, begins = _place(said["keep"], reads) if "keep" in said else ("end", None)
    if state == "wrong": return _wrong_page("the answer does not say where the next time begins")
    return {"state": "end", "send": None, "keep": json.dumps(begins) if state == "more" else None, "why": None}


def sent_from(kept, mapping):
    """* The place that was kept, as what the next page is asked with. None: from the start."""
    return {mapping["next"]["input"]: json.loads(kept)} if kept else None


def _place(said, reads):
    """("more", a text or a number), ("end", None) or ("wrong", None). A field that is not there says the end, as null does."""
    value = worked_out(said, reads)
    if value is None or value is False or value == "" or value is NOTHING and said["op"] == "get": return "end", None
    return ("more", value) if is_a(NUMBER, value) or is_a(TEXT, value) and len(value) <= LONGEST_PLACE else ("wrong", None)


def _wrong_page(why): return {"state": "wrong", "send": None, "keep": None, "why": why}


# ---- What is wrong in it

def check_mapping(body):
    """* What is wrong with it. What goes together is asked once each part has a right form."""
    wrong = form.looked_through(body, lambda place: BODY(body, place))
    return wrong or form.looked_through(body, lambda place: _together(body, place))


def _each(said, place):
    form.path(said, place)
    if not isinstance(said, str) or said.split(".")[0] != "answer": place.say("is a path from answer")


def _within(said, place):
    """The service does not choose where things go: what is read here is what began the work."""
    if isinstance(said, dict) and "own" in said: target.check_node_or_own(said, place.reading(frozenset(("node", "record", "fact", "trigger"))))
    else: form.node_written_out(said, place)


def _fields(said, place):
    form.fields(said, place)
    if said == {}: place.say("is empty")
    for name in OF_THE_BRAIN:
        if isinstance(said, dict) and name in said: place.at(name).say("is written by the Brain itself")


def _rules(said, place):
    if not isinstance(said, dict) or not said: return place.say("is an object with a rule for a field")
    for name, rule in said.items(): _rule(rule, place.at(name))


def _of_the_answer(said, place):
    form.operation(said, place.reading(frozenset(("answer", "items", "last", "sent"))))
    if reads_the_clock(said): place.say("reads no clock: a page asked for by it would never come again")
    if any(one["op"] == "setting" for one in form.every_operation(said)): place.say("reads no Setting")


def _about_what(said, place):
    form.object_of({"key": form.value, "within": form.node_written_out, "prefix": form.field})(said, place)


_rule = form.either(lambda said: isinstance(said, dict) and "once" in said,
                    form.object_of({"once": form.true}), form.object_of({"newer": form.field, "at": form.value}))
_node = form.object_of({"within": _within, "kind": form.kind, "match": form.field},
                       {"key": form.object_of({"within": form.node_written_out, "prefix": form.field})})
_beside = form.object_of({"key": form.object_of({"prefix": form.field}), "within": _within, "kind": form.kind, "fields": _fields}, {"about": _about_what})
_next = form.object_of({"input": form.input_name, "value": _of_the_answer}, {"keep": _of_the_answer, "limit": form.number_from(1), "resume": form.true})
BODY = form.object_of(
    {"kind": form.one_of("Mapping"), "key": form.value, "node": _node, "fields": _fields},
    {"name": form.text_of(1, 120), "each": _each, "nodes": form.list_of(_beside, most=MOST_BESIDE), "max_items": form.number_from(1), "next": _next,
     "per_person": form.true, "carry": form.list_of(form.field, most=4, each_once=True), "write": form.one_of("facts", "fields"), "rules": _rules})


def _together(body, place):
    fields, pages = body["fields"], body.get("next", {})
    if pages and "each" not in body: place.at("next").say("needs each: pages are pages of a list")
    if "keep" in pages and "resume" not in pages: place.at("next.keep").say("is where the next time begins, so it goes with resume")
    if "carry" in body and "per_person" not in body: place.at("carry").say("goes with per_person")
    for name in OF_THE_PERSON:
        if "per_person" in body and name in fields: place.at("fields").at(name).say("is written by the Brain itself, for a person")
    for name in body.get("carry", []):
        if name in (*fields, *OF_THE_BRAIN, *OF_THE_PERSON): place.at("carry").say("%s is a field that is written already" % name)
    if "rules" in body and body.get("write") != "fields": place.at("rules").say("goes with write: fields")
    for name, rule in body.get("rules", {}).items():
        if name not in fields: place.at("rules").at(name).say("is no field of this Mapping")
        if rule.get("newer") in (*fields, "kind", body["node"]["match"]): place.at("rules").at(name).say("newer names a field that nothing else here writes")
    _names(body, place)


def _names(body, place):
    """Those beside stand under names in the Group of the main one, so that one has such a name too, and each its own prefix."""
    beside, key = body.get("nodes", []), body["node"].get("key")
    if beside and key is None: place.at("nodes").say("needs node.key: they are named in the same Group")
    prefixes = [one["key"]["prefix"] for one in beside] + ([key["prefix"]] if key else [])
    if len(set(prefixes)) != len(prefixes): place.at("nodes").say("has one prefix twice")
