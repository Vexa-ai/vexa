"""Probe · a package only the comparison installs: a kind, a list and a tool that writes."""
from base import Named, ThePerson
from pkg import Access, Entry, Field, Package, Tool, arg, do

package = Package("Probe", "1.0.0", uses={"Base": "^1.0", "Shell": "^2.0"})


class Errand(Named):
    """Something to do."""
    rank = Field(note="a number")
    state = Field(max=20)
    access = Access(see=ThePerson, change=ThePerson)


class Errands(Entry):
    label = "Errands"
    kind = Errand


class AddErrand(Tool):
    """Add an errand."""
    name = Field(max=200, required=True)
    state = Field(max=20, required=True)
    steps = [do.create(as_="errand", body={"kind": "Errand", "name": arg.name, "state": arg.state})]
