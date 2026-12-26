from base import TheGroup
from pkg import Access, Field, Node


class CallGuests(Node):
    """Who a calendar invited to a call, by address: the outside guests' bare emails, lowercased (Calendar writes them; the
    group's own, rooms and free mail left out), About its Meeting. Its own record, never a field of the Meeting, because a Meeting
    shared with a Space shows every field to the Space's members: this is filed nowhere and passes nothing, so a partner who
    sees the shared call never sees its guests' addresses. The writer's group alone sees it, and a call's people are matched by these."""
    meeting = Field(max=40, note="the id of the Meeting it is About, when its writer knows it; the About link is what readers follow")
    emails = Field(max=254, many=True, required=True, note="the outside guests' addresses, lowercased")

    access = Access(see=TheGroup, change=TheGroup)
