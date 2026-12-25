from base import Filed
from pkg import Field, Ref, Tool, arg, do, keyed
from ..models.company import Company


class AddCompany(Tool):
    """Create by name only if domain and aliases do not identify an existing company."""
    name = Field(max=80, required=True)
    opens = True
    steps = [do.create(as_="company", key=keyed(arg.name), body={"kind": "Company", "name": arg.name}),
             do.link(Filed, frm="company", to={"$account": "people"})]


class AddCompanyAt(Tool):
    """Add an organisation by its name and its domain (their email's domain, lowercased: orchard.example, never https:// or
    www.). First find kind Company by that domain (record.domain eq), then by its exact name, then by its aliases: when one is
    there, use it and add nothing. The same domain from you twice is one record: the second call answers the first one's id and
    writes nothing, whatever name it gives. It opens, filed in your own People, as add_company's does."""
    name = Field(max=80, required=True)
    # a bare hostname only: a name with its domain in brackets, or an address, is refused
    domain = Field(max=253, pattern="^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", required=True, note="their email's domain, lowercased, no scheme and no www.: orchard.example")
    opens = True
    steps = [do.create(as_="company", key=keyed(arg.domain), body={"kind": "Company", "name": arg.name, "domain": arg.domain}),
             do.link(Filed, frm="company", to={"$account": "people"})]


class EditCompany(Tool):
    """Correct an organization's name or domain. Classifications and people are linked records."""
    company = Ref(Company, required=True)
    field = Field(values=["name", "domain"], required=True)
    value = Field(max=253, required=True)
    steps = [do.edit(on=arg.company, field=arg.field, value=arg.value)]
