"""Is it so? If not, the work ends here, and that is no mistake."""

from core.api.language import condition
from core.api.language import value
from core.api.request.refusal import Refusal
from core.api.steps.inputs import node_of, read_record


def require(step, so_far, who):
    """Reads the Node as it is now, by the Rights of the one who acts, and writes nothing. One that has ended counts as not there."""
    if "node" in step: node = node_of(step["node"], so_far, who)
    elif so_far.get("node"): node = so_far["node"]
    else: raise Refusal(400, "invalid", "require: there is no Node here to look at")
    got, record = read_record(who["caller"], node, value.paths_of(step["that"]))
    if got.get("ended"): raise Refusal(404, "not_found")
    now = dict(so_far, target=record)
    if "node" not in step: now["record"] = record       # the Node of the work itself: what it says now, not when the work began
    if condition.holds(step["that"], now): return {}
    return {"state": "nothing to do", "why": "not_so"}
