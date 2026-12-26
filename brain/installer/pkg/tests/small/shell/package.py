"""Shell · the page of a brain: sign-in, a sidebar from the installed packages, a list per kind, one page per record.

It names no kind of its own. A package adds a list with an Entry and a page with a View; the five components below are all a
page may hold.
"""
from pkg import Component, Items, Package, Text


class Frame(Component):
    """The page of one record: a line above the title, the title, and the parts under it."""
    title = Text(required=True)
    eyebrow = Text()
    holds = True


class Section(Component):
    """A titled part of the page."""
    title = Text(required=True)
    holds = True


class Kv(Component):
    """The record's own fields, a label and a value a row. A row with no value is not drawn."""
    rows = Items("label", "value", required=True)


class Thread(Component):
    """Lines one under another, such as a transcript. `empty` is said when there are none."""
    items = Items("who", "text", "at", required=True)
    empty = Text()


class Refs(Component):
    """Linked records, each a link to its page. `empty` is said when there are none."""
    items = Items("key", "name", "sub", required=True)
    empty = Text()


package = Package("Shell", "3.0.0", uses={"Base": "^1.0"}, serves="/",
                  files=["ui/host.html", "ui/*.js", "ui/*.css", "ui/icons/*.svg"])
