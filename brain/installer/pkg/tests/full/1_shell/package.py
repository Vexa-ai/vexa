"""Shell · what a page of these examples may hold, and the words, colours and icons it is drawn with."""
from pkg import Colors, Component, Entry, Field, Items, Node, Package, Text, Tool, Type, Words, arg, do, it
from base import In


# ---- components --------------------------------------------------------------------------------------------------------------------
class Frame(Component):
    """The page of one record."""
    title = Text(required=True)
    eyebrow = Text()
    holds = True


class Section(Component):
    """A titled part of the page."""
    title = Text(required=True)
    id = Text()
    look = Text(values=["plain", "bare"])
    holds = True


class Kv(Component):
    """A label and a value a row."""
    rows = Items("label", "value", "opens", required=True)


class Thread(Component):
    """Lines one under another."""
    items = Items("who", "text", "at", "name", "stars", required=True)
    empty = Text()


class Refs(Component):
    """Linked records."""
    items = Items("key", "name", "sub", required=True)
    empty = Text()


class Links(Component):
    """Links that leave the page."""
    title = Text()
    items = Items("name", "to", "sub", "query", required=True)


class Text(Component):
    """One text."""
    value = Text(required=True)


class Board(Component):
    """Records of a Type on a Flow, a column a stage."""
    kind = Type(flow=True, required=True)
    items = Items("id", "name", "stage", required=True)
    empty = Text()


class Tally(Component):
    """A count a stage or a day."""
    kind = Type(flow=True, required=True)
    by = Text(values=["stage", "day"])
    rows = Items("label", "count")


class Table(Component):
    """Rows whose columns the page names."""
    columns = Items("key", "label", "as", required=True)
    rows = Items("key", open=True, required=True)
    opens = Text()
    empty = Text()


class Drawer(Component):
    """What a picked row opens."""
    id = Text(required=True)
    title = Text(required=True)
    sub = Text()
    holds = True


class Transcript(Component):
    """Who said what, and when."""
    lines = Items("who", "start", "end", "text", required=True)
    empty = Text()


class Figures(Component):
    """A row of figures."""
    holds = True


class Figure(Component):
    """One figure."""
    label = Text(required=True)
    take = Text(values=["count", "sum"])


class Press(Component):
    """A button."""
    label = Text(required=True)
    connection = Text()


# ---- the sidebar's own entries -----------------------------------------------------------------------------------------------------
class Waiting(Entry):
    label = "Waiting"
    reads = "waiting"
    icon = "waiting"
    fixed = True
    under = "spaces"


class Shared(Entry):
    label = "Shared"
    reads = "shared"
    icon = "shared"
    fixed = True
    under = "spaces"
    hide_empty = True


class Settings(Entry):
    label = "Settings"
    reads = "settings"
    icon = "settings"
    fixed = True
    last = True


# ---- tools -------------------------------------------------------------------------------------------------------------------------
class Pin(Tool):
    """Keep the open record on a page."""
    on = Node
    page = Field(max=40, required=True)
    steps = [do.link(In, frm=it, to=arg.page)]


class Unpin(Tool):
    """Take the open record off a page."""
    on = Node
    page = Field(max=40, required=True)
    steps = [do.unlink(In, frm=it, to=arg.page)]


# ---- words and colours -------------------------------------------------------------------------------------------------------------
class ShellWords(Words):
    more = "More"
    back = "Back"
    missing = "\u2014"
    times = "\u00d7"
    arrows = {"up": "\u2191", "down": "\u2193"}
    dates = {
        "locale": "en-GB",
        "day": {"day": "numeric", "month": "short", "year": "numeric"},
        "dayThisYear": {"day": "numeric", "month": "short"},
        "time": {"hour": "2-digit", "minute": "2-digit"},
        "join": ", ",
    }


class ShellColors(Colors):
    bg = ("#fafafa", "#141414")
    card = ("#ffffff", "#1c1c1c")
    control = ("#ffffff", "#242424")
    sidebar = ("#f2f2f2", "#101010")
    sidebar_selected = ("#e6e6e6", "#2a2a2a")
    sidebar_text = ("#222222", "#eeeeee")
    text_1 = ("#111111", "#f5f5f5")
    text_2 = ("#444444", "#cccccc")
    text_3 = ("#5f5f66", "#a3a3a3")
    accent = ("#1f5fbf", "#7fb0ff")
    series_1 = ("#1f5fbf", "#7fb0ff")
    series_2 = ("#a03c00", "#ffa060")
    series_3 = ("#2f6f2f", "#80d080")
    series_4 = ("#8a2f8a", "#e090e0")
    series_5 = ("#7a5a00", "#e0c050")
    series_6 = ("#006a70", "#60d0d8")
    contrast = [
        ("text_1", "bg", 4.5),
        ("text_1", "card", 4.5),
        ("text_1", "control", 4.5),
        ("text_2", "bg", 4.5),
        ("text_2", "card", 4.5),
        ("text_3", "bg", 4.5),
        ("text_3", "card", 4.5),
        ("text_3", "sidebar", 4.5),
        ("sidebar_text", "sidebar", 4.5),
        ("sidebar_text", "sidebar_selected", 4.5),
        ("accent", "bg", 3),
        ("accent", "card", 3),
        ("accent", "sidebar", 3),
        ("series_1", "card", 3),
        ("series_2", "card", 3),
        ("series_3", "card", 3),
        ("series_4", "card", 3),
        ("series_5", "card", 3),
        ("series_6", "card", 3),
    ]


package = Package("Shell", "2.1.0", uses={"Base": "^1.1"}, serves="/", provides=["view.catalog"],
                  files=["view.catalog.json", "ui/host.html", "ui/*.js", "ui/*.css", "ui/icons/*.svg"])
