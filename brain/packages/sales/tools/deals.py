"""Tools for deals. qualify_pipeline, propose_pipeline, win_pipeline and lose_pipeline come from the pipeline's moves.

Every input is required: send empty text for what is not known.
"""
from base import About, With
from people import Company, Person
from pkg import Field, Ref, Tool, arg, do, it

from ..models.deal import Deal


class AddDeal(Tool):
    """Add a deal with a company, as a lead. Look for it first with find: a second call makes a second record."""
    name = Field(max=200, required=True)
    company = Ref(Company, required=True)
    monthly_value = Field(integer=True, required=True, note="what it is worth a month, in whole units; 0 if not known")
    currency = Field(max=3, required=True, note="three capital letters, such as USD")
    next_step = Field(max=500, required=True, note="empty if not known")
    steps = [do.create(as_="deal", body={"kind": "Deal", "name": arg.name, "stage": "lead", "monthly_value": arg.monthly_value,
                                          "currency": arg.currency, "next_step": arg.next_step}),
             do.link(About, frm="deal", to=arg.company)]


class OpenDeal(Tool):
    """Open a deal. The tools for the open deal are offered next: deal_contact and the pipeline's moves."""
    opens = True
    deal = Ref(Deal, required=True)
    steps = [do.get(id=arg.deal)]


class DealContact(Tool):
    """Say who the open deal is with. Each call adds the person it names; one linked by mistake stays."""
    on = Deal
    person = Ref(Person, required=True)
    steps = [do.link(With, frm=it, to=arg.person)]
