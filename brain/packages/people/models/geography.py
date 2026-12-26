from base import TheGroup, Within
from pkg import Access, Field, Node, Relation, Reverse
from .company import Company
from .person import Person


class Region(Node):
    """Geographic grouping of countries."""
    countries = Reverse(Country.region)   # Country is declared below; the installer reads the file whole  # noqa: F821
    name = Field(max=80, required=True)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        strict = True


class Country(Node):
    """One country per ISO 3166-1 alpha-2 code."""
    region = Relation(Region, via=Within)
    companies = Reverse(Company.country)
    people = Reverse(Person.country)
    code = Field(max=2, pattern="^[A-Z]{2}$", required=True)
    name = Field(max=100, required=True)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        strict = True
