"""How does what a service said become Nodes, as a Mapping says?

`language/mapping.py` works out what each thing gives; here it is written, one write for each.
"""

import collections

from core.api.language import automation
from core.api.language import mapping
from core.api.language import value
from core.api.language.functions.time import moment
from core.api.language.target import short_name
from core.api.nodes.own_collection import own_of
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.steps import for_a_person
from core.api.steps.inputs import node_at, node_of, number, open_node, same, setting
from core.api.steps.write import changed, place_at, with_cause, write_all

FACTS_LOOKED_AT = 100           # as many as one answer holds. What a thing said last is the newest, so an older one is not needed
COLLECTIONS_LOOKED_AT = 100     # as many as one answer holds. A Node that lies in more, and not in ours among them, is left alone


def mapping_of(said, so_far, who):
    """-> (its id, its text): one the Brain itself holds, well formed, within the Settings."""
    node = node_of(said, so_far, who)
    got = open_node(who["caller"], node, {"pieces": ["body"]})
    if not got["trusted"]: raise Refusal(403, "not_allowed", "not a Mapping of the Brain")
    if got["kind"] != "Mapping" or mapping.check_mapping(got["body"]): raise Refusal(422, "could_not_work", "this is no Mapping that can work")
    if automation.over_settings(got["body"], so_far["settings"]): raise Refusal(429, "limit", "the Mapping asks for more than the Settings allow")
    return node, got["body"]


def map_event(step, so_far, who):
    """An event of a service, read by a Mapping. Nothing is asked outside."""
    if not for_a_person.is_from_broker(so_far): raise Refusal(422, "could_not_work", "map reads an event the Broker brought, and this is none")
    by, written_by = mapping_of(step["mapping"], so_far, who)
    if any(word in written_by for word in ("next", "per_person")):
        raise Refusal(422, "could_not_work", "an event has no pages, and nobody was asked as a person")
    said = value.value_of(step["from"], so_far)
    who = with_cause(who, so_far.get("node") or who["through"]["id"], ["map", by])
    source = {"connection": so_far["fact_from"]["source"][len("broker:"):], "person": None, "about": None, "inputs": {}, "asked": number(who["work"], "map")}
    return write_nodes(None if said is value.NOTHING else said, by, written_by, so_far, who, source)


def write_nodes(answer, by, written_by, so_far, who, source):
    """by, written_by   the Mapping: its id and its text
    source           {connection: its name, person, about, inputs: what was asked with, asked: the number of the question}
    -> {made, wrote, refused: {why: how many}}"""
    got = mapping.nodes_from(answer, written_by, so_far, setting(so_far, "mapping_items"))
    if got["wrong"]: raise Refusal(422, "could_not_work", got["wrong"])
    # A page is taken whole or not at all: the next question goes on after it, and what was left out would never be asked for again.
    if "next" in written_by and (got["left_out"] or got["unnamed"]): raise Refusal(413, "too_big", "a page holds more than the Mapping takes")

    writer = _Writer(by, written_by, so_far, who, source)
    made, wrote, refused = [], 0, collections.Counter()
    for thing in got["nodes"]:
        try: new, changes = writer.write(thing)
        except Refusal as refusal:
            # One thing the database will not take, or that does not fit its Kind, does not cost the others. Any other no is about the work.
            if refusal.status not in (400, 422) and refusal.why != "refused": raise
            refused[refusal.why] += 1
            continue
        made, wrote = made + new, wrote + changes
    if got["nodes"] and refused.total() == len(got["nodes"]): raise Refusal(422, "could_not_work", "nothing of the answer could be written")
    if got["left_out"]: raise Refusal(413, "too_big", "the answer holds more than the Mapping takes")
    return {"made": made, "wrote": wrote, "refused": refused + writer.without}


