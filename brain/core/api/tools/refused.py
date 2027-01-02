"""A call that was refused, in words that whoever called can act on: which input is wrong and what the Tool says of it, what is shut and who can open it,
or how one says that it is none of those that are there.

Of a Node that the caller does not see it says only what the caller wrote themselves: that this input names nothing for them.
"""

from core.api.language.check_value import ID
from core.api.language.target import NoId
from core.api.nodes import read
from core.api.request.refusal import REASON, Refusal
from core.api.tools.inputs import in_a_sentence, text_of_input, with_its_text

HEAD = {"pieces": ["body"], "fields": ["kind", "each"]}
PROGRAMS = ("program", "job")               # they see less than their person


def in_words(caller, tool, inputs, ops, no):
    """* The same refusal, said more exactly where that can be told. ops: what the Steps wanted to write, as far as they came."""
    if isinstance(no, NoId): wrong, shut = [{"name": name, "why": _no_id(no)} for name in no.names], False
    elif no.why == "alike":                     # how one says that it is none of them, the Tool tells at its input
        says = [text_of_input(tool, step["unless_like"].get("but")) for step in tool["steps"] if "unless_like" in step]
        return Refusal(no.status, no.why, " ".join([no.say, *filter(None, says)]), **no.more)
    elif no.why == "not_found" or (no.why, no.say) == REASON["VX004"]: wrong, shut = _not_open(caller, inputs, ops)
    else: return no
    known = tool.get("input_schema", {}).get("properties", {})
    wrong = [{**one, "why": with_its_text(known.get(one["name"]), one["why"])} for one in wrong]
    if not wrong and not shut: return no
    say = in_a_sentence(wrong) if wrong else "This Tool files into a Collection that is not open to you: %sa Keeper can open it." % (
        "ask the person, or " if caller.through in PROGRAMS else "")
    return Refusal(no.status, no.why, say, **no.more, **({"inputs": wrong} if wrong else {}))


def _no_id(no):
    return "is no id. Find the Node first and give its id here" if no.there else "is missing, and here it is needed"


def _not_open(caller, inputs, ops):
    """-> ([an input that names nothing the caller sees, or what they may only see], whether a Collection is shut that the Tool itself chose)."""
    given = {name: value.lower() for name, value in inputs.items() if isinstance(value, str) and ID.fullmatch(value.lower())}
    files = {op["dst"] for op in ops if op["op"] == "link" and op["kind"] == "in" and ID.fullmatch(op["dst"])} - set(given.values())
    changes = {op.get("src") or op.get("id") for op in ops if op["op"] in ("link", "unlink", "edit", "end", "bring_back")}
    changes |= {op["dst"] for op in ops if op["op"] == "link" and op["kind"] == "in"}                  # what something new is to lie in
    ids = sorted(files | set(given.values()))[:read.MOST]
    try: nodes = {node["id"]: node for node in read.get_nodes(caller, ids, HEAD)["nodes"]} if ids else {}
    except Refusal: return [], False           # only the help is missing then: the person still reads the no itself
    unseen = "names nothing that is there for you" + (": ask the person, it may not have been given to you" if caller.through in PROGRAMS else "")
    wrong = [{"name": name, "why": unseen if id not in nodes else "names what you may see, but not change"}
             for name, id in given.items() if id not in nodes or id in changes and not nodes[id]["may_change"]]
    return wrong, any(id not in nodes or not (nodes[id]["may_change"] or nodes[id]["body"].get("each")) for id in files)
