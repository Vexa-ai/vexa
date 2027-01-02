"""One Step: what each does with which words, and what is wrong in it. Those that write are the same in a Tool and in an Automation."""

import re

from core.api.language import check_value as form
from core.api.language import condition, target
from core.api.language.condition import reads_the_clock
from core.api.language.functions import ANYTHING, TEXT, YES_OR_NO
from core.api.language.links import OF_THE_BRAIN, SAY_WHO_MAY
from core.api.language.value import is_operation, paths_of, value_of
from core.api.request.refusal import Refusal

ROOTS = frozenset(("node", "rev", "record", "prev", "fact", "trigger", "answer", "steps", "failure"))     # what a Step of an Automation may read
OPEN_NODE = {"op": "get", "args": ["node"]}                                # in a Tool the one that is open, in an Automation the one that began it
OPEN_REV = {"op": "get", "args": ["rev"]}
# Where the version stands that was read before: never in a field of a record, and never in what an earlier Step answered. In a Tool nothing is written by
# then, and a run taken up again would refuse what it wrote itself.
READ_BEFORE = re.compile(r"rev|inputs\.[^.]+")
SOURCE = re.compile(r"(review|build):[A-Za-z0-9._/:#-]{3,200}")            # the only sources that whoever writes a Fact may name

WRITES_IT = ("make", "edit", "end", "bring_back")         # the Node itself, and not what is tied to it or said of it
WRITES = (*WRITES_IT, "link", "unlink", "add_fact")
FOR_EACH = WRITES + ("ask_service", "reduce")
KEEPS_AN_ANSWER = ("make", "ask_service")


# ---- What who does it asks

def for_each(step, so_far):
    """* For which this Step is done. None: once. What is not there, or is no list, is no empty one: then nobody would hear that nothing was done."""
    each = step.get("each")
    if each is None: return None
    if "list" in each:
        members = value_of(each["list"], so_far)
        if not isinstance(members, list): raise Refusal(400, "invalid", "There is no list of what this is done for.")
        return {"items": members}
    linked = each["linked"]
    return {"linked": {"node": target.node_said(linked["node"], so_far), "link": linked["link"], "way": linked["way"], "kind": linked["kind"],
                       "where": linked.get("where")}}


def alone(step):
    """* The Step as it is done one time, without the two words that are about many and about after."""
    return {name: said for name, said in step.items() if name not in ("each", "save_as")}


def check_kept(steps):
    """An answer is read only after it was kept, and each has a name of its own. steps: [(the place of one, what it says)], in their order."""
    kept = set()
    for place, said in steps:
        for path in _not_kept(said, kept): place.say("%s is read before a Step kept it" % path)
        if said.get("save_as") in kept: place.say("%s is kept already" % said["save_as"])
        if "save_as" in said: kept.add(said["save_as"])


def _not_kept(step, kept):
    """What it reads of an earlier Step that kept no answer under such a name."""
    paths = [path.split(".") for path in paths_of(step)]
    return [".".join(names) for names in paths if names[0] == "steps" and (len(names) < 2 or names[1] not in kept)]


# ---- The words of each

def with_target(look):
    """What an edit writes and asks may also read the Node it changes, as it is in that very write."""
    return lambda said, place: look(said, place.reading(place.roots | {"target"}))


def _fields_but_kind(said, place):
    form.fields(said, place)
    if isinstance(said, dict) and "kind" in said: place.at("kind").say("the Kind of a Node stays what it is")


def _rev(said, place):
    """The version of the Node that was read before. Written out it would hold for one version only."""
    form.operation(said, place)
    if is_operation(said) and not (said["op"] == "get" and all(READ_BEFORE.fullmatch(path) for path in paths_of(said))):
        place.say("is get of rev, or of an input")


def _new_body(said, place):
    form.fields(said, place)
    form.kind(said.get("kind") if isinstance(said, dict) else None, place.at("kind"))


