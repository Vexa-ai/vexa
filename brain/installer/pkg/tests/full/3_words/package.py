"""Words · one group's own words for a call, seeded where only that group sees them."""
from pkg import Collection, Package, Seeded
from base import ViewWords


class OurWords(Collection):
    """The group's words."""


class MeetingWords(Seeded):
    """Our words for a call."""
    kind = ViewWords
    inside = OurWords
    body = {"on": "Meeting", "role": "status", "tree": {"tree_title": "Our calls"}}


package = Package("Words", "1.0.0", uses={"Base": "^1.1", "Calls": "^1.0"})
