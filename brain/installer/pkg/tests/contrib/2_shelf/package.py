"""Shelf · the target of pkg's contribution tests: books, listed with one joined column of their own and drawn on a page with two
sections. It names no package that adds to it (S3)."""
from pkg import Field, View, Entry, each, it, at, view, ui, Package
from base import Named


class Book(Named):
    """A book on the shelf."""
    isbn = Field(max=20, required=True)
    notes = Field(max=400, many=True)


class Loan(Named):
    """A loan of a book: its isbn, and when it ends."""
    isbn = Field(max=20, required=True)
    until = Field(max=40)


class Books(Entry):
    label = "Books"
    kind = Book
    view = {"joined": {"kind": "Loan", "by": "isbn", "match": "isbn", "columns": [
        {"key": "loan_until", "label": "Lent until", "field": "until", "as": "when"}]}}


class BookView(View):
    on = Book
    notes = each(it.notes, text=str(at))
    page = ui.frame(title=it.name, kids=[
        ui.section(title="About", kids=[ui.kv(rows=[{"label": "ISBN", "value": it.isbn}])]),
        ui.section(title="Notes", kids=[ui.thread(items=view.notes, empty="None")]),
    ])


package = Package("Shelf", "1.0.0", uses={"Base": "^1.0", "Shell": "^2.0"})