def _link_to_write(said, place):
    form.link(said, place)
    if said in SAY_WHO_MAY: place.say("would give a Right or take one back, and no link of a Step does")
    elif said == "in" and not place.in_tool: place.say("is not for an Automation: it files only what it makes, by within")
    elif said == "shown_in" and not place.in_tool: place.say("is not for an Automation: what goes out by a Site is said by hand")


def _link_to_follow(said, place):
    form.link(said, place)
    if said in OF_THE_BRAIN: place.say("is a link the Brain itself knows, and this goes along those of a Package")


def _source(said, place):
    """A Fact says by its source who stands behind it. An Automation reads it from one field of what began it, a Tool may also write it out."""
    form.value(said, place)
    if is_operation(said):
        path = paths_of(said)[0].split(".") if said["op"] == "get" and paths_of(said) else []
        if not place.in_tool and not (len(path) == 2 and path[0] in ("record", "fact")): place.say("is get of one field of record or fact")
    elif not place.in_tool or not isinstance(said, str) or not SOURCE.fullmatch(said): place.say("begins with review: or build:, and an Automation reads it")


def _from_the_fact(said, place):
    form.operation(said, place)
    if is_operation(said) and not (said["op"] == "get" and all(path.startswith("fact.") for path in paths_of(said))): place.say("is get of something in fact")


def _sent(said, place):
    if not isinstance(said, dict): return place.say("is an object")
    if len(said) > form.MOST_IN_ONE: place.say("has at most %d" % form.MOST_IN_ONE)
    for name, inner in said.items():
        form.input_name(name, place.at(name))
        form.value(inner, place.at(name))


def _summed(said, place):
    if said == "count": return
    form.operation(said, place.reading(frozenset(("matched", "read", "values"))))
    if reads_the_clock(said): place.say("reads no clock: it would write again every time")


def _of_each_linked(said, place):
    """Of what is linked only the text is read, all of it at once, and not its Facts."""
    condition.check(said, place.reading(frozenset(("record",))))
    if any(path.startswith("record.facts.") for path in paths_of(said)): place.say("reads no Facts of what is linked")


def _text_worked_out(said, place):
    if form.value(said, place) not in (TEXT, ANYTHING): place.say("gives a text")


def _true_or_false(said, place):
    if form.value(said, place) not in (YES_OR_NO, ANYTHING): place.say("gives true or false")


_sentence = form.either(is_operation, _text_worked_out, form.text_of(1, 200))
checks = form.list_of(form.object_of({"that": condition.check, "say": _sentence}), most=16)
told = form.list_of(form.object_of({"when": condition.check, "say": _sentence}), most=16)
_places = form.list_of(form.object_of({"path": form.path, "old": form.value, "new": form.value}), most=form.MOST_IN_ONE)
_whom = form.either(is_operation, form.operation, form.text_like(re.compile("self|" + form.ID.pattern), "self, an id or an operation"))

# For each Step: the words it needs, and those it may have.
STEPS = {
    "make": ({"body": _new_body}, {"within": target.check_places, "key": target.check_name, "bring_back": form.true}),
    "edit": ({"node": target.check_node}, {
        "fields": with_target(_fields_but_kind), "places": with_target(_places), "inside_only": _true_or_false, "from": _fields_but_kind,
        "newer": form.object_of({"field": form.field, "value": form.value}), "check": with_target(checks),
        "rev": _rev}),
    "link": ({"src": target.check_node, "dst": target.check_other_end, "kind": _link_to_write}, {}),
    "unlink": ({"src": target.check_node, "dst": target.check_other_end, "kind": _link_to_write}, {}),
    "add_fact": ({"node": target.check_node, "body": form.fields}, {"source": _source}),
    "end": ({"node": target.check_node, "why": form.word}, {}),
    "bring_back": ({"node": target.check_node, "why": form.word}, {}),
    "act_for": (target.BY_A_GRANT, {}),
    "require": ({"that": with_target(condition.check)}, {"node": target.check_node}),
    "ask_service": ({"connection": target.not_from_others(form.name_or_value), "call": target.not_from_others(form.call_or_value)}, {
        "inputs": _sent, "as": target.not_from_others(_whom), "mapping": form.node_written_out, "about": target.check_node}),
    "map": ({"mapping": form.node_written_out, "from": _from_the_fact}, {}),
    "reduce": ({
        "node": target.check_node, "link": _link_to_follow, "way": form.way, "sum": _summed, "unread": form.one_of("stop", "leave_out"),
        "field": form.field, "usual": form.plain}, {"kind": form.kind, "where": _of_each_linked, "take": form.path}),
}
_linked = form.object_of({"node": target.check_node, "link": _link_to_follow, "way": form.way, "kind": form.kind},
                         {"where": condition.check})
