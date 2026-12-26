"""A deal and its pipeline."""
from base import About, TheGroup, With
from people import Company, Person
from pkg import Access, Field, Flow, Move, Node, Relation, Stage


class pipeline(Flow):
    """A deal from the first talk to its end: a lead is qualified, gets a proposal, and is won or lost."""
    lead = Stage("active", start=True)
    qualified = Stage("active")
    proposal = Stage("active")
    won = Stage("final")
    lost = Stage("final")
    qualify = Move(frm="lead", to="qualified")
    propose = Move(frm="qualified", to="proposal")
    win = Move(frm="proposal", to="won")
    lose = Move(frm=["lead", "qualified", "proposal"], to="lost")


class Deal(Node):
    """A possible sale to a company: what it is worth a month, in which currency, and the next step."""
    flow = pipeline
    name = Field(max=200, required=True)
    monthly_value = Field(integer=True, note="what it is worth a month, in whole units of its currency")
    currency = Field(max=3, note="three capital letters, such as USD")
    next_step = Field(max=500)
    company = Relation(Company, via=About)
    contacts = Relation(Person, via=With)
    access = Access(see=TheGroup, change=TheGroup)
