"""A whole Tool: what it says of itself, and whether its Steps go together."""

from core.api.language import check_value as form
from core.api.language import condition, input_form, tool_step
from core.api.language.functions import LONGEST_TEXT
from core.api.language.step import OPEN_NODE, check_kept
from core.api.language.target import is_for_my_group
from core.api.language.value import is_operation, paths_of

# The Tools every caller has. A Package's Tool with such a name would be called in place of one that people know.
GENERAL = ("whoami", "open", "open_many", "read_on", "read_revision", "find", "walk", "count", "changes", "get_file", "settings", "change_setting", "write",
           "call_tool")         # as in core/api/tools/always_there.py#TOOLS
OF_THE_OPEN_NODE = ("node", "rev", "record")


def check_tool(body, shared=True, of_package=False, required_of=lambda kind: ()):
    """* What is wrong with it. shared: others than its writer get it. of_package: a Package brought it, at whatever Group. required_of: gives for the name
    of a Kind the fields it requires; whoever does not say it asks nothing about them here."""
    return form.looked_through(body, lambda place: _whole(body, place.of_tool(), shared and not of_package, required_of))


def _whole(tool, place, files_nothing, required_of):
    if not isinstance(tool, dict): return place.say("is an object")
    for name in NEEDS:
        if name not in tool: place.say("has no %s" % name)
    for name, check in FIELDS.items():                                                       # another field is its Package's
        if name in tool: check(tool[name], place.at(name))
    if place.wrong: return                                                                    # what goes together is asked of what has a right form
    _together(tool, place)
    _names_of_inputs(tool, place)
    for look in (_open_node, _first_step, _ties): look(tool, place)
    _what_it_makes(tool, place, required_of)
    if files_nothing: _files_nothing(tool["steps"], place.at("steps"))


# ---- What it says of itself

def _name(said, place):
    form.text_like(form.NAME, "a name in small letters")(said, place)
    if said in GENERAL: place.say("%s is the name of a Tool that everybody has" % said)


def _opens(said, place):
    """True: its first answer is the Node now open. A field: the Node that field of the first answer names."""
    if not isinstance(said, bool): form.field(said, place)


def _steps(said, place):
    form.list_of(lambda one, at: tool_step.check(one, at.reading(tool_step.ROOTS)))(said, place)


def _when(said, place):
    condition.check(said, place.reading(frozenset(("record",))))
    if "record" in paths_of(said): place.say("reads fields of the open Node, not the whole of it")


NEEDS = ("kind", "name", "input_schema", "steps")
FIELDS = {
    "kind": form.one_of("Tool"), "name": _name, "description": form.text_of(0, LONGEST_TEXT), "input_schema": input_form.check, "steps": _steps,
    "on": form.text_of(1, 100), "when": _when, "needs_change": form.yes_or_no, "opens": _opens,
    "like_open": form.list_of(form.text_of(1, 100), least=0, most=20, each_once=True), "lease": form.one_of("take", "end"), "confirm": form.true,
}


# ---- What goes together

def _together(tool, place):
    steps, inputs = tool["steps"], _inputs(tool)
    if len({tool_step.reads(step) for step in steps}) > 1: place.at("steps").say("reads and writes: a Tool does one of the two")
    if len(steps) > 1 and any(step["op"] == tool_step.WAITS for step in steps): place.at("steps").say("%s waits, so it is the only Step" % tool_step.WAITS)
    if "confirm" in tool and any(one.get("secret") for one in inputs.values()):
        place.at("confirm").say("would keep a secret input until somebody says yes, and a secret is never kept")
    if "confirm" in tool and "lease" in tool: place.at("lease").say("goes by the session of who calls, and where a person says yes there is none")
    if "on" not in tool:
        for name in ("when", "needs_change", "like_open"):
            if name in tool: place.at(name).say("needs on: it is about the open Node")
    check_kept([(place.at("steps").at(number), step) for number, step in enumerate(steps)])


def _names_of_inputs(tool, place):
    """Every input that is named somewhere is one that who calls can fill in."""
    inputs = _inputs(tool)

    def is_text(name): return name in inputs and inputs[name].get("type", "string") == "string"
    for name in tool.get("like_open", ()):
        if not is_text(name): place.at("like_open").say("%s is no input for an id" % name)
    for number, step in enumerate(tool["steps"]):
        here = place.at("steps").at(number)
        for path in paths_of(step):
            if path.split(".")[0] == "inputs" and (path + ".").split(".")[1] not in inputs: here.say("there is no input %s" % path)
        names, of_field = _named_in(step.get("key"))
        for name in names:
            if name not in inputs: here.at("key").say("there is no input %s" % name)
        for name in of_field:
            if not is_text(name): here.at("key").say("%s is no input for an id" % name)