_each = form.either(lambda said: isinstance(said, dict) and "list" in said, form.object_of({"list": form.value}), form.object_of({"linked": _linked}))


# ---- What is wrong in it

def check(step, place, steps=STEPS, keep_an_answer=KEEPS_AN_ANSWER):
    op = step.get("op") if isinstance(step, dict) else None
    if not isinstance(op, str) or op not in steps: return place.say("there is no Step %s here" % str(op)[:40])
    if "each" in step:
        if op not in FOR_EACH: place.at("each").say("%s is done once" % op)
        _each(step["each"], place.at("each"))
    if "save_as" in step:
        if op not in keep_an_answer: place.at("save_as").say("only %s has an answer to keep" % " and ".join(keep_an_answer))
        form.field(step["save_as"], place.at("save_as"))
    inside = place.reading(place.roots | {"each"}) if "each" in step else place
    needs, may = steps[op]
    form.object_of(needs, may)({name: said for name, said in alone(step).items() if name != "op"}, inside)
    if op in TOGETHER and not place.wrong: TOGETHER[op](step, inside)


# ---- Which of its words go together, asked once each of them has a right form

def _make(step, place):
    """A name among those of a Group says where it stands. With neither that nor a Collection nobody could tell."""
    if "within" not in step and not place.in_tool and not (isinstance(step.get("key"), dict) and "within" in step["key"]): place.at("within").say("is left out only with a name in a Group")


def _edit(step, place):
    if sum(word in step for word in ("fields", "places", "inside_only")) != 1: place.say("changes fields, or places in a text, or says inside_only: one of the three")
    if any(one["path"].split(".")[0] == "kind" for one in step.get("places", [])): place.at("places").say("the Kind of a Node stays what it is")
    if step.get("newer", {}).get("field") == "kind": place.at("newer").say("the Kind of a Node is no time")
    if "rev" in step and "each" in step: place.at("rev").say("is the version of one Node, and this changes many")
    if step.get("rev") == OPEN_REV and step["node"] != OPEN_NODE: place.at("rev").say("is the version of the open Node, and this changes another")


def _link(step, place):
    if isinstance(step["dst"], dict) and "own" in step["dst"] and step["kind"] != "in":
        place.at("dst").say("into somebody's own Collection something is only put: the kind is in")
    if target.is_a_grant(step["dst"]) and (step["op"], step["kind"]) != ("link", "owned_by"):
        place.at("dst").say("to a Grant something is only tied: link, and the kind is owned_by")
    # What is owned_by another ends with it. A Tool ties only what is new: of what is there already it cannot be told whose it is. Of what an Automation
    # ties that is asked when it is done.
    if step["kind"] == "owned_by" and place.in_tool and not (step["op"] == "link" and target.is_of_a_step(step["src"])):
        place.say("ties by owned_by only what this same call makes, as src: get of steps.<name>.id")


def _reduce(step, place):
    if step["field"] == "kind": place.at("field").say("the Kind of a Node stays what it is")
    if ("values" in paths_of(step["sum"])) != ("take" in step): place.say("take goes with a sum that reads values")


TOGETHER = {"make": _make, "edit": _edit, "link": _link, "unlink": _link, "reduce": _reduce}
