"""The Tickets list, a ticket's page, the Tickets section on a company's page, and the Tickets waiting box on the home page."""
from base import About
from people import Company
from pkg import Entry, HomeBox, PagePart, View, at, each, it, links, ui, view

from ..models.ticket import Ticket


class TicketsEntry(Entry):
    """The sidebar lists tickets as Tickets, the oldest first, with a bar of how many are in each stage."""
    under = "crm"
    label = "Tickets"
    rank = 45       # after Companies (40)
    kind = Ticket
    icon = "task"
    order = "received_at"
    columns = ["subject", "stage", "received_at"]
    view = {"name": ["subject"],
            "headers": {"subject": "Ticket", "received_at": "Came in"},
            "labels": {"stage": {"new": "New", "open": "Open", "waiting": "Waiting on them", "solved": "Solved"}},
            "bar": "stage"}


class TicketView(View):
    on = Ticket
    companies = each(links(it, Ticket.company), key=at.id, name=at.body.name, sub=at.body.domain)
    requesters = each(links(it, Ticket.requester), key=at.id, name=at.body.name, sub=at.body.title)
    page = ui.frame(eyebrow=it.stage, title=it.subject, kids=[
        ui.kv(rows=[{"label": "Came in", "value": it.received_at}, {"label": "What they wrote", "value": it.message}]),
        ui.section(title="Company", kids=[ui.refs(items=view.companies, empty="No company linked yet")]),
        ui.section(title="From", kids=[ui.refs(items=view.requesters, empty="Nobody linked yet")]),
    ])


class CompanyTickets(PagePart):
    """A company's tickets, on its page."""
    on = Company
    tickets = each(links(it, About, dir="in", kind=Ticket), key=at.id, name=at.body.subject, sub=at.body.stage)
    kids = [ui.section(title="Tickets", kids=[ui.refs(items=view.tickets, empty="No tickets yet")])]


class TicketsWaiting(HomeBox):
    """The tickets not solved yet on the home page: how many, how many in each stage, and the oldest, with the time each came in."""
    title = "Tickets waiting"
    kind = Ticket
    where = {"all": [{"path": "record.stage", "op": "ne", "value": "solved"}]}
    number = "count"
    split = "stage"
    rows = {"lim": 3, "order": "received_at", "right": ["received_at"]}
    rank = 70
