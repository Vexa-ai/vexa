"""What would do harm when it is done a second time.

A run that stopped is done again from its first Step, and an event may come twice. So what an Automation writes finds what it wrote before: a Node
has a name, a Fact carries the id of its event, a field says the same again."""

from core.api.language.condition import reads_the_clock
from core.api.language.trigger import is_clock, triggers_of

ID_OF_THE_EVENT = ({"op": "get", "args": ["fact.event_id"]}, {"op": "get", "args": ["fact.body.event_id"]})


def harm_of_again(body):
    """Each thing in an Automation that would be done twice, and how to write it so that it is not."""
    wrong = []
    for part in ("steps", "on_fail"):
        steps = steps_of(body, part)
        wrong += [_wrong(where, why) for where, step in steps for why in _of_one(step)]
    return wrong + _of_the_clock(body)


def steps_of(body, part):
    """* [(where it stands, the Step)], each out of the condition it may stand in."""
    return [("%s.%d.step" % (part, number), one["step"]) if "step" in one else ("%s.%d" % (part, number), one)
            for number, one in enumerate(body.get(part, []))]


def _of_one(step):
    if step["op"] == "make" and "key" not in step: yield "makes a second Node when it is done again: give it a key, by what it is"
    if step["op"] == "make" and reads_the_clock(step.get("key")):
        yield "has another name each time: name it by what it is, not by the time it is now"
    if step["op"] == "add_fact" and step["body"].get("event_id") not in ID_OF_THE_EVENT:
        yield "is written once more when it is done again: name the event it is about, event_id: get of fact.event_id, or make a Node with a key"


def _of_the_clock(body):
    """A clock without for_each acts on its start alone, and one that was missed is lost. What it goes over, or asks for, is there the next time too."""
    if not any(is_clock(one) and "for_each" not in one for one in triggers_of(body["trigger"])): return []
    return [_wrong(where, "is lost with a start that was missed: go over the Nodes with for_each, or only ask a service and let the Mapping write")
            for where, step in steps_of(body, "steps") if step["op"] not in ("ask_service", "require", "act_for")]


def _wrong(where, why): return {"where": where, "why": why}
