"""Spaces · a place shared with others, and the records filed in it."""
from pkg import Entry, Field, Node, Package, Ref, Tool, View, arg, do, it, ui
from base import About, Filed, Named
from calls import ActionPoint, Meeting
from people import Person


class Space(Named):
    """A shared place."""
    purpose = Field(max=400)


class Spaces(Entry):
    label = "Spaces"
    kind = Space
    icon = "folder"
    under = "spaces"
    view = {"sub": ["about"], "headers": {"name": "Space", "at": "Edited"},
            "linked": {"people": {"link": "About", "dir": "in", "kind": "Person", "names": 3},
                       "companies": {"link": "About", "dir": "in", "kind": "Company", "names": 3},
                       "last_call": {"link": "Filed", "dir": "in", "kind": "Meeting", "newest": "started_at"}},
            "home": [{"type": "head", "title": "Spaces"}]}


class SpaceView(View):
    on = Space
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "For", "value": it.purpose}])])


class AddToSpace(Tool):
    """File a record in a space."""
    space = Ref(Space, required=True)
    item = Ref(Node, required=True)
    refused = "It cites a source this space cannot see"
    steps = [do.link(Filed, frm=arg.item, to=arg.space)]


class ShareCallInSpace(Tool):
    """File a call in a space."""
    space = Ref(Space, required=True)
    meeting = Ref(Meeting, required=True)
    refused = "It cites a source this space cannot see"
    steps = [do.link(Filed, frm=arg.meeting, to=arg.space)]


package = Package("Spaces", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1", "People": "^1.0", "Calls": "^1.0"})
