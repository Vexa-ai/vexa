from base import Named, TheGroup
from pkg import Access, Field


class Topic(Named):
    """Something that came up in a call and is worth its own record: a technology, a product, a programme, a standard, an event,
    or an organisation we do not deal with (kept outside People: never a Person or Company; it becomes a Company only when one
    is added for it, from a call, a meeting or an email), or a person named who was not in the call (one in the call is a Person). Linked, never prose:
    About each Meeting it came up in, and to each record it relates to (RunBy, NextTo, Within, BroughtUpBy); what was said is a
    came_up fact, with the call and its second. Vexa proposes it; the person keeps, drops or merges it. A dropped one is
    remembered (its name and aliases are never proposed again)."""
    name = Field(max=80, required=True)
    sort = Field(values=["technology", "product", "programme", "standard", "event", "organisation", "person", "place", "concept", "other"], required=True,
                 note="what kind of thing it is; organisation: one we do not deal with, never a Person or Company; person: someone named who was not in the call (someone in the call stays a Person); an organisation becomes a Company only when one is added for it")
    aliases = Field(max=80, many=True, note="other names it was said as: Sunflower, the Larkfield oven")
    state = Field(values=["proposed", "kept", "dropped", "merged"], note="proposed by Vexa; kept or dropped by the person (a dropped one is the remembered \"not an item\": its name and aliases are never proposed again); merged into another")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "pin"
