"""A Kind becomes two Nodes: `kind:<Kind>`, by which the core checks each write, and `type:<Kind>`, which says how one is read and drawn."""
import functools
from dataclasses import dataclass, field as own

from installer.read.values import Name
from installer.to_nodes import field, flow, link, setting
from installer.to_nodes.check import brains_own, refuse_misfit
from installer.to_nodes.names import SETUP, node
from installer.to_nodes.who_writes import who_writes

NAMED = {"name": {"max": 80}, "about": {"max": 400}, "sources": {"shape": ["an address or the id of a Node"]}}
AS_SAID = ("stays", "keep", "turn", "takes", "leave")                         # the core takes these word for word: `kind_says` of shared/contracts/package


@dataclass
class Whole:
    """a Kind with all it has: its own lines, those of `Named`, and those of its Flow"""
    word: object
    fields: dict = own(default_factory=dict)
    relations: dict = own(default_factory=dict)                      # {name: Ends}
    retired: set = own(default_factory=set)
    flow: object = None


def whole(name, names, at):
    word = names.word(name, at, "Kind")
    out = Whole(word, fields=dict(NAMED) if word.named else {})
    for attribute, said in word.own.items():
        if attribute == "kind": word.refuse("every Node has a kind, and no field has that name")
        if link.is_relation(said):
            if attribute in out.fields: word.refuse("%s is a field of every Named" % attribute)
            out.relations[attribute] = link.relation_ends(said, names)
        elif field.is_field(said): out.fields[attribute] = field.field(said, names)
        else: word.refuse("%s is a Field, a Ref, a Relation or a Reverse" % attribute)
    if word.said.get("flow") is not None:
        out.flow = flow.checked(names.word(word.said["flow"], word.where, "Flow"), names)
        for one, spec in flow.fields_of(out.flow, names).items():
            if one in out.fields: word.refuse("the field %s is the Flow's too" % one)
            out.fields[one] = spec
    retired = word.meta.get("retired_fields") or []
    if not all(isinstance(one, str) and one.isidentifier() and one not in ("kind", "shape") for one in retired): word.refuse("retired_fields names fields it once had")
    out.retired = set(retired)
    again = sorted(out.retired & {*out.fields, *out.relations})
    if again: word.refuse("%s was retired, so no field has that name again" % ", ".join(again))
    return out


# ---- The two Nodes

def kind_node(one, names):
    """what the core checks. A Node that does not fit is refused only when the Kind is `strict`; else it is counted before an install"""
    if one.word.name in brains_own(): one.word.refuse("the Brain itself has a Kind of this name, and no Package brings another")
    refuse_misfit("package", "kind", one.word.name, one.word)
    body = {"kind": "Kind", "name": one.word.name, "shape": "Kind/2"}
    if one.word.meta.get("strict"): body["mode"] = "refuse"
    body["fields"] = {name: field.for_the_core(spec) for name, spec in one.fields.items()}
    if one.flow: body["moves"] = flow.for_the_core(one.flow)
    writers = who_writes(one.word, names)
    if writers: body["written_by"] = writers
    body.update(says(one, names))
    base = {}
    if one.retired or one.relations: base["reserved_fields"] = sorted(one.retired | set(one.relations))     # a link is never a field too
    if one.flow: base["flow"] = flow.for_the_page(one.flow)
    if base: body["base"] = base
    return node("kind:" + one.word.name, body, inside=[SETUP])


def says(one, names):
    """what it says beside its fields. No form knows which fields a Kind has, so that is asked here"""
    word, has = one.word, set(one.fields)
    said = {line: word.meta[line] for line in AS_SAID if word.meta.get(line) is not None}
    if "keep" in said: said["keep"] = setting.how_long(said["keep"], names, word)
    refuse_misfit("package", "kind_says", said, word)
    turn, rests, unnamed = said.get("turn", {}), said.get("keep", {}).get("rests"), said.get("keep", {}).get("unnamed")
    comes, goes = [*turn.get("rename", {}).values()], {*turn.get("rename", {}), *turn.get("drop", ())}
    lost = sorted({*comes, *turn.get("set", {}), *([rests["field"]] if rests else [])} - has)
    if lost: word.refuse("keep and turn name %s, and it has no such field" % ", ".join(lost))
    for kind, field_ in (unnamed or {}).get("in", {}).items():
        if field_ not in whole(Name(names.package.name, kind), names, word.where).fields: word.refuse("keep/unnamed: %s has no field %s" % (kind, field_))
    if goes & has: word.refuse("turn says that %s goes, and it is still a field" % ", ".join(sorted(goes & has)))
    if len(set(comes)) < len(comes): word.refuse("turn leads two fields to one")
    if "by" in turn and turn["by"] not in [other.text for other in names.package.of("Automation")]: word.refuse("turn/by: no Automation of this Package is called %s" % turn["by"])
    if word.name in said.get("takes", ()): word.refuse("takes names other Kinds, not itself")
    return said


def type_node(one, names, drawn):
    """how one is read. `drawn`: what stands here of its pages"""
    word, body = one.word, {"kind": "Type", "name": one.word.name, "package": names.package.name}
    if word.text: body["about"] = word.text
    body["fields"] = one.fields
    if one.retired: body["retired_fields"] = sorted(one.retired)
    if one.relations: body["relations"] = {name: {"kind": ends.kind or "Node", "link": list(ends.links), "way": ends.way} for name, ends in one.relations.items()}
    return node("type:" + word.name, {**body, **drawn}, inside=[SETUP])


# ---- What others ask of a Kind

def has_all_fields(body, names, word):
    """Refuses an Automation that makes a Node without a field its Kind requires: each run would fail, and nobody asks it later. A Kind that is named by
    a text is of a Package this one does not stand on, so nothing is known of it"""
    said = body.get("kind") if isinstance(body, dict) else None
    if not isinstance(said, Name): return
    missing = sorted(name for name, spec in whole(said, names, word.where).fields.items() if spec.get("required") and name not in body)
    if missing: word.refuse("makes a %s without %s" % (said.name, ", ".join(missing)))


def required_in(names):
    """-> what gives, for the name of a Kind, the fields it requires. Of a Kind that neither this Package nor one it stands on has, nothing is known: ()"""
    @functools.cache
    def of(kind):
        known = names.kind_called(kind)
        return tuple(name for name, spec in whole(known, names, kind).fields.items() if spec.get("required")) if known else ()
    return of
