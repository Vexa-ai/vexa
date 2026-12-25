from base import TheGroup
from pkg import Access, Field, Node


class VexaBot(Node):
    """One call as the person's own Vexa list last gave it (the sweep's row; named after the /bots list it is read from, it holds
    a call, not a bot): its Meetings id; its status, end and lines are the
    mapped facts on it, the newest current."""
    vexa_id = Field(max=40, required=True, note="the Meetings id")

    access = Access(see=TheGroup, change=TheGroup)
