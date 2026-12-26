"""Documents · written pages, for everyone on the brain."""
from pkg import Entry, Field, Package, View, it, ui
from base import Named


class Document(Named):
    """A written page."""
    text = Field(max=20000)


class Documents(Entry):
    label = "Documents"
    kind = Document
    icon = "doc"


class DocumentView(View):
    on = Document
    page = ui.frame(title=it.name, kids=[ui.section(title="Text", kids=[ui.text(value=it.text)])])


package = Package("Documents", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1"}, audience="everyone")
