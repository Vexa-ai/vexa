from base import About, Cites, LinksTo, PartOf, Within
from pkg import View, at, each, facts, it, links, ui, view
from ..models.article import Article
from ..models.category import Category
from ..models.section import Section


# ── Views: the article as a reader sees it; what draws it is the Shell's ───────────────────────────────────────────────
class ArticleView(View):
    on = Article
    # one read of the sections, for the body and for Contents (anchor: its id); in the order of their links (as they were
    # added), by `order` once the Shell's prose body sorts (order_by)
    sections = each(links(it, PartOf, dir="in", kind=Section), key=str(at.id), anchor=str(at.id), title=str(at.body.heading), act=str(at.body.heading),
                    text=str(at.body.text), order=str(at.body.order), depth=str(at.body.depth))   # act: the heading on today's cards
    subject = each(links(it, About, dir="out"), key=str(at.id), name=str(at.body.name), kind=str(at.body.kind),
                   label=str(at.body.kind), value=str(at.body.name), href=str(at.id), logo=str(at.body.logo))   # the infobox's row
    links_here = each(links(it, LinksTo, dir="in", kind=Article), key=str(at.id), name=str(at.body.name), kind=str(at.body.kind))   # what links here
    categories = each(links(it, Within, dir="out", kind=Category), key=str(at.id), name=str(at.body.name), title=str(at.body.name), href=str(at.id))
    cites = each(facts(it, "cite"), n=str(at.body.n), title=str(at.body.kind_), src=str(at.body.source), meeting=str(at.body.source),
                 at=str(at.body.said_at))   # the Shell's Text links [n] to src (a call at its second). Whoever reads the article reads its facts, so none holds the source's words
    sources = each(links(it, Cites, dir="out"), key=str(at.id), name=str(at.body.name), kind=str(at.body.kind))   # the sources by their own names: only those the reader may see
    talk = each(facts(it, "talk"), who=str(at.at), text=str(at.body.text), source=str(at.source), of=str(at.body.reply_to), topic=str(at.body.topic))
    history = each(facts(it, "edited"), who=str(at.at), text=str(at.body.why), source=str(at.source), rev=str(at.body.rev), what=str(at.body.section),
                   part=str(at.body.heading))   # who, when, which section (what: its id; part: "Lead", "Hatnote", "" the whole article), why; before and after are read_revision at rev and rev + 1
    page = ui.frame(title=it.name, eyebrow="Wiki", look="article", kids=[   # "Wiki" once, over the title
        ui.tabs(id="article", kids=[
            ui.tab(label="Article", kids=[
                ui.text(value=it.hatnote, create="Article"),
                ui.text(value=it.lead, cite="on", cites=view.cites, create="Article"),
                ui.contents(items=view.sections),
                # the sections are the article's body: a heading each (Contents links to it), their markdown drawn, each [n] a
                # superscript to its source
                ui.text(items=view.sections, cite="on", cites=view.cites, create="Article", empty="No sections yet. Ask your agent to write one."),
                ui.section(title="References", id="refs", quiet="on", kids=[ui.citations(items=view.cites, empty="None"), ui.refs(items=view.sources, empty="")]),
                ]),
            ui.tab(label="Talk", count=view.talk, kids=[
                ui.text(value="Talk is for the article, not its subject: what to check, what to add, where it is wrong."),
                ui.thread(items=view.talk, empty="No talk yet", by="day", sources="Shell=You|=Agent"),
                ui.addfact(label="Add to talk", kind="talk", placeholder="A question or a source to check", save="Post", cancel="Cancel")]),
            ui.tab(label="History", kids=[
                ui.thread(items=view.history, empty="No edits yet", by="day", sources="Shell=You|=Agent")])]),
        ui.section(title="", look="bare", side="on", once=view.subject, kids=[
            ui.infobox(title=it.name, image=view.subject["/0/logo"], rows=view.subject, foot="From its subject's record", foot_href=view.subject["/0/href"])]),
        ui.section(title="What links here", count=view.links_here, quiet="on", side="on", kids=[ui.refs(items=view.links_here, empty="Nothing yet")]),
    ])
