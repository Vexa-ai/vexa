"""Tools for tickets. take_support, ask_support, resume_support and solve_support come from the stages' moves.

Every input is required: send empty text for what is not known.
"""
from base import About, With
from people import Company, Person
from pkg import Field, Ref, Tool, arg, do, it, now

from ..models.ticket import Ticket


class AddTicket(Tool):
    """Add a ticket from a company, as new, received now. Look for it first with find: a second call makes a second record."""
    subject = Field(max=200, required=True)
    company = Ref(Company, required=True)
    message = Field(max=4000, required=True, note="what they wrote; empty if not known")
    steps = [do.create(as_="ticket", body={"kind": "Ticket", "subject": arg.subject, "stage": "new", "received_at": now(),
                                            "message": arg.message}),
             do.link(About, frm="ticket", to=arg.company)]


class OpenTicket(Tool):
    """Open a ticket. The tools for the open ticket are offered next: ticket_from and the stages' moves."""
    opens = True
    ticket = Ref(Ticket, required=True)
    steps = [do.get(id=arg.ticket)]


class TicketFrom(Tool):
    """Say who the open ticket is from. Each call adds the person it names; one linked by mistake stays."""
    on = Ticket
    person = Ref(Person, required=True)
    steps = [do.link(With, frm=it, to=arg.person)]
