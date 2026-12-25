from base import TheGroup
from pkg import Access, Field, Node


class PanelPresence(Node):
    """Where the person's Vexa panel is now: one record per person, at their key shell:presence in their sign-ins group's key space
    (ui/presence.js). The panel replaces its body when it moves; it is never a log."""
    open = Field(values=[True, False], required=True, note="whether the panel is open and in front")
    page = Field(max=300, note="the panel's own link: ?o=<record id>, ?t=<Type>")
    record = Field(max=36, note="the open record's id")
    title = Field(max=120, note="the page's heading")
    view = Field(max=36, many=True, note="the records on screen, at most 20")
    table = Field(shape={}, note="Optional columns or widget keys, layout and version, without row data")

    # ── Access: the person's sign-ins group (all their own sign-ins and their agent) sees and changes it
    access = Access(see=TheGroup, change=TheGroup)
