"""Connectors · the records kept for each outside service a brain reads."""
from pkg import Field, Node, Package, Tool, arg, do


class Connection(Node):
    """One outside service a package declares; its fields are the broker's."""
    name = Field(max=64, required=True)
    host = Field(max=253, required=True)
    auth = Field(max=20, required=True)
    calls = Field(shape={}, required=True)


class ServiceNote(Node):
    """What someone noted about a service."""
    text = Field(max=400)

    class Meta:
        strict = True
        written_by = ["NoteService"]


class NoteService(Tool):
    """Note something about a service."""
    text = Field(max=400, required=True)
    steps = [do.create(as_="note", body={"kind": "ServiceNote", "text": arg.text})]


package = Package("Connectors", "1.0.0", uses={"Base": "^1.1"})
