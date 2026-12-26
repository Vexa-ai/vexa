from base import Named, TheGroup
from pkg import Access, Field


class Category(Named):
    """A category articles are in (Within): its name and a line about it. Made by people as they write, so a record, not a
    package's Collection; a wiki's own, not a Topic of Calls (what was talked about in calls)."""
    name = Field(max=80, required=True)

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "pin"
