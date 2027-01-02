"""How does a Step write: a Node, a field, a link, a Fact, an end?"""

import copy
import hashlib

from core.api.language import condition
from core.api.language import target
from core.api.language import value
from core.api.language.functions.time import moment
from core.api.language.step import SOURCE
from core.api.nodes import picture
from core.api.nodes import write as nodes
from core.api.nodes.once import answered
from core.api.nodes.patch import replace
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.steps import alike, for_a_person
from core.api.steps.inputs import (
    fields_of, is_automation, made_here, name_of, needed, node_at, node_of, number, open_node, read_record, same, with_target)

NOT_SO = "It is not as it has to be."
LONGEST_SENTENCE = 1000     # signs of why a Step stopped: it is read in one look


# ---- one write

def write_all(who, part, node, what, ops, acting=None):
    """One write, whole or not at all -> the result of each operation, as nodes/write.py gives it.

    part        which write of this Step it is: the same part of the same work is written once
    node, what  told to before_write, which gives the cause and stops a ring
    acting      fields of the Caller for this write alone, when it is for a person

    The Steps of a Tool are one write together: here they only gather, and tools/doing.py writes them all."""
    if who["gather"] is not None:
        who["gather"].extend(ops)
        return [{"id": nodes.Made("$" + op["as"])} if "as" in op else {} for op in ops]
    who = with_cause(who, node, what)

    def begin(base):
        if who["need_run"]: who["need_run"](base)

    asked, sent = _known_by(who, part)
    return nodes.write(who["caller"]._replace(**(acting or {})), ops, request=asked, sent=sent, first=begin)["results"]


def with_cause(who, node, what):
    """who, with the cause its writes carry. Asked once, also when many writes follow from one thing."""
    if not who["before_write"]: return who
    return dict(who, caller=who["caller"]._replace(automation=who["before_write"](node, what)), before_write=None)


def write_fields(node, got, fields, what, who):
    """What a Step worked out, into the fields of a Node, by the version that was read. what: the word of the Step first."""
    op = {"op": "edit", "id": node, "rev": got["rev"], "change": {"fields": fields}}
    results = write_all(who, what[0], node, what, [op])
    return {"answer": results[0], "wrote": changed(results)}


def changed(results):
    """How many of them changed something. A write that found a Node at its name gives one result alone, and it says `already`."""
    return sum(1 for result in results if not result.get("already"))


def _known_by(who, part):
    """The number of this write and what it stands for. Done again, the same Step may work out another time: it is the same write."""
    asked = number(who["work"], part)
    return asked, hashlib.sha256(asked.encode()).hexdigest()


# ---- make

def make(step, so_far, who):
    """A Node, put into each Collection of `within`. One that is there at this name already is left as it is."""
    name, group = name_of(step.get("key"), so_far, who)
    body = fields_of(step["body"], so_far)
    said = step.get("within") or []
    places = [place_of(one, so_far, who) for one in (said if isinstance(said, list) else [said])]
    if len(places) > 1 and any(acting for _, acting in places):
        raise Refusal(400, "invalid", "what is made in a person's own Collection lies in that one alone")
    acting = places[0][1] if places else None
    _refuse_unless(step, so_far)
    if "unless_like" in step: alike.look(step["unless_like"], body, so_far, who)
    if "picture_from" in step:
        body.update(picture.read_from(needed(step["picture_from"], so_far, "picture_from")))
    _tell(step, so_far, who)
    called = "n%d" % len(who["gather"] or ())
    ops = [{"op": "make", "body": body, "key": name, "within": group, "back": step.get("bring_back") is True, "as": called}]
    ops += [{"op": "link", "src": "$" + called, "dst": at, "kind": "in"} for at, _ in places]
    results = write_all(who, "make", so_far.get("node"), ["make", name, [at for at, _ in places]], ops, acting)
    new = not results[0].get("already")
    return {"answer": results[0], "made": [results[0]["id"]] if new else [], "wrote": changed(results)}


def place_of(said, so_far, who):
    """Where something is put -> (the Collection, the fields of the Caller when it is for a person)."""
    if made_here(value.value_of(said, so_far), so_far): return node_of(said, so_far, who), None
    return place_at(target.node_said(said, so_far), so_far, who)


def place_at(form, so_far, who):
    """The same, from one of the forms of language/target.node_said."""
    # `own` of who called the Tool: the database puts it into the one of the Group they work in, so nobody is asked which it is.
    return for_a_person.own_collection(form, so_far, who) if form.get("of") and "own" in form else (node_at(form, who), None)


