"""Extra · the contributor of pkg's contribution tests: reviews of books, added to Shelf's Books list as joined columns and to a
Book's page as a section. It addresses Shelf; Shelf never names it (S3)."""
from pkg import Field, Columns, PagePart, each, links, it, at, view, ui, Package
from base import Named, About
from shelf import Books, Book


class Review(Named):
    """A review of a book: its isbn, its stars, and when it was written."""
    isbn = Field(max=20, required=True)
    stars = Field(max=2)
    written = Field(max=40)


class BookReviews(Columns):
    entry = Books
    joined = {"kind": "Review", "by": "isbn", "match": "isbn", "columns": [
        {"key": "review_stars", "label": "Stars", "field": "stars", "as": "number"},
        {"key": "review_written", "label": "Reviewed", "field": "written", "as": "when", "quiet": True}]}


class BookReviewSection(PagePart):
    on = Book
    reviews = each(links(it, About, dir="in", kind=Review), name=str(at.body.name), stars=str(at.body.stars))
    kids = [ui.section(title="Reviews", kids=[ui.thread(items=view.reviews, empty="None")])]


package = Package("Extra", "1.0.0", uses={"Base": "^1.0", "Shell": "^2.0", "Shelf": "^1.0"})
