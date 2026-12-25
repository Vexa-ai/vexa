"""A ticket and its stages."""
from base import About, TheGroup, With
from people import Company, Person
from pkg import Access, Field, Flow, Move, Node, Relation, Stage


class support(Flow):
    """A ticket from the moment it comes in: someone takes it, it may wait on the customer, and it is solved."""
    new = Stage("active", start=True)
    open = Stage("active")
    waiting = Stage("resting")
    solved = Stage("final")
    take = Move(frm="new", to="open")
    ask = Move(frm="open", to="waiting")
    resume = Move(frm="waiting", to="open")
    solve = Move(frm=["new", "open", "waiting"], to="solved")


class Ticket(Node):
    """A question or a fault a customer sent: what it is about, when it came in, and from whom."""
    flow = support
    subject = Field(max=200, required=True)
    received_at = Field(max=40, note="when it came in, as an ISO time")
    message = Field(max=4000, note="what they wrote")
    company = Relation(Company, via=About)
    requester = Relation(Person, via=With)
    access = Access(see=TheGroup, change=TheGroup)
