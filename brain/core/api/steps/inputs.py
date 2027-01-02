"""What does a Step need before it is done: its values, the Nodes it names, the names it gives, the numbers of what it sends?"""

import hashlib
import json
import uuid

from core.api.connections.ask import NUMBERS
from core.api.connections.described import by_name
from core.api.language import target
from core.api.language import value
from core.api.language.check_value import ID
from core.api.language.condition import search_for
from core.api.language.tool_step import READS
from core.api.nodes import read
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

HEAD = {"pieces": ["body"], "fields": ["kind"]}                 # of a Node of which only the head is asked
NAMED_BY = ("node", "within", "id")                            # fields of a reading Step that name a Node
NEVER = {"op": "eq", "args": [0, 1]}
PAGE = 500                                                      # links read at once: as many as always may be, as in core/sql/nodes/settings.sql#page_most.least
NOT_THERE = (403, 404, 410)                                     # not there, not for this Account, or no longer kept. Any other refusal says nothing of the Node


def so_far_of(**known) -> dict:
    """What the Steps may read before the first is done, in the form of steps/README.md. What is not said is not there."""
    return {"inputs": {}, "node": None, "rev": None, "record": None, "prev": None, "fact": None, "fact_from": None, "trigger": None, "each": None, "answer": None,
            "steps": {}, "failure": None, "made": [], **known}


def is_automation(who): return who["through"]["kind"] == "Automation"


def is_id(x): return isinstance(x, str) and ID.fullmatch(x) is not None


def number(work, part):
    """The same for the same part of the same work, so what is done again is known again."""
    return str(uuid.uuid5(NUMBERS, "%s/%s" % (work, part)))


def setting(so_far, name):
    """A Setting that nobody handed over is not «no limit»."""
    if so_far["settings"].get(name) is None: raise Refusal(409, "no_limit_set", "the Setting %s is not there" % name)
    return so_far["settings"][name]


# ---- values

def needed(said, so_far, what):
    """A value without which the Step makes no sense."""
    got = value.value_of(said, so_far)
    if got is value.NOTHING: raise Refusal(400, "invalid", "%s: the value is not there" % what)
    return got


def fields_of(fields, so_far):
    """What goes into a text. A field whose value is not there is left out, never guessed."""
    worked = {name: value.value_of(said, so_far) for name, said in fields.items()}
    return {name: got for name, got in worked.items() if got is not value.NOTHING}


def asked_of_a_door(step, so_far, who):
    """What a reading Step says, as the door of its name takes it. What the person did not fill in is left out, unless the door needs it."""
    out, needs = {}, READS[step["op"]][0]
    for name, said in step.items():
        if name == "op": continue
        if name == "where": got = searched(said, so_far)
        elif name == "linked": got = _ways_filled_in(said, so_far)
        else: got = _one_field(name, said, so_far, who)
        if got is not None and got is not value.NOTHING: out[name] = got
        elif name in needs: raise Refusal(400, "invalid", "%s: the value is not there" % name)
    return out


def searched(condition, so_far):
    """A condition for a search. `record` in it is what is searched, so that stays as it is written; all else is worked out here. None: every one will do."""
    ready = search_for(condition, so_far)
    if isinstance(ready, bool): return None if ready else NEVER
    return ready


def _ways_filled_in(linked, so_far):
    """Each way of `linked` by itself: one whose Nodes were not filled in asks nothing, and the others hold all the same. So too inside an `any`."""
    asked = []
    for said in linked:
        ways = [way for way in (value.value_of(way, so_far) for way in said.get("any", [said])) if way is not value.NOTHING]
        if ways: asked.append({"any": ways} if "any" in said else ways[0])
    return asked or None


