"""The four lists and the four pages."""
from base import About, Attended, WorksAt, With
from pkg import Entry, View, at, each, it, links, ui, view

from ..models.crm import Company, Deal, Person
from ..models.meeting import Meeting


class Meetings(Entry):
    label = "Meetings"
    kind = Meeting
    icon = "meeting"


class People(Entry):
    label = "People"
    kind = Person
    icon = "person"


class Companies(Entry):
    label = "Companies"
    kind = Company
    icon = "org"


class Deals(Entry):
    label = "Deals"
    kind = Deal
    icon = "deal"


class MeetingView(View):
    on = Meeting
    lines = each(it.lines, who=str(at.speaker), text=str(at.text), at=str(at.at))
    people = each(links(it, Attended, dir="in", kind=Person), key=at.id, name=at.body.name, sub=at.body.title)
    deals = each(links(it, About, dir="out", kind=Deal), key=at.id, name=at.body.name, sub=at.body.stage)
    companies = each(links(it, About, dir="out", kind=Company), key=at.id, name=at.body.name, sub=at.body.domain)
    page = ui.frame(eyebrow=it.platform, title=it.name, kids=[
        ui.kv(rows=[{"label": "Status", "value": it.status}, {"label": "Started", "value": it.started_at},
                    {"label": "Ended", "value": it.ended_at}, {"label": "About", "value": it.about}]),
        ui.section(title="People", kids=[ui.refs(items=view.people, empty="Nobody linked yet")]),
        ui.section(title="Deals", kids=[ui.refs(items=view.deals, empty="No deal linked yet")]),
        ui.section(title="Companies", kids=[ui.refs(items=view.companies, empty="No company linked yet")]),
        ui.section(title="Transcript", kids=[ui.thread(items=view.lines, empty="Nothing said yet")]),
    ])


class PersonView(View):
    on = Person
    companies = each(links(it, WorksAt, dir="out", kind=Company), key=at.id, name=at.body.name, sub=at.body.domain)
    meetings = each(links(it, Attended, dir="out", kind=Meeting), key=at.id, name=at.body.name, sub=at.body.started_at)
    deals = each(links(it, With, dir="in", kind=Deal), key=at.id, name=at.body.name, sub=at.body.stage)
    page = ui.frame(title=it.name, kids=[
        ui.kv(rows=[{"label": "Email", "value": it.email}, {"label": "Title", "value": it.title},
                    {"label": "About", "value": it.about}]),
        ui.section(title="Company", kids=[ui.refs(items=view.companies, empty="No company linked yet")]),
        ui.section(title="Meetings", kids=[ui.refs(items=view.meetings, empty="No meetings yet")]),
        ui.section(title="Deals", kids=[ui.refs(items=view.deals, empty="No deals yet")]),
    ])


class CompanyView(View):
    on = Company
    people = each(links(it, WorksAt, dir="in", kind=Person), key=at.id, name=at.body.name, sub=at.body.title)
    deals = each(links(it, About, dir="in", kind=Deal), key=at.id, name=at.body.name, sub=at.body.stage)
    meetings = each(links(it, About, dir="in", kind=Meeting), key=at.id, name=at.body.name, sub=at.body.started_at)
    page = ui.frame(title=it.name, kids=[
        ui.kv(rows=[{"label": "Domain", "value": it.domain}, {"label": "About", "value": it.about}]),
        ui.section(title="People", kids=[ui.refs(items=view.people, empty="Nobody linked yet")]),
        ui.section(title="Deals", kids=[ui.refs(items=view.deals, empty="No deals yet")]),
        ui.section(title="Meetings", kids=[ui.refs(items=view.meetings, empty="No meetings yet")]),
    ])


class DealView(View):
    on = Deal
    companies = each(links(it, About, dir="out", kind=Company), key=at.id, name=at.body.name, sub=at.body.domain)
    contacts = each(links(it, With, dir="out", kind=Person), key=at.id, name=at.body.name, sub=at.body.title)
    meetings = each(links(it, About, dir="in", kind=Meeting), key=at.id, name=at.body.name, sub=at.body.started_at)
    page = ui.frame(eyebrow=it.stage, title=it.name, kids=[
        ui.kv(rows=[{"label": "Amount", "value": it.amount}, {"label": "Currency", "value": it.currency},
                    {"label": "Next step", "value": it.next_step}, {"label": "About", "value": it.about}]),
        ui.section(title="Company", kids=[ui.refs(items=view.companies, empty="No company linked yet")]),
        ui.section(title="Contact", kids=[ui.refs(items=view.contacts, empty="Nobody linked yet")]),
        ui.section(title="Meetings", kids=[ui.refs(items=view.meetings, empty="No meetings yet")]),
    ])
