from base import Filed
from pkg import Field, Ref, Tool, arg, do, keyed
from ..models.company import Company
from ..models.geography import Country, Region
from ..models.industries import Industry, Sector
from ..models.person import Person


class AddRegion(Tool):
    """Find a region by its canonical name first. Create it only if absent."""
    name = Field(max=80, required=True)
    steps = [do.create(as_="region", key=keyed(arg.name), body={"kind": "Region", "name": arg.name}),
             do.link(Filed, frm="region", to={"$account": "people"})]


class AddCountry(Tool):
    """Create a country once by ISO alpha-2 code. Reuse an existing Country with this code."""
    code = Field(max=2, pattern="^[A-Z]{2}$", required=True)
    name = Field(max=100, required=True)
    steps = [do.create(as_="country", key=keyed(arg.code), body={"kind": "Country", "name": arg.name, "code": arg.code}),
             do.link(Filed, frm="country", to={"$account": "people"})]


class SetCountryRegion(Tool):
    """Classify a country within its region."""
    country = Ref(Country, required=True)
    region = Ref(Region, required=True)
    steps = [do.link(Country.region, frm=arg.country, to=arg.region)]


class SetCompanyCountry(Tool):
    """Link the company to the country of its headquarters."""
    company = Ref(Company, required=True)
    country = Ref(Country, required=True)
    steps = [do.link(Company.country, frm=arg.company, to=arg.country)]


class AddSector(Tool):
    """Find an existing sector by name first. Create one only if absent."""
    name = Field(max=80, required=True)
    steps = [do.create(as_="sector", key=keyed(arg.name), body={"kind": "Sector", "name": arg.name}),
             do.link(Filed, frm="sector", to={"$account": "people"})]


class AddIndustry(Tool):
    """Find an existing industry by name first. Create one only if absent."""
    name = Field(max=200, required=True)
    steps = [do.create(as_="industry", key=keyed(arg.name), body={"kind": "Industry", "name": arg.name}),
             do.link(Filed, frm="industry", to={"$account": "people"})]


class SetIndustrySector(Tool):
    """Classify an industry within its sector."""
    industry = Ref(Industry, required=True)
    sector = Ref(Sector, required=True)
    steps = [do.link(Industry.sector, frm=arg.industry, to=arg.sector)]


class SetCompanySector(Tool):
    """Link an organization directly to a known sector, even when its industry is unknown."""
    company = Ref(Company, required=True)
    sector = Ref(Sector, required=True)
    steps = [do.link(Company.sectors, frm=arg.company, to=arg.sector)]


class SetPersonCountry(Tool):
    """Link a person to their verified country of residence."""
    person = Ref(Person, required=True)
    country = Ref(Country, required=True)
    steps = [do.link(Person.country, frm=arg.person, to=arg.country)]


class SetCompanyIndustry(Tool):
    """Link a company to one of its industries."""
    company = Ref(Company, required=True)
    industry = Ref(Industry, required=True)
    steps = [do.link(Company.industries, frm=arg.company, to=arg.industry)]
