"""Tools for people, companies and deals. win_pipeline and lose_pipeline come from the Pipeline's moves and name the deal themselves.

A tool with `on` acts on the record open in the agent's session: open_person and open_deal open one.

Every input is required: send empty text for what is not known, and the page leaves it out. What a person writes is theirs
alone until they share it.
"""
from base import About, WorksAt, With
from pkg import Field, Ref, Tool, arg, do, it

from ..models.crm import Company, Deal, Person


class AddCompany(Tool):
    """Add a company. Look for it first with find: a second call makes a second record."""
    name = Field(max=200, required=True)
    domain = Field(max=200, required=True, note="empty if not known")
    about = Field(max=2000, required=True, note="empty if not known")
    steps = [do.create(as_="company", body={"kind": "Company", "name": arg.name, "domain": arg.domain, "about": arg.about})]


class AddPerson(Tool):
    """Add a person. Look for them first with find: a second call makes a second record. Then open them with open_person and link their company with works_at_company."""
    name = Field(max=200, required=True)
    email = Field(max=254, required=True, note="empty if not known")
    title = Field(max=200, required=True, note="empty if not known")
    about = Field(max=2000, required=True, note="empty if not known")
    steps = [do.create(as_="person", body={"kind": "Person", "name": arg.name, "email": arg.email, "title": arg.title,
                                            "about": arg.about})]


class OpenPerson(Tool):
    """Open a person. The tools for the open person are offered next: works_at_company."""
    opens = True
    person = Ref(Person, required=True)
    steps = [do.get(id=arg.person)]


class WorksAtCompany(Tool):
    """Say which company the open person works at."""
    on = Person
    company = Ref(Company, required=True)
    steps = [do.link(WorksAt, frm=it, to=arg.company)]


class AddDeal(Tool):
    """Add a deal with a company, in its first stage. Then open it with open_deal to say who it is with."""
    name = Field(max=200, required=True)
    company = Ref(Company, required=True)
    amount = Field(max=40, required=True, note="empty if not known")
    currency = Field(max=3, required=True, note="empty if not known")
    next_step = Field(max=500, required=True, note="empty if not known")
    steps = [do.create(as_="deal", body={"kind": "Deal", "name": arg.name, "stage": "open", "amount": arg.amount,
                                          "currency": arg.currency, "next_step": arg.next_step}),
             do.link(About, frm="deal", to=arg.company)]


class OpenDeal(Tool):
    """Open a deal. The tools for the open deal are offered next: set_deal_contact, set_next_step."""
    opens = True
    deal = Ref(Deal, required=True)
    steps = [do.get(id=arg.deal)]


class SetDealContact(Tool):
    """Say who the open deal is with."""
    on = Deal
    person = Ref(Person, required=True)
    steps = [do.link(With, frm=it, to=arg.person)]


class SetNextStep(Tool):
    """Set the open deal's next step."""
    on = Deal
    next_step = Field(max=500, required=True)
    steps = [do.edit(on=it, set={"next_step": arg.next_step})]
