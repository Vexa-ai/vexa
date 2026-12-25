from base import Filed
from pkg import Tool, do, it
from ..models.agent_reads_my_calls import AgentReadsMyCalls


class AllowAgentReadsMyCalls(Tool):
    """Let my agent read my calls: Meetings then files a "Recap this call" job for each of my past calls, at most 40 an hour.
    Pressed again after Stop, the same yes comes back."""
    steps = [do.create(as_="consent", own_key="consent", existing="unend", body={"kind": "AgentReadsMyCalls"}),
             do.link(Filed, frm="consent", to={"$account": "meetings"})]


class StopAgentReadsMyCalls(Tool):
    """Stop my agent reading my calls: no past call is filed from now, one already queued included. Open your yes first."""
    on = AgentReadsMyCalls
    steps = [do.end(on=it, reason="revoked")]
