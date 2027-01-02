"""Which Node is meant. It says how a Node is named, and never whether it is there or may be touched."""

import hashlib

from core.api.language import check_value as form
from core.api.language.functions import ANYTHING, NOTHING, NUMBER, TEXT, is_a
from core.api.language.value import is_operation, paths_of, value_of
from core.api.request.refusal import Refusal


class NoId(Refusal):
    """A value that should say which Node is meant is none. `names`: the inputs of the Tool it was read from."""
    def __init__(self, names, there):
        super().__init__(400, "invalid", "What should say which Node is meant is %s." % ("no id" if there else "not there"))
        self.names, self.there = names, there


NAME_LONGEST = 200           # the longest name the database takes
MY_GROUP = "my_group"        # among the names of the Group this is done for: in a Tool the one the caller works in, in an Automation the one that the person it works for has for themselves


def node_said(said, so_far):
    """* The Node that was written, in one of the forms of the page."""
    if is_operation(said) or isinstance(said, str) and not form.SEED.fullmatch(said): return {"id": _id_from(said, so_far)}
    if isinstance(said, str): return {"seed": said.removeprefix("@seed:")}
    said = said if isinstance(said, dict) else {}
    if is_a_grant(said): return {"grant": said["grant"], "of": node_said(said["of"], so_far)}
    if "own" in said: return {"own": node_said(said["own"], so_far), "of": node_said(said["of"], so_far) if "of" in said else None, "grant": said.get("grant")}
    if "within" in said: return {**_named(said, so_far), "via": said.get("via"), "by": said.get("by")}
    raise _refuse("This names no Node.")


def name_said(said, so_far):
    """* The name of what is about to be made. The same name is the same Node, so making it again makes nothing."""
    if is_operation(said) or not isinstance(said, dict): return {"name": _name_from(said, so_far), "within": None}
    if "within" in said: return _named(said, so_far)
    return _of_inputs(said, so_far)


def short_name(head, name):
    """* `head:name`, or the name alone when head is None. Too long for the database, it becomes the head and a hash of the whole: the same each time, for whoever
    makes it and whoever looks for it, and never that of another."""
    whole = name if head is None else "%s:%s" % (head, name)
    if len(whole) <= NAME_LONGEST: return whole
    short = "h:%s" % hashlib.sha256(whole.encode()).hexdigest()[:32]
    return short if head is None else "%s:%s" % (head[:NAME_LONGEST - len(short) - 1], short)


def is_for_my_group(key):
    """* A name for all in the Group this is done for: the same for each of them, and for each Tool and Automation of the Package."""
    return isinstance(key, dict) and key.get("within") == MY_GROUP


def is_a_grant(said):
    """No other Node: what a person let be done for them, said by whose it is and for which Connection."""
    return isinstance(said, dict) and "grant" in said and "own" not in said


def is_of_a_step(said):
    """It is read from the answer of an earlier Step."""
    return is_operation(said) and said["op"] == "get" and all(path.startswith("steps.") for path in paths_of(said))


def names_in_my_group(said):
    """* Is there such a name anywhere in what was written."""
    inner = said.values() if isinstance(said, dict) else said if isinstance(said, list) else ()
    return is_for_my_group(said) or any(names_in_my_group(one) for one in inner)


def _named(said, so_far):
    """Of a name in my_group the Package stands in front, and only who does the Step knows it: there it is made short enough (steps/inputs.py)."""
    if is_for_my_group(said): return {"name": "%s:%s" % (said["prefix"], _name_from(said["key"], so_far)), "within": MY_GROUP}
    return {"name": short_name(said["prefix"], _name_from(said["key"], so_far)), "within": node_said(said["within"], so_far)}


def _id_from(said, so_far):
    """What an earlier Step of a Tool makes has no id before all is written: there it is said by the name that Step gave it."""
    value = value_of(said, so_far)
    return value if _is_made_here(said, value) else _id(value, _inputs_of(said, value, so_far))


def _id(value, names):
    if not isinstance(value, str) or not form.ID.fullmatch(value): raise NoId(names, value not in (None, "", NOTHING))
    return value


def _inputs_of(said, value, so_far):
    """Named in the value itself, or, in one of many, those with this very text in them."""
    named = [path.split(".")[1] for path in paths_of(said) if path.startswith("inputs.")]
    return named or [name for name, given in (so_far.get("inputs") or {}).items() if value == given or isinstance(given, list) and value in given]