# ---- edit

def edit(step, so_far, who):
    """Some fields, by the version that was read: if somebody changed it meanwhile, nothing is written."""
    node = node_of(step["node"], so_far, who)
    if made_here(node, so_far): raise Refusal(400, "invalid", "what is made in this call gets its fields when it is made")
    results = _written_before(step, who)
    if results is not None: return {"answer": results[0] or {"id": node}, "wrote": changed(results)}
    paths = [path for path in value.paths_of(step) if path.split(".")[0] == "target"]
    got, record = read_record(who["caller"], node, paths)
    earlier = [op for op in who["gather"] or () if op["op"] == "edit" and op["id"] == node]     # of this same call: each makes a version
    body = _as_it_will_be(got["body"], [op["change"] for op in earlier if "change" in op])
    so_far = dict(so_far, target=dict(body, facts=record["facts"]) if "facts" in record else body)
    if "rev" in step: _refuse_older(needed(step["rev"], so_far, "rev"), got["rev"])
    _refuse_unless(step, so_far)
    for name, said in (step.get("from") or {}).items():
        if not same(body.get(name), needed(said, so_far, "from")): raise Refusal(409, "refused", "%s holds something else now" % name)
    _tell(step, so_far, who)
    rev = got["rev"] + len(earlier)
    if "inside_only" in step: said = _of_the_mark(step, [got, *earlier], so_far)
    else: said = {"change": _of_places(step, body, so_far) if "places" in step else _of_fields(step, body, so_far, who)}
    if None in said.values(): return {"answer": {"id": node, "rev": rev}}
    results = write_all(who, "edit", node, ["edit", said.get("change", said)], [{"op": "edit", "id": node, "rev": rev, **said}])
    return {"answer": results[0] or {"id": node}, "wrote": changed(results)}


def _written_before(step, who):
    """What this very Step of a run was answered, when a Worker wrote it and died before it could say so. Asked before its conditions: they speak of the
    text as it was, and after its own write they are not so any more. None: it is not written yet."""
    if who["gather"] is not None or not any(word in step for word in ("rev", "check", "from", "places")): return None
    with as_caller(who["caller"]) as base: return answered(base, *_known_by(who, "edit"))


def _refuse_older(read, now):
    """Who calls says which version they have read. By another one they would write over what they never saw, also when the text came out the same."""
    if type(read) is not int: raise Refusal(400, "invalid", "rev is a whole number")
    if read != now: raise Refusal(409, "changed", "This was changed after it was read. Read it again.", rev=now)


def _as_it_will_be(body, changes):
    """The text after what this same call has gathered for it."""
    body = copy.deepcopy(body)
    for change in changes:
        for place in change.get("places") or []:
            replace(body, place)
        body.update(change.get("fields") or {})
    return body


def _of_places(step, body, so_far):
    """-> the change, or None when it changes nothing. Each passage must stand in its text once: else it cannot be told which is meant."""
    places = []
    for said in step["places"]:
        old, new = needed(said["old"], so_far, "old"), needed(said["new"], so_far, "new")
        way, text = _way_to(body, said["path"])
        if not all(isinstance(one, str) for one in (text, old, new)) or not old or text.count(old) != 1:
            raise Refusal(409, "refused", "%s does not hold this passage once" % said["path"])
        if old == new: continue
        places.append({"path": way, "old": old, "new": new})
        body = _as_it_will_be(body, [{"places": places[-1:]}])
    return {"places": places} if places else None


def _of_the_mark(step, before, so_far):
    """-> whether it stays inside from now on, or None when the last of `before` that said so says the same."""
    stays = needed(step["inside_only"], so_far, "inside_only")
    if not isinstance(stays, bool): raise Refusal(400, "invalid", "inside_only is true or false")
    was = [one["inside_only"] for one in before if "inside_only" in one]
    return {"inside_only": None if stays == (was[-1] if was else False) else stays}


def _way_to(body, path):
    """-> (the names and numbers that lead there, what stands there)"""
    way, inside = [], body
    for part in path.split("."):
        way.append(int(part) if isinstance(inside, list) and part.isdigit() else part)
        try: inside = inside[way[-1]]
        except (KeyError, IndexError, TypeError): raise Refusal(409, "refused", "there is no %s" % path) from None
    return way, inside


