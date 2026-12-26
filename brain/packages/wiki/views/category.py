from base import Within
from pkg import View, at, each, it, links, ui, view
from ..models.article import Article
from ..models.category import Category


class CategoryView(View):
    on = Category
    articles = each(links(it, Within, dir="in", kind=Article), key=str(at.id), name=str(at.body.name), sub=str(at.body.about))
    page = ui.frame(title=it.name, lede=it.about, meta=[{"value": "Category"}], kids=[
        ui.section(title="Articles", count=view.articles, kids=[ui.refs(items=view.articles, empty="No articles in it yet")]),
    ])