def _is_made_here(said, value):
    return is_of_a_step(said) and isinstance(value, str) and value.startswith("$") and bool(form.FIELD.fullmatch(value[1:]))


def _name_from(said, so_far):
    value = value_of(said, so_far)
    if is_a(NUMBER, value): return str(value)
    if not isinstance(value, str) or not value: raise _refuse("What should say the name is not there, or is no name.")
    return value


def _of_inputs(said, so_far):
    """What was filled in, in the order it is named here. Each is a required input: tool.py asks that."""
    given, field = so_far.get("inputs") or {}, said.get("field")
    return {"inputs": [given.get(name) for name in said.get("inputs", [])], "field": field and {"node": _id(given.get(field["input"]), [field["input"]]), "path": field["path"]}}


def _refuse(say): return Refusal(400, "invalid", say)


# ---- What is wrong in it, as it is written

def check_node(said, place):
    """One Node, that is there already."""
    if is_operation(said): form.value(said, place)
    elif isinstance(said, dict): _check_named(said, place)
    else: form.node_written_out(said, place)


def check_node_or_own(said, place):
    """Or the own Collection of a person. In a Tool that is who called it; an Automation says whose, and by which Grant."""
    if not (isinstance(said, dict) and "own" in said): return check_node(said, place)
    if place.in_tool: return form.object_of({"own": form.node_written_out})(said, place)
    check_their_own(said, place)


def check_their_own(said, place):
    """The own Collection of a person, by their Grant, and nothing else."""
    form.object_of({"own": form.node_written_out, **BY_A_GRANT})(said, place)


def check_places(said, place):
    """Where something is filed: one, or up to 8."""
    if isinstance(said, list): form.list_of(check_node_or_own, most=8, each_once=True)(said, place)
    else: check_node_or_own(said, place)


def check_other_end(said, place):
    """Where a link leads. In a Tool: or the own Collection of who called it, to put something into. In an Automation: or the Grant of a person, for what
    is there only as long as they let it be."""
    if place.in_tool and isinstance(said, dict) and "own" in said: check_node_or_own(said, place)
    elif not place.in_tool and is_a_grant(said): form.object_of(BY_A_GRANT)(said, place)
    else: check_node(said, place)


def check_name(said, place):
    """The name of what is made. A name that is new each time would make a second one when the same work is done again."""
    if is_operation(said) or not isinstance(said, dict): return _check_key(said, place)
    if place.in_tool and is_for_my_group(said): return form.object_of({"key": _check_key, "within": form.one_of(MY_GROUP), "prefix": form.field})(said, place)
    if "within" in said or not place.in_tool:
        if "via" in said: place.say("says where it is made, and is no way to another Node: no via")
        return _check_named(said, place)
    if not said: place.say("is an object with inputs, or field, or both")
    form.object_of({}, {"inputs": form.list_of(form.text_of(1, 100), most=form.MOST_IN_ONE, each_once=True),
                        "field": form.object_of({"input": form.text_of(1, 100), "path": form.path})})(said, place)


def not_from_others(look):
    """Who acts, and at which service, is never read from an answer or from one of many: a service would then choose for whom it is asked."""
    return lambda said, place: look(said, place.reading(place.roots - {"each", "steps", "answer"}))


def _check_named(said, place):
    form.object_of({"key": _check_key, "within": _check_whose_name, "prefix": form.field},
                   {"via": form.field, "by": form.text_like(form.ID, "the id of an Account")})(said, place)
    if "by" in said and "via" not in said: place.say("by goes with via: it says who must have written that field")


def _check_whose_name(said, place):
    """Whose names these are. That is no name itself, or one name would hang on another without end."""
    if said == MY_GROUP and not place.in_tool: return
    if isinstance(said, dict) and not is_operation(said): place.say("is a Node by its id")
    else: check_node(said, place)


@not_from_others
def _check_person(said, place):
    """A value; or a name with a field that a given Account must have written, so that nobody names themselves as somebody else."""
    if not is_operation(said) and not (isinstance(said, dict) and {"via", "by"} <= said.keys()): place.say("is a value, or a name with via and by")
    else: check_node(said, place)


BY_A_GRANT = {"of": _check_person, "grant": form.text_like(form.NAME, "the name of a Connection")}


def _check_key(said, place):
    found = form.value(said, place)
    if found not in (TEXT, NUMBER, ANYTHING) or said == "": place.say("is a text or a whole number")
