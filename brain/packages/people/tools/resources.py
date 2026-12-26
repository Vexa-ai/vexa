from base import Filed
from pkg import Field, Ref, Tool, arg, do, keyed
from ..models.company import Company
from ..models.person import Person


class AddCompanyPage(Tool):
    """Link a verified public web page to this company. Use its canonical HTTPS URL."""
    company = Ref(Company, required=True)
    url = Field(max=500, pattern="^https://[^ ]+$", required=True)
    category = Field(values=["website", "linkedin"], required=True)
    steps = [do.create(as_="page", key=keyed(arg.url), body={"kind": "PublicPage", "url": arg.url, "category": arg.category}),
             do.link(Filed, frm="page", to={"$account": "people"}),
             do.link(Company.pages, frm=arg.company, to="page")]


class TagCompany(Tool):
    """Apply a shared label by its canonical name."""
    company = Ref(Company, required=True)
    name = Field(max=100, required=True)
    steps = [do.create(as_="tag", key=keyed(arg.name), body={"kind": "Tag", "name": arg.name}),
             do.link(Filed, frm="tag", to={"$account": "people"}),
             do.link(Company.tags, frm=arg.company, to="tag")]


class AddPersonPage(Tool):
    """Link a verified public web page to this person. Use its canonical HTTPS URL."""
    person = Ref(Person, required=True)
    url = Field(max=500, pattern="^https://[^ ]+$", required=True)
    category = Field(values=["website", "linkedin"], required=True)
    steps = [do.create(as_="page", key=keyed(arg.url), body={"kind": "PublicPage", "url": arg.url, "category": arg.category}),
             do.link(Filed, frm="page", to={"$account": "people"}),
             do.link(Person.pages, frm=arg.person, to="page")]


class TagPerson(Tool):
    """Apply a shared label by its canonical name."""
    person = Ref(Person, required=True)
    name = Field(max=100, required=True)
    steps = [do.create(as_="tag", key=keyed(arg.name), body={"kind": "Tag", "name": arg.name}),
             do.link(Filed, frm="tag", to={"$account": "people"}),
             do.link(Person.tags, frm=arg.person, to="tag")]


class RecordCompanySummary(Tool):
    """Record a sourced summary for this company."""
    company = Ref(Company, required=True)
    text = Field(max=2000, required=True)
    source = Field(max=500, required=True)
    steps = [do.fact(on=arg.company, body={"kind": "summary", "text": arg.text, "source": arg.source})]


class RecordPersonSummary(Tool):
    """Record a sourced summary for this person."""
    person = Ref(Person, required=True)
    text = Field(max=2000, required=True)
    source = Field(max=500, required=True)
    steps = [do.fact(on=arg.person, body={"kind": "summary", "text": arg.text, "source": arg.source})]


class RecordCompanyFunding(Tool):
    """Record a sourced funding for this company."""
    company = Ref(Company, required=True)
    text = Field(max=2000, required=True)
    source = Field(max=500, required=True)
    steps = [do.fact(on=arg.company, body={"kind": "funding", "text": arg.text, "source": arg.source})]


class RecordCompanyJobQuote(Tool):
    """Record a sourced job quote for this company."""
    company = Ref(Company, required=True)
    text = Field(max=2000, required=True)
    source = Field(max=500, required=True)
    steps = [do.fact(on=arg.company, body={"kind": "job_quote", "text": arg.text, "source": arg.source})]