class _Writer:
    """Writes the things of one answer."""

    def __init__(self, by, written_by, so_far, who, source):
        self.by, self.written_by, self.so_far, self.who, self.source = by, written_by, so_far, who, source
        self.places = {}
        self.without = collections.Counter()        # of things that were written, what they had to do without

    def write(self, thing):
        """-> (the ids it made, how much it changed)"""
        place = self._place(thing)
        name, group = self._name(thing)
        part = "%s/%s" % (self.source["asked"], name)
        is_fact = self.written_by.get("write", "facts") == "facts" and thing["match"] is not None
        fields = self._fields(thing, is_fact)
        head = {"kind": thing["kind"], **({thing["match"]: thing["name"]} if thing["match"] else {})}
        body = head if is_fact else dict(head, **_let_through(thing, head, fields))
        if body == head and not is_fact: return [], 0                      # nothing of it could be read

        ops = [{"op": "make", "body": body, "key": name, "within": group, "as": "n"},
               {"op": "link", "src": "$n", "dst": place[0], "kind": "in"}]
        if is_fact: ops.append(self._fact(thing, fields, "$n"))
        results = self._write_all(part + "/make", place, self.by, ops)
        node, new, wrote = results[0]["id"], not results[0].get("already"), changed(results)
        if not new: wrote = self._say_again(thing, node, place, fields, part) if is_fact else self._change(thing, node, place, fields, part)
        if thing["about"]: wrote += self._link_about(thing, node, place, part)
        return [node] if new else [], wrote

    def _place(self, thing):
        """Where it goes, as write.place_at gives it. Each Collection is worked out once."""
        named = repr(thing["within"])
        if named not in self.places: self.places[named] = place_at(thing["within"], self.so_far, self.who)
        return self.places[named]

    def _write_all(self, part, place, what, ops):
        """One write, for the person the place belongs to when it is a person's own: then the database asks their Grant again in it."""
        at, acting = place
        return write_all(self.who, part, at, ["map", what], ops, acting)

    def _name(self, thing):
        """-> (the name it stands under, the Group it is a name in). The same thing of the service is the same Node each time.
        A Node beside the main one has no field of the service's id (`match`)."""
        person = [self.source["person"]] if self.written_by.get("per_person") else []
        key = self.written_by["node"].get("key")
        if key is None: return short_name(":".join([self.source["connection"], thing["match"], *person]), thing["name"]), None
        group = node_of(key["within"], self.so_far, self.who)
        if thing["match"] is None: return short_name(":".join([thing["prefix"], *person]), thing["name"]), group
        return short_name(thing["prefix"], thing["name"]), group

    def _fields(self, thing, is_fact):
        fields = dict(thing["fields"])
        if self.written_by.get("per_person") and thing["match"] is not None:    # what the service cannot know: for whom it was asked, and with what
            inputs = self.source["inputs"]
            fields.update({key: inputs[key] for key in self.written_by.get("carry") or [] if key in inputs})
            fields.update(person=self.source["person"], on=self.source["about"])
        if not is_fact:
            for kept in ("kind", thing["match"]): fields.pop(kept, None)        # what the Node is and whose it is, no answer changes
        return fields

    def _fact(self, thing, fields, node):
        """What the service said, as a Fact. Its mark is of the Broker: a service named what stands in it."""
        body = {"kind": "mapped", "mapping": self.by, "request_id": self.source["asked"], "fields": fields}
        if thing["unread"]: body["skipped"] = thing["unread"]
        if self.written_by.get("per_person"): body["grant"] = self.who["caller"].grant
        return {"op": "add_fact", "node": node, "body": body, "source": "broker:" + self.source["connection"]}

    def _say_again(self, thing, node, place, fields, part):
        """A Fact on a Node that was there, but only when it says something new: a look that brings nothing leaves nothing. What was said by an earlier Grant
        of the person is new by this one: the Node went with that Grant, or is about to."""
        known = open_node(self._caller_at(place), node, {"pieces": ["facts"], "facts": {"kinds": ["mapped"], "most": FACTS_LOOKED_AT}})["facts"]
        if any(fact["body"].get("request_id") == self.source["asked"] for fact in known): return 0
        fact = self._fact(thing, fields, node)
        newest = next((one["body"] for one in known if one["source"] == fact["source"] and one["body"].get("mapping") == self.by), None)
        if newest and newest.get("grant") == fact["body"].get("grant") and same(newest.get("fields"), fields) and same(newest.get("skipped") or [], thing["unread"]): return 0
        return changed(self._write_all(part + "/fact", place, self.by, [fact]))

    def _change(self, thing, node, place, fields, part):
        """The fields on a Node that was there. Somebody may change it between the look and the write: then it is looked at once more."""
        lies_in = self._lies_in(place) if thing["match"] is None else None
        for last in (False, True):
            got = open_node(self._caller_at(place), node, {"pieces": ["body", "links"], "links": {"kind": "in", "most": COLLECTIONS_LOOKED_AT}})
            # Not the one that is meant. `taken` and not `refused`: this stops the work and does not leave out one thing.
            if got["kind"] != thing["kind"]: raise Refusal(409, "taken", "another Node has this name")
            if thing["match"] is None and not any(link["id"] == lies_in and link["way"] == "out" for link in got["links"]):
                raise Refusal(409, "taken", "the Node of this name lies somewhere else")
            new = _let_through(thing, got["body"], fields)
            if not new: return 0
            edit = {"op": "edit", "id": node, "rev": got["rev"], "change": {"fields": new}}
            try: return changed(self._write_all("%s/edit/%d" % (part, got["rev"]), place, node, [edit]))
            except Refusal as refusal:
                if last or refusal.why != "changed": raise

    def _lies_in(self, place):
        """The Collection that a link to this place really goes to: of one that each Group has for itself, the own one of the person this is for.
        None when there is none yet."""
        with as_caller(self._caller_at(place)) as base:
            return own_of(base, place[0])

    def _caller_at(self, place):
        """Who reads what lies in this place: what was put there for a person is read for that person too."""
        return self.who["caller"]._replace(**(place[1] or {}))

    def _link_about(self, thing, node, place, part):
        """The link to what it is about. What that names may not be there yet: then there is no link."""
        about = None
        try:
            about = node_at(thing["about"], self.who)
            return changed(self._write_all(part + "/about", place, about, [{"op": "link", "src": node, "dst": about, "kind": "about"}]))
        except Refusal as refusal:
            # Once it is found, only a link that does not fit is left out, and the run says so. Any other no is about the work.
            if refusal.status not in (400, 403, 404, 409) or about and refusal.why != "refused": raise
            if about: self.without["link_to_what_it_is_about"] += 1
            return 0


def _let_through(thing, body, fields):
    """-> the fields that are written, by `once` and `newer` of the Mapping."""
    out = {}
    for name, got in fields.items():
        if name in thing["once"] and body.get(name) is not None: continue
        if name in thing["newer"]:
            guard, at = thing["newer"][name]["field"], thing["newer"][name]["at"]
            was = body.get(guard)
            if at is None or (was is not None and moment(was) is None): continue        # no time to compare by: left as it is
            if was is not None and at <= moment(was): continue
            out[guard] = at.isoformat().replace("+00:00", "Z")
        out[name] = got
    return {name: got for name, got in out.items() if name not in body or not same(body[name], got)}
