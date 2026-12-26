from base import TheGroup, Within
from pkg import Access, Field, Node, Relation, Reverse
from .company import Company


class Sector(Node):
    """Broad economic classification shared by industries."""
    industries = Reverse(Industry.sector)   # Industry is declared below; the installer reads the file whole  # noqa: F821
    companies = Reverse(Company.sectors)
    name = Field(max=80, required=True)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        strict = True


class Industry(Node):
    """A distinct industry, classified within a sector."""
    sector = Relation(Sector, via=Within)
    companies = Reverse(Company.industries)
    name = Field(max=200, required=True)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        strict = True
