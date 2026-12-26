from base import HeadquarteredIn, HiresUsFor, InIndustry, InSector, Maintains, Publishes, TaggedWith, TheGroup
from pkg import Access, Field, Node, Relation, Reverse
from .geography import Country
from .industries import Industry, Sector
from .needs import UserJob
from .person import Person
from .resources import PublicPage, SoftwareRepository, Tag


class Company(Node):
    """One organization, identified by its domain and known names."""
    name = Field(max=80, required=True)
    domain = Field(max=253)
    aliases = Field(max=200, many=True)

    employees = Reverse(Person.employers)
    leadership = Reverse(Person.leads)
    country = Relation(Country, via=HeadquarteredIn)
    industries = Relation(Industry, via=InIndustry)
    sectors = Relation(Sector, via=InSector)
    needs = Relation(UserJob, via=HiresUsFor)
    pages = Relation(PublicPage, via=Publishes)
    repositories = Relation(SoftwareRepository, via=Maintains)
    tags = Relation(Tag, via=TaggedWith)

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        # never written and not drawn: an older record may hold them and stays valid
        retired_fields = [
            "check", "check_why", "funding", "headcount", "headcount_note", "industry",
            "job", "last_met", "linked_in", "logo", "logo_src", "meetings", "not_a_company",
            "oss_fork", "oss_fork_ahead", "oss_pushed_at", "paid_plan", "paid_status",
            "region", "researched_at", "sector", "signed_up_at", "signed_up_by",
            "site_about", "site_data", "site_status", "site_title", "size_band", "stage",
            "summary", "talks_about", "used_at", "used_by", "website",
        ]
