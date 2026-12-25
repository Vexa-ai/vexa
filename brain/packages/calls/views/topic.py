from base import BroughtUpBy, NextTo, RunBy, Within
from people import Person
from pkg import View, at, each, facts, it, links, ui, view
from ..models.topic import Topic


class TopicView(View):
    on = Topic
    calls = each(facts(it, "came_up"), key=str(at.body.meeting), name=str(at.body.call))   # every call it came up in: each quote names its call
    run_by = each(links(it, RunBy, dir="out"), key=str(at.id), name=str(at.body.name), sort=str(at.body.sort))
    next_to = each(links(it, NextTo, dir="out", kind=Topic), key=str(at.id), name=str(at.body.name), sort=str(at.body.sort), tone=str(at.body.state))
    within = each(links(it, Within, dir="out", kind=Topic), key=str(at.id), name=str(at.body.name), sort=str(at.body.sort), tone=str(at.body.state))
    holds = each(links(it, Within, dir="in", kind=Topic), key=str(at.id), name=str(at.body.name), sort=str(at.body.sort), tone=str(at.body.state))
    by = each(links(it, BroughtUpBy, dir="out", kind=Person), key=str(at.id), name=str(at.body.name), sort="person")
    said = each(facts(it, "came_up"), who=str(at.body.who), text=str(at.body.text), src=str(at.body.meeting), source=str(at.body.call), at=str(at.body.said_at))
    page = ui.frame(title=it.name, lede=it.about, solo="on", meta=[{"value": it.sort, "field": "sort"}], kids=[
        ui.section(title="Also said as", quiet="on", look="plain", kids=[ui.list(items=it.aliases, look="bullets")]),
        ui.section(title="Linked to", quiet="on", look="plain", kids=[ui.kv(dense="on", rows=[
            {"label": "Run by", "value": view.run_by}, {"label": "Within", "value": view.within}, {"label": "Next to", "value": view.next_to},
            {"label": "Holds", "value": view.holds}, {"label": "Brought up by", "value": view.by}])]),
        ui.section(title="What was said", quiet="on", look="plain", kids=[ui.thread(items=view.said, empty="", look="cards")]),
        ui.section(title="Came up in", quiet="on", look="plain", kids=[ui.refs(items=view.calls, empty="")]),
    ])
