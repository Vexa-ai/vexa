"""One Step of a Tool. It writes as an Automation does, but for what only an Automation may; or it reads, as the door of its name."""

import re

from core.api.language import check_value as form
from core.api.language import condition, step, target
from core.api.language.functions import ANYTHING, NUMBER
from core.api.language.value import is_operation, paths_of

ROOTS = frozenset(("inputs", "node", "rev", "record", "steps", "caller"))  # what a Step of a Tool may read
WAITS = "read_new"                                                         # it waits, and no other reading waits with it


def check(said, place):
    if reads(said) and ("each" in said or "save_as" in said): place.say("%s only reads: no each, no save_as" % said["op"])
    if isinstance(said, dict) and "picture_from" in said and "each" in said: place.at("picture_from").say("brings one picture, so it goes with no each")
    if isinstance(said, dict) and "unless_like" in said:
        if "each" in said: place.at("unless_like").say("asks about one, so it goes with no each")
        if not isinstance(said.get("body"), dict) or "name" not in said["body"]: place.at("unless_like").say("compares the name, and the body says none")
    step.check(said, place, {**READS, **WRITES}, keep_an_answer=("make",))


def reads(said):
    """* It only reads."""
    return isinstance(said, dict) and isinstance(said.get("op"), str) and said["op"] in READS


def _up_to(most, least=1):
    """A number that is written out is judged here, one that is worked out by the door."""
    def look(said, place):
        found = form.value(said, place)
        if type(said) is int and not least <= said <= most or found not in (NUMBER, ANYTHING): place.say("is a whole number, %d to %d" % (least, most))
    return look


def _where(said, place):
    """`record` in it is each Node that is searched, and no longer the one that is open."""
    condition.check_search(said, place.reading(place.roots | {"record"}))


_WAY = form.object_of({"to": form.value, "steps": form.list_of(form.object_of({"kind": form.link}, {"way": form.way, "upto": _up_to(5), "of_kind": form.kind}), most=3)})
_LINKED = form.list_of(form.either(lambda said: isinstance(said, dict) and "any" in said, form.object_of({"any": form.list_of(_WAY, most=3)}), _WAY), most=3)

# For each Step that reads: the words it needs, and those it may have. They are what the door of its name takes.
READS = {
    "get_node": ({"id": target.check_node}, {"wants": form.value}),
    "get_node_by_name": ({"key": form.value}, {"within": target.check_node, "wants": form.value}),
    "find": ({}, {"kind": form.value, "words": form.value, "where": _where, "within": target.check_node_or_own, "right_of": form.value, "linked": _LINKED, "order": form.value,
                  "ended": form.value, "fields": form.value, "after": form.value, "most": _up_to(100)}),
    "walk": ({"node": target.check_node, "kind": form.link}, {"depth": _up_to(5), "way": form.way, "fields": form.value, "after": form.value,
                                                              "most": form.value}),
    "ask_about": ({"node": target.check_node, "name": form.value}, {"inputs": form.value}),
    "read_new": ({"node": target.check_node, "name": form.value, "inputs": form.object_of({"pick": form.value}), "wait": _up_to(25, least=0)},    # as in shared/contracts/jobs/jobs.schema.json#wait/maximum
                 {"after": form.value}),
}


def _typed_in(said, place):
    """An address is asked for in the open internet. Worked out, it could carry away what the caller may read, in the name of whoever wrote the Tool."""
    form.operation(said, place)
    if is_operation(said) and not (said["op"] == "get" and all(re.fullmatch(r"inputs\.\w+", path) for path in paths_of(said))): place.say("is get of one input")


_fields = form.list_of(form.field, most=8, each_once=True)
_unless_like = form.object_of({}, {"same": _fields, "but": form.value, "tied": form.object_of({"link": form.link, "to": form.value})})
(_NEEDS, _MAY), (_EDITED, _MAY_EDIT) = step.STEPS["make"], step.STEPS["edit"]
WRITES = {**{name: step.STEPS[name] for name in step.WRITES},
          "make": (_NEEDS, {"picture_from": _typed_in, "unless_like": _unless_like, "check": step.checks, "tell": step.told, **_MAY}),
          "edit": (_EDITED, {**_MAY_EDIT, "tell": step.with_target(step.told)})}
