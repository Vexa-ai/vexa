"""Probe: a small Package that only the comparison and `one-write` install. A Kind, its list in pages/, and a Tool that writes."""
from installer.words import Field, Named, Package, Tool, arg, do

package = Package("Probe", "1.0.0")


class Errand(Named):
    """Something to do."""
    rank = Field(note="a number")
    state = Field(max=20)
    # one field more


class AddErrand(Tool):
    """Add an errand."""
    name = Field(max=200, required=True)
    state = Field(max=20, required=True)
    steps = [do.make(body={"kind": "Errand", "name": arg.name, "state": arg.state}, save_as="errand")]
