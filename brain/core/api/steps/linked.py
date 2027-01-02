"""All that is linked to a Node, for a Step that is done once for each of them (`each` with `linked`)."""

from core.api.language import condition
from core.api.nodes.walk import walk
from core.api.request.refusal import Refusal
from core.api.steps.inputs import NOT_THERE, PAGE, open_node, setting

PAGES = 10              # of links. So it ends in time also where hardly any of the linked Nodes is meant


def all_linked(caller, node, said, so_far):
    """* [{id, record}]: all of them, or it is refused. A part would look like the whole, and nobody would miss the rest. said: `linked` of
    language/step.for_each, of which the caller has found out the Node.
    Refuses: 413 too_big when there are more than the Setting linked_at_once, or one is too long to be read."""
    most, found, after = setting(so_far, "linked_at_once"), [], None
    for _ in range(PAGES):
        page = walk(caller, node, said["link"], way=said["way"], after=after, most=PAGE)
        found += [{"id": one["id"], "record": one["body"]} for one in _whole(caller, page)
                  if one["kind"] == said["kind"] and condition.holds(said["where"], {**so_far, "record": one["body"]})]
        after = page.get("next")
        if len(found) > most or after is None: break
    if len(found) > most or after is not None: raise Refusal(413, "too_big", "More is linked there than can be gone through at once: %d Nodes at the most." % most)
    return found


def _whole(caller, page):
    """Those that did not fit in beside the others are read one by one."""
    whole = [one for one in page["nodes"] if not one.get("left_out")]
    for id in [one["id"] for one in page["nodes"] if one.get("left_out")] + page.get("unread", []):
        try: whole.append(open_node(caller, id, {"pieces": ["body"]}))
        except Refusal as no:
            if no.status not in NOT_THERE: raise
    return whole
