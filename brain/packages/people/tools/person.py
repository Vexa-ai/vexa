from base import Filed
from pkg import Field, Ref, Tool, arg, do
from ..models.company import Company
from ..models.person import Person


class SetOtherEmails(Tool):
    """Set a Person's other addresses (the whole list), so finding them by any address they write from finds this one record."""
    person = Ref(Person, required=True)
    emails = Field(max=254, many=True, required=True, note="every other address, bare and lowercased; the main one stays in email")
    steps = [do.edit(on=arg.person, set={"other_emails": arg.emails})]


class AddPerson(Tool):
    """Create a new person after checking for an existing contact. Link the employer with set_works_at."""
    name = Field(max=80, required=True)
    opens = True
    steps = [do.create(as_="person", body={"kind": "Person", "name": arg.name}),
             do.link(Filed, frm="person", to={"$account": "people"})]


class EditPerson(Tool):
    """Correct a contact identity or job title."""
    person = Ref(Person, required=True)
    field = Field(values=["name", "title", "email"], required=True,
                  note="the field to change; where they work is set_works_at (a WorksAt link to their Company), never a field")
    value = Field(max=2000, required=True, note="its new value")
    steps = [do.edit(on=arg.person, field=arg.field, value=arg.value)]


class SetWorksAt(Tool):
    """Say where a person works: link them WorksAt their Company (find it, or add_company it, first). The People list's Company,
    their page and a space's card read this link, never a company text."""
    person = Ref(Person, required=True)
    company = Ref(Company, required=True)
    steps = [do.link(Person.employers, frm=arg.person, to=arg.company)]


class SetBadges(Tool):
    """What matters most when talking to a Person, as two to five badges of one to four words, best first, public facts only.
    Start each "power: " (what they decide), "past: ", "topic: " or "care: " (what is unsure). It replaces the whole list."""
    person = Ref(Person, required=True)
    badges = Field(max=40, many=True, required=True, note="power: Decides; past: COO at Example Co; topic: On-prem; care: Title unconfirmed")
    steps = [do.fact(on=arg.person, body={"kind": "badges", "items": arg.badges})]
