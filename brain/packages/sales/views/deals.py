"""The Deals list, a deal's page, the Deals section on a company's page, and the Open deals box on the home page."""
from base import About, With
from people import Company, Person
from pkg import Entry, HomeBox, PagePart, View, at, each, it, links, ui, view

from ..models.deal import Deal

class DealsEntry(Entry):
    """The sidebar lists deals as Deals, the largest first, with a bar of how many are in each stage."""
    under = "crm"
    label = "Deals"
    rank = 35       # after People (30)
    kind = Deal
    icon = "deal"
    order = "-monthly_value"
    columns = ["name", "stage", "monthly_value", "currency", "next_step"]
    view = {"headers": {"monthly_value": "Per month", "next_step": "Next step"},
            "labels": {"stage": {"lead": "Lead", "qualified": "Qualified", "proposal": "Proposal", "won": "Won", "lost": "Lost"}},
            "bar": "stage"}


class DealView(View):
    on = Deal
    companies = each(links(it, Deal.company), key=at.id, name=at.body.name, sub=at.body.domain)
    contacts = each(links(it, Deal.contacts), key=at.id, name=at.body.name, sub=at.body.title)
    page = ui.frame(eyebrow=it.stage, title=it.name, kids=[
        ui.kv(rows=[{"label": "Per month", "value": it.monthly_value}, {"label": "Currency", "value": it.currency},
                    {"label": "Next step", "value": it.next_step}]),
        ui.section(title="Company", kids=[ui.refs(items=view.companies, empty="No company linked yet")]),
        ui.section(title="Contacts", kids=[ui.refs(items=view.contacts, empty="Nobody linked yet")]),
    ])


class CompanyDeals(PagePart):
    """A company's deals, on its page."""
    on = Company
    deals = each(links(it, About, dir="in", kind=Deal), key=at.id, name=at.body.name, sub=at.body.stage)
    kids = [ui.section(title="Deals", kids=[ui.refs(items=view.deals, empty="No deals yet")])]


class OpenDeals(HomeBox):
    """The open deals in US dollars on the home page: what they are worth a month, how many are in each stage, and the largest.
    A deal in another currency is in the Deals list, not in this sum."""
    title = "Open deals"
    kind = Deal
    where = {"all": [{"path": "record.stage", "op": "ne", "value": "won"},
                     {"path": "record.stage", "op": "ne", "value": "lost"},
                     {"path": "record.currency", "op": "eq", "value": "USD"}]}
    number = {"sum": "monthly_value", "label": "USD per month"}
    split = "stage"
    rows = {"lim": 3, "order": "-monthly_value", "right": ["monthly_value", "stage"]}
    rank = 60
    view = {"label": "Pipeline review", "hides": ["recent", "activity", "wiki", "spaces"]}
