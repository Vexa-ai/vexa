from base import In
from pkg import Field, Node, Ref, Tool, arg, do, it


# ── Tools · a person's sidebar, kept on their Pins ────────────────────────────────────────────────────────────────────────
# Each is offered while the person's own Pins Collection is open. Hiding or showing a package's shown entry is a press in the
# panel, never a tool: an agent has no sidebar.
class Pin(Tool):
    """Pin a page to your sidebar. Open your Pins first; the page goes after your other pins."""
    on = Node
    when = [it.kind == "Collection", it.name == "Pins"]
    page = Ref(Node, required=True, note="the id of the page to pin")
    steps = [do.link(In, frm=it, to=arg.page)]


class Unpin(Tool):
    """Take a pinned page off your sidebar. Open your Pins first. A fixed entry cannot be unpinned."""
    on = Node
    when = [it.kind == "Collection", it.name == "Pins"]
    page = Ref(Node, required=True, note="the id of the pinned page")
    steps = [do.unlink(In, frm=it, to=arg.page)]


class MovePin(Tool):
    """Put your pins in a new order. Open your Pins first, and send every pinned page's id in the order you want."""
    on = Node
    when = [it.kind == "Collection", it.name == "Pins"]
    order = Field(max=40, many=True, required=True, note="the pinned pages' ids, first to last")
    steps = [do.fact(on=it, body={"kind": "pin_order", "order": arg.order})]


class SwitchGroup(Tool):
    """Work in another of your groups: its packages fill your sidebar, and new records are made in it. Open your Pins first."""
    on = Node
    when = [it.kind == "Collection", it.name == "Pins"]
    group = Ref(Node, required=True, note="the id of one of the groups whoami lists")
    steps = [do.fact(on=it, body={"kind": "current_group", "group": arg.group})]


class SetWorkspacePackages(Tool):
    """Switch packages on or off for a group's workspace: what its members' sidebar and pages show. A view, never access: every
    record stays as it is and the core still decides who sees it; only one who may change the group may write it. only: these and
    no others; turn_on adds, turn_off takes away (the lowest layer's packages and the Shell stay on whatever is said). Send all
    three, [] for those you do not use, and name at least one package."""
    group = Ref(Node, required=True, note="the id of the group")
    only = Field(max=80, many=True, required=True, note="package names: when not empty, every other package is off; [] leaves the set as it is")
    turn_on = Field(max=80, many=True, required=True, note="package names to switch on; [] for none")
    turn_off = Field(max=80, many=True, required=True, note="package names to switch off; [] for none")
    steps = [do.fact(on=arg.group, body={"kind": "workspace_packages", "only": arg.only, "on": arg.turn_on, "off": arg.turn_off})]


class SetUse(Tool):
    """What the person sets Vexa up for: workspace (their meetings, people, actions), api (building their own
    product on the Meeting API), or both. It decides what they see first. Open your Pins first."""
    on = Node
    when = [it.kind == "Collection", it.name == "Pins"]
    use = Field(values=["workspace", "api", "both"], required=True)
    steps = [do.fact(on=it, body={"kind": "use", "use": arg.use})]


class NameWorkspace(Tool):
    """Name the person's workspace and say their role (Set up's first step). Open your Pins first."""
    on = Node
    when = [it.kind == "Collection", it.name == "Pins"]
    name = Field(max=80, required=True)
    role = Field(values=["founder", "sales", "success", "other"], required=True)
    steps = [do.fact(on=it, body={"kind": "workspace", "name": arg.name, "role": arg.role})]


class SetTheme(Tool):
    """Show the panel light, dark, or as the system does. Open your Pins first."""
    on = Node
    when = [it.kind == "Collection", it.name == "Pins"]
    theme = Field(values=["light", "dark", "system"], required=True, note="light, dark or system")
    steps = [do.fact(on=it, body={"kind": "theme", "theme": arg.theme})]


class PanelNow(Tool):
    """Read the current PanelPresence and its timestamp. Pass the sign_ins group id from whoami as space if present.
    The body gives open, page, record, title and visible records in view. On Home or a table, use preview_view, when you have it, with
    table.pins or this result's id, table.page, table.base and keys from table.columns. Let the user confirm."""
    space = Ref(Node, note="Omit without a sign_ins group. For a missing presence in your own sign_ins group, use batch once with {op: node, key: shell:presence, space: <group>, body: {kind: PanelPresence, open: false}}. Wait for the panel to report it is open.")
    steps = [do.get(key="shell:presence", space=arg.space)]


class ShowInPanel(Tool):
    """Open a page in the person's Vexa panel and point at one record on it, so you both look at the same thing. pins: their
    Pins' id (open_by_key shell:pins in their sign-ins group's space). page: the record whose page opens; highlight: a record on that page to mark (the page's own
    id marks nothing); label: a few words shown over the page. An open panel opens it at once and keeps the mark until the person moves; a closed one does
    not open it later (panel_now says whether it is open)."""
    pins = Ref(Node, required=True, note="the person's Pins: open_by_key shell:pins in their sign-ins group's space")
    page = Ref(Node, required=True, note="the record whose page opens")
    highlight = Ref(Node, required=True, note="a record on that page to mark; the page's own id to mark nothing")
    label = Field(max=80, required=True, note="a few words shown over the page, like what you want them to look at")
    steps = [do.fact(on=arg.pins, body={"kind": "show", "page": arg.page, "highlight": arg.highlight, "label": arg.label})]