def same(a, b):
    """The same for JSON: true is not 1, and the order of the keys says nothing."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _one_field(name, said, so_far, who):
    got = value.value_of(said, so_far)
    if name not in NAMED_BY or got is value.NOTHING or is_id(got): return got
    return node_of(said, so_far, who)


# ---- a Node as a Step reads it

def open_node(caller, node, wants):
    """The Node with all that was asked for. Of one that is too long for an answer a part is missing, and no Step works on a part."""
    got = read.get_node(caller, node, wants)
    if got.get("left_out"): raise Refusal(413, "too_big", "this Node is too long for a Step")
    return got


def read_record(caller, node, paths=()):
    """-> (the Node, its text as a path reads it). A path `….facts.<kind>.…` brings the newest Fact of that kind along."""
    got = open_node(caller, node, {"pieces": ["body"]})
    parts = [path.split(".") for path in paths]
    kinds = sorted({p[2] for p in parts if len(p) > 2 and p[1] == "facts"})
    if not kinds: return got, got["body"]
    facts = {}
    for kind in kinds:
        newest = open_node(caller, node, {"pieces": ["facts"], "facts": {"kinds": [kind], "most": 1}})["facts"]
        if newest: facts[kind] = newest[0]["body"]
    return got, dict(got["body"], facts=facts)


def with_target(step, node, so_far, who):
    """so_far with the text of the Node this Step names, read only when a value asks for it."""
    paths = [path for path in value.paths_of(step) if path.split(".")[0] == "target"]
    if not paths: return so_far
    return dict(so_far, target=read_record(who["caller"], node, paths)[1])


# ---- which Node

def node_of(said, so_far, who):
    """The id of the Node a Step names. Of one made in this same call of a Tool it is `$` and a name."""
    if made_here(value.value_of(said, so_far), so_far): return value.value_of(said, so_far)
    return node_at(target.node_said(said, so_far), who)


def made_here(x, so_far): return isinstance(x, str) and x.startswith("$") and x in so_far["made"]


def node_at(form, who):
    """The same, from one of the forms of language/target.node_said."""
    caller = who["caller"]
    if "id" in form: return form["id"]
    if form.get("own") and not form["of"]: form = form["own"]      # to look into it: the database takes the one of my Group
    if "seed" in form: return read.get_node_by_name(caller, form["seed"], wants=HEAD)["id"]
    if "via" in form: return _through(form, who)
    raise Refusal(400, "invalid", "this does not name a Node that is there")


def connection_of(said, so_far, who):
    """The id of the Connection a Step names, by an id or by its name. By its name only one that a Package brought."""
    named = needed(said, so_far, "connection")
    return named if is_id(named) else by_name(who["caller"], named).id


def connection_name(connection, who):
    """What a Fact says it is from, and a name under which something is kept begins with, is the name of the Connection and not its id."""
    name = open_node(who["caller"], connection, {"pieces": ["body"], "fields": ["name"]})["body"].get("name")
    if not isinstance(name, str): raise Refusal(422, "could_not_work", "the Connection has no name")
    return name


def _through(form, who):
    """A Node by its name in a Group; with `via`, the one that its field names.
    A field leads on only when it was written by who acts here or by who brought the Package: else a stranger could point it elsewhere."""
    caller = who["caller"]
    name, within = _in_my_group(form, who) if form["within"] == target.MY_GROUP else (form["name"], node_at(form["within"], who))
    got = read.get_node_by_name(caller, name, within, {"pieces": ["body"], "fields": [form["via"]] if form["via"] else []})
    if form["via"] is None: return got["id"]
    if form["by"]: known = got["by"] == form["by"]
    else: known = got["by"] == caller.account or read.trusted(caller, got["id"], caller.group)
    if not known: raise Refusal(404, "not_found", "there is no %s that counts here: somebody else wrote it last" % form["name"])
    if not is_id((got.get("body") or {}).get(form["via"])): raise Refusal(404, "not_found", "%s names no Node" % form["via"])
    return got["body"][form["via"]]


# ---- the name of what is made

def name_of(said, so_far, who):
    """-> (name or None, the Group it is a name in or None). A Tool's names stand under its own id, so it cannot take another's; those for the whole Group
    under the name of its Package, whose Tools share them."""
    if said is None: return None, None
    form = target.name_said(said, so_far)
    if "inputs" in form: return _of_tool(_hash_of(form, who), who), None
    if form["within"] == target.MY_GROUP: return _in_my_group(form, who)
    within = node_at(form["within"], who) if form["within"] else None
    return (target.short_name(None, form["name"]) if is_automation(who) else _of_tool(form["name"], who)), within


def _in_my_group(form, who):
    """-> (the name, the Group): the name of the Package stands in front, so that no two of them take each other's."""
    return target.short_name(who["through"]["package_name"], form["name"]), _my_group(who)


def _my_group(who):
    """The Group whose own Collections the caller uses. Whoever works in none has one for themselves, and by their Grant an Automation works there. The write asks once more
    whether they may."""
    caller, at = who["caller"], who["through"]["group"]
    with as_caller(caller) as base:
        [(group,)] = base.execute("SELECT core_group_of_their_own(%s)", (caller.acts_for,)) if is_automation(who) else base.execute(
            "SELECT coalesce(core_my_group(%s), core_group_of_their_own(%s))", (at, caller.person))
    if group is None: raise Refusal(404, "not_found", "there is no Group of a person whom this is done for")
    return group


def _of_tool(name, who):
    head = "tool:%s" % who["through"]["id"]
    return target.short_name(head, name.removeprefix(head + ":"))


def _hash_of(form, who):
    """The name a Tool makes from what was filled in, by a formula that never changes, so what is there already is found.
    An id counts in small letters, however it was typed."""
    said = {}
    if form["inputs"]: said["args"] = [x.lower() if isinstance(x, str) and is_id(x.lower()) else x for x in form["inputs"]]
    if form["field"]: said["field"] = _field_at(form["field"], who)
    return hashlib.sha256(json.dumps(said, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _field_at(field, who):
    at = open_node(who["caller"], field["node"], {"pieces": ["body"]})["body"]
    for part in field["path"].split("."):
        if not isinstance(at, dict) or part not in at: raise Refusal(400, "invalid", "key: there is no %s" % field["path"])
        at = at[part]
    return at