def _named_in(key):
    """-> (the inputs it is made of, the one that names a Node of which a field is read)"""
    if not isinstance(key, dict) or is_operation(key): return [], []
    return key.get("inputs", []), [key["field"]["input"]] if "field" in key else []


def _what_it_makes(tool, place, required_of):
    """Without a part of its name, one thing would be found under the name of another. Without a field that its Kind requires it is never kept, and that would
    be told to who calls, who can do nothing about it."""
    required = tool["input_schema"].get("required", [])
    maybe = {name for name in _inputs(tool) if name not in required}
    for number, step in enumerate(tool["steps"]):
        if step["op"] != "make": continue
        here = place.at("steps").at(number)
        names, of_field = _named_in(step.get("key"))
        for name in sorted(maybe & {*names, *of_field, *_inputs_read(_without_what_is_stood_for(step.get("key")))}):
            here.at("key").say("is made of %s, so that is a required input" % name)
        if is_for_my_group(step.get("key")) and "bring_back" not in step:       # without it nothing of the call is written when the Node is there
            here.say("needs bring_back: under a name for the whole Group somebody may have made it before")
        for field in sorted(required_of(step["body"]["kind"])):
            said = step["body"].get(field)
            if said is None: here.at("body").say("has no %s, which its Kind requires" % field)
            elif is_operation(said) and said["op"] == "get" and maybe & _inputs_read(said):
                here.at("body").at(field).say("is required by its Kind, so the input it is read from is required too")


def _without_what_is_stood_for(said):
    """`coalesce` with a text written out at its end always gives something: what is left out there takes the same place in the name each time."""
    if is_operation(said) and said["op"] == "coalesce" and isinstance(said["args"], list) and said["args"] and isinstance(said["args"][-1], str): return None
    if isinstance(said, dict): return {name: _without_what_is_stood_for(one) for name, one in said.items()}
    return [_without_what_is_stood_for(one) for one in said] if isinstance(said, list) else said


def _inputs_read(said): return {path.split(".")[1] for path in paths_of(said) if path.startswith("inputs.")}


def _open_node(tool, place):
    """With `on` it changes only the Node that is open, as it was when the Tool was offered. Without it nothing is sure to be open."""
    for number, step in enumerate(tool["steps"]):
        here = place.at("steps").at(number)
        if "on" in tool and step["op"] == "edit" and step["node"] != OPEN_NODE: here.say("changes another Node than the one that is open")
        if "on" not in tool and _reads_the_open_node(step): here.say("needs on: nothing is sure to be open")


def _reads_the_open_node(said, searched=False):
    """In the condition of a search `record` is each Node that is searched."""
    if isinstance(said, list): return any(_reads_the_open_node(one, searched) for one in said)
    if isinstance(said, dict) and not is_operation(said):
        return any(_reads_the_open_node(inner, searched or name == "where") for name, inner in said.items())
    return any(path.split(".")[0] in OF_THE_OPEN_NODE and not (searched and path.startswith("record.")) for path in paths_of(said))


def _first_step(tool, place):
    """What it opens, and which job it takes, is read from its first answer."""
    first, opens = tool["steps"][0]["op"], tool.get("opens")
    nodes = ("get_node", "get_node_by_name", "make") + (("edit",) if isinstance(opens, str) else ())
    if opens and first not in nodes: place.at("opens").say("needs a first Step that answers with a Node: %s" % ", ".join(nodes))
    if tool.get("lease") == "take" and (first != "edit" or "each" in tool["steps"][0]):
        place.at("lease").say("take needs an edit of one Node as the first Step: what it edits is the job")


def _ties(tool, place):
    """What a make with bring_back answers may have been there before, and then it is not tied to what ends."""
    old = {step["save_as"] for step in tool["steps"] if "bring_back" in step and "save_as" in step}
    for number, step in enumerate(tool["steps"]):
        if step["op"] == "link" and step["kind"] == "owned_by" and any(path.split(".")[1] in old for path in paths_of(step["src"])):
            place.at("steps").at(number).say("ties by owned_by what may be an old Node: its make has bring_back")


def _files_nothing(steps, place):
    """What is filed somewhere is seen by whoever sees that place, and others would do it for its writer without knowing. A Package's Tool may, one that a
    Group installed for itself too."""
    for number, step in enumerate(steps):
        if "within" in step and step["op"] == "make" or step["op"] in ("link", "unlink") and step["kind"] == "in":
            place.at(number).say("files something, and others call this Tool: only a Package's may")


def _inputs(tool): return tool["input_schema"].get("properties", {})
