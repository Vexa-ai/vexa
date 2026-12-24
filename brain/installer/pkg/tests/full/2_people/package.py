"""People · people and the companies they work at, each list with columns drawn from links."""
from pkg import Entry, Field, Package, Ref, Tool, View, arg, do, it, ui
from base import Attended, Named, WorksAt


class Person(Named):
    """Someone the group knows."""
    title = Field(max=120)
    email = Field(max=254)
    meetings = Field(integer=True)
    last_met = Field(max=40)

    class Meta:
        title = ["name", "email"]


class Company(Named):
    """A company people work at."""
    domain = Field(max=120)
    size = Field(max=40)


class UserJob(Named):
    """What someone wants to get done."""
    why = Field(max=400)

    class Meta:
        strict = True


class Account(Named):
    """An account someone holds."""
    domain = Field(max=120)
    person = Field(max=40)
    plan = Field(max=40)


class People(Entry):
    label = "People"
    rank = 30
    kind = Person
    icon = "person"
    under = "crm"
    order = "-last_met"
    columns = ["name", "company", "meetings", "last_met"]
    view = {
        "linked": {
            "company": {"link": "WorksAt", "dir": "out", "kind": "Company", "names": 2},
            "last_met": {"link": "Attended", "dir": "out", "kind": "Meeting", "newest": "started_at", "opens": "last_met_call",
                         "says": {"never": "Never met · searched {searched}", "off": "Can’t check: no calls are connected; connect them under Connections",
                                  "cut": "Can’t check: too many calls to read here", "hidden": "Can’t check: some calls are not yours to see",
                                  "unread": "Can’t check: the calls were not read", "unknown": "Can’t check: open the page again"},
                         "searched": [{"name": "calls"}, {"name": "calendar", "provider": "calendar"}]},
        },
        "joined": {"kind": "Account", "by": "person", "match": "id", "columns": [{"key": "account_plan", "label": "Plan", "field": "plan"}]},
    }


class Companies(Entry):
    label = "Companies"
    rank = 40
    kind = Company
    icon = "org"
    under = "crm"
    view = {"joined": {"kind": "Account", "by": "domain", "match": "domain",
                       "columns": [{"key": "company_plan", "label": "Plan", "field": "plan"}]}}


class PersonView(View):
    on = Person
    page = ui.frame(eyebrow=it.title, title=it.name, kids=[ui.kv(rows=[
        {"label": "Email", "value": it.email}, {"label": "Last met", "value": it.last_met, "opens": it.last_met_call}])])


class CompanyView(View):
    on = Company
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "Domain", "value": it.domain}])])


class UserJobView(View):
    on = UserJob
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "Why", "value": it.why}])])


class AccountView(View):
    on = Account
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "Plan", "value": it.plan}])])


class EditPerson(Tool):
    """Set one field of a person."""
    person = Ref(Person, required=True)
    field = Field(values=["name", "title", "email"], required=True)
    value = Field(max=254, required=True)
    steps = [do.edit(on=arg.person, field=arg.field, value=arg.value)]


package = Package("People", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1"},
                  rules=["When you touch a person whose record is unreconciled, move each undeclared field to a declared one."])
