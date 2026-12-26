"""Audiences · who gets which packages."""
from pkg import Entry, Package


class Members(Entry):
    label = "Members"
    reads = "members"
    icon = "person"


package = Package("Audiences", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1"},
                  audiences={"Readers": {"gets": ["Documents"], "signup": "/readers"}})
