"""Wiki · articles in categories, listed on a page drawn as a home."""
from pkg import Entry, Field, Package, Ref, Tool, View, arg, do, it, ui
from base import Named


class Article(Named):
    """A page about one thing."""
    lead = Field(max=600)
    links = Field(integer=True)


class Category(Named):
    """What an article is about."""
    icon = Field(max=40)


class Articles(Entry):
    label = "Wiki"
    kind = Article
    icon = "doc"
    view = {"headers": {"name": "Article", "links": "Linked from", "at": "Edited"},
            "home": [{"type": "head", "title": "Wiki"}]}


class ArticleView(View):
    on = Article
    page = ui.frame(title=it.name, kids=[ui.section(title="Lead", kids=[ui.text(value=it.lead)])])


class WriteSection(Tool):
    """Write a section of an article."""
    article = Ref(Article, required=True)
    key = Field(max=40, pattern="^[a-z0-9_]{1,40}$", required=True)
    text = Field(max=4000, required=True)
    steps = [do.fact(on=arg.article, body={"kind": "section", "key": arg.key, "text": arg.text})]


class RewriteSection(Tool):
    """Write a section again, with the records it cites."""
    article = Ref(Article, required=True)
    text = Field(max=4000, required=True)
    cites = Field(max=80, many=True, max_items=20, required=True)
    steps = [do.fact(on=arg.article, body={"kind": "section", "text": arg.text, "cites": arg.cites})]


package = Package("Wiki", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1"})
