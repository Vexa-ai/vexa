from base import TheGroup
from pkg import Access, Field, Node


class PastCall(Node):
    """One past call as the person's own Vexa list gave it to the history sweep (only under their yes): its Meetings id; its lines,
    the person and the yes it was read under are the mapped facts on it, the newest current."""
    vexa_id = Field(max=40, required=True, note="the Meetings id")

    access = Access(see=TheGroup, change=TheGroup)
