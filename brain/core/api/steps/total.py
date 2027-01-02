"""How is something worked out over all the Nodes linked to one, and kept in a field of it (`reduce`)?"""

from core.api.language import condition
from core.api.language import value
from core.api.nodes import read
from core.api.request.refusal import Refusal
from core.api.steps.inputs import PAGE, needed, node_of, open_node, same, setting
from core.api.steps.write import write_fields

AT_ONCE = 50                    # Nodes in one read: few enough that long ones still fit one answer


def reduce(step, so_far, who):
    """All of them are read, or nothing is written: a sum over a part would look like the whole."""
    node = node_of(step["node"], so_far, who)
    got = open_node(who["caller"], node, {"pieces": ["body"]})
    linked, unread = _linked(step, node, so_far, who)
    if unread and step["unread"] == "stop": raise Refusal(404, "not_found", "a linked Node may not be read, so there is no sum")
    total = _sum(step, linked, so_far)
    if step["field"] in got["body"] and same(got["body"][step["field"]], total): return {}
    return write_fields(node, got, {step["field"]: total}, ["reduce", step["field"]], who)


def _linked(step, node, so_far, who):
    """-> (the texts of the linked Nodes, in the order of the links; whether some may not be read). One that ended is no longer linked, and one
    of another Kind than the Step names is not meant. Of what may not be read nobody can say the Kind."""
    caller, most, ids, after = who["caller"], setting(so_far, "linked_nodes"), [], None
    while True:
        page = open_node(caller, node, {"pieces": ["links"], "links": {"kind": step["link"], "most": PAGE, "after": after}})
        ids += [link["id"] for link in page["links"] if link["way"] == step["way"] and not link.get("ended")]
        if len(ids) > most: raise Refusal(413, "too_big", "more Nodes are linked than one sum may read")
        after = (page.get("next") or {}).get("links")
        if not after: break

    ids = list(dict.fromkeys(ids))
    paths = [path.split(".")[1:] for path in value.paths_of(step.get("where")) if path.split(".")[0] == "record"]
    fields = sorted({path[0] for path in paths + [step.get("take", "").split(".")] if path and path[0]})
    texts, unread = {}, False
    for i in range(0, len(ids), AT_ONCE):
        page = read.get_nodes(caller, ids[i:i + AT_ONCE], {"pieces": ["body"], "fields": fields})
        if page["unread"] or any(one.get("left_out") for one in page["nodes"]):
            raise Refusal(413, "too_big", "the linked Nodes are too large to be read together")
        unread = unread or bool(page["missing"])
        texts.update({one["id"]: one["body"] for one in page["nodes"] if not one.get("ended") and step.get("kind", one["kind"]) == one["kind"]})
    return [texts[one] for one in ids if one in texts], unread


def _sum(step, linked, so_far):
    if not linked: return step["usual"]
    hits = [body for body in linked if condition.holds(step.get("where"), dict(so_far, record=body))]
    if step["sum"] == "count": return len(hits)
    taken = [value.value_of({"op": "get", "args": ["record." + step["take"]]}, {"record": body}) for body in hits] if "take" in step else []
    known = {"matched": len(hits), "read": len(linked), "values": [one for one in taken if one is not value.NOTHING]}
    return needed(step["sum"], dict(so_far, **known), "sum")
