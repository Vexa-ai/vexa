from base import PartOf
from pkg import View, at, each, it, links, ui, view
from ..models.article import Article
from ..models.section import Section


class SectionView(View):
    on = Section
    article = each(links(it, PartOf, dir="out", kind=Article), key=str(at.id), name=str(at.body.name))
    page = ui.frame(title=it.heading, up=view.article, meta=[{"value": "Section"}], kids=[ui.text(value=it.text, create="Article")])   # its edits are on its article's History
