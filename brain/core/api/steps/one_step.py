"""How is one Step done, whatever its kind?"""

from core.api.connections import ask, broker_stream
from core.api.nodes import find
from core.api.nodes import read
from core.api.nodes import walk
from core.api.request.refusal import Refusal
from core.api.steps import ask_service
from core.api.steps import for_a_person
from core.api.steps import inputs
from core.api.steps import map as mapped
from core.api.steps import require
from core.api.steps import total
from core.api.steps import write

# Each takes (step, so_far, who) and gives what of the answer below is not the usual.
BOTH = {
    "make": write.make, "edit": write.edit, "link": write.link, "unlink": write.link, "add_fact": write.add_fact,
    "end": write.end, "bring_back": write.end,
}
ONLY_AUTOMATION = {
    "act_for": for_a_person.act_for, "require": require.require, "ask_service": ask_service.ask_service, "map": mapped.map_event,
    "reduce": total.reduce,
}
# A reading Step is the door of its name, asked by the one who acts: the door decides what they see.
ONLY_TOOL = {
    "get_node": read.get_node, "get_node_by_name": read.get_node_by_name, "find": find.find, "walk": walk.walk,
    "ask_about": ask.ask_about, "read_new": broker_stream.read_new,
}


def do_step(step, so_far, who):
    """Does one Step and says what came of it. The forms of the three and of the answer stand in README.md."""
    said = _does(step["op"], who)(step, dict(so_far, target=None), for_a_person.by_their_grant(so_far, who))
    return {"state": "done", "why": None, "answer": None, "made": [], "wrote": 0, **said}


def _does(op, who):
    # language refuses a Step in the wrong place, when it is written and before it is done: this only finds the door.
    if op in BOTH: return BOTH[op]
    if inputs.is_automation(who):
        if op in ONLY_AUTOMATION: return ONLY_AUTOMATION[op]
    elif op in ONLY_TOOL: return _read
    raise Refusal(400, "invalid", "a %s has no step %s" % (who["through"]["kind"], op))


def _read(step, so_far, who):
    return {"answer": ONLY_TOOL[step["op"]](who["caller"], **inputs.asked_of_a_door(step, so_far, who))}
