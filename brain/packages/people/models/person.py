from base import BasedIn, Leads, Publishes, ReportsTo, TaggedWith, TheGroup, WorksAt
from pkg import Access, Field, Node, Relation, Reverse
from .geography import Country
from .resources import PublicPage, Tag


class Person(Node):
    """One person with their contact addresses and known speaker labels."""
    name = Field(max=80, required=True)
    title = Field(max=120)
    email = Field(max=254)
    other_emails = Field(max=254, many=True)
    speaker_names = Field(max=120, many=True)

    employers = Relation("Company", via=WorksAt)
    leads = Relation("Company", via=Leads)
    manager = Relation("Person", via=ReportsTo)
    reports = Reverse(Person.manager)   # Person is the class being declared; the installer reads the file whole  # noqa: F821
    country = Relation(Country, via=BasedIn)
    pages = Relation(PublicPage, via=Publishes)
    tags = Relation(Tag, via=TaggedWith)

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        # never written and not drawn: an older record may hold them and stays valid
        retired_fields = [
            "badges", "check", "check_why", "company", "confidence", "deal_role",
            "deal_role_why", "domain", "last_met", "linked_in", "location", "meetings",
            "photo", "photo_src", "reports_to", "summary", "talks_about",
        ]