def _of_fields(step, body, so_far, who):
    """-> the change, or None when the Node says all of it already. Then nothing is written, so nothing begins because of it."""
    fields = fields_of(step["fields"], so_far)
    # A person leaves an input empty and the rest holds. An Automation has nobody who left it empty: there it is a mistake.
    gone = sorted(set(step["fields"]) - set(fields))
    if gone and is_automation(who): raise Refusal(400, "invalid", "%s: the value is not there" % gone[0])
    if "newer" in step:
        guard = step["newer"]["field"]
        at, was = moment(needed(step["newer"]["value"], so_far, "newer")), body.get(guard)
        if at is None or (was is not None and moment(was) is None): raise Refusal(400, "invalid", "newer: not a time")
        if was is not None and at <= moment(was): return None      # an older event says nothing new
        fields[guard] = needed(step["newer"]["value"], so_far, "newer")
    fields = {name: got for name, got in fields.items() if name not in body or not same(body[name], got)}
    return {"fields": fields} if fields else None


# ---- what the caller hears

def _refuse_unless(step, so_far):
    """`check`: each must hold before anything is written."""
    for one in step.get("check") or []:
        if not condition.holds(one["that"], so_far): raise Refusal(409, "refused", _sentence(one["say"], so_far) or NOT_SO)


def _tell(step, so_far, who):
    """`tell`: what holds is said in the answer of the Tool, and it is written all the same."""
    for one in step.get("tell") or []:
        said = condition.holds(one["when"], so_far) and _sentence(one["say"], so_far)
        if said: who["told"].append(said)


def _sentence(said, so_far):
    """Written out, or worked out. None when there is nothing to say."""
    text = value.value_of(said, so_far)
    if not isinstance(text, str) or not text.strip(): return None
    return text if len(text) <= LONGEST_SENTENCE else text[:LONGEST_SENTENCE - 1] + "…"


# ---- links, Facts, ends

def link(step, so_far, who):
    """link and unlink. The same link again changes nothing; one that is not there cannot be ended."""
    if is_automation(who) and step["kind"] == "owned_by": return _what_it_ends_with(step, so_far, who)
    src, dst = node_of(step["src"], so_far, who), node_of(step["dst"], so_far, who)
    ops = [{"op": step["op"], "src": src, "dst": dst, "kind": step["kind"]}]
    results = write_all(who, step["op"], src, [step["op"], dst, step["kind"]], ops)
    return {"answer": results[0], "wrote": changed(results)}


def _what_it_ends_with(step, so_far, who):
    """owned_by, by an Automation: what it made ends with another thing, or with the Grant of the person it is for. A mistake here takes from somebody what they have. So one that a
    person wrote in, and that was not tied yet, is left here as it is."""
    src, said, acting = node_of(step["src"], so_far, who), target.node_said(step["dst"], so_far), {}
    if "grant" in said:
        person, theirs = for_a_person.their_grant(said, so_far, who)
        dst, acting = theirs["id"], for_a_person.by_grant(person, theirs["id"])       # with these the database asks the Grant again in the write
    else: dst = node_at(said, who)
    me, tied = who["caller"].account, open_node(who["caller"], src, {"pieces": ["body", "links"], "fields": [], "links": {"kind": "owned_by"}})
    if step["op"] == "link" and tied["owner"] == me and tied["by"] != me and not any(one["way"] == "out" for one in tied["links"]):
        return {"answer": {"id": src}, "wrote": 0}
    results = write_all(who, step["op"], src, [step["op"], dst, "owned_by"], [{"op": step["op"], "src": src, "dst": dst, "kind": "owned_by"}], acting=acting)
    return {"answer": results[0], "wrote": changed(results)}


def add_fact(step, so_far, who):
    node = node_of(step["node"], so_far, who)
    so_far = with_target(step, node, so_far, who)
    body = fields_of(step["body"], so_far)
    ops = [{"op": "add_fact", "node": node, "body": body, "source": _source(step, so_far, who)}]
    results = write_all(who, "add_fact", node, ["add_fact", body], ops)
    return {"answer": results[0], "wrote": 1}


def end(step, so_far, who):
    """end and bring_back."""
    node = node_of(step["node"], so_far, who)
    results = write_all(who, step["op"], node, [step["op"], step["why"]], [{"op": step["op"], "id": node, "why": step["why"]}])
    return {"answer": results[0], "wrote": changed(results)}


def _source(step, so_far, who):
    """Who says it. A Step may only name a review or a build: any other mark could pass for one that the Brain itself writes."""
    if "source" not in step: return "%s:%s" % (who["through"]["kind"].lower(), who["through"]["id"])
    said = needed(step["source"], so_far, "source")
    if not isinstance(said, str) or not SOURCE.fullmatch(said): raise Refusal(400, "invalid", "source: begins with review: or build:")
    return said
