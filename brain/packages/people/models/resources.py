from base import TheGroup
from pkg import Access, Field, Node, Reverse
from .company import Company
from .person import Person


class PublicPage(Node):
    url = Field(max=500, required=True)
    category = Field(values=["website", "linkedin"], required=True)
    organizations = Reverse(Company.pages)
    people = Reverse(Person.pages)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        strict = True
        title = ["url"]


class SoftwareRepository(Node):
    url = Field(max=500, required=True)
    maintainers = Reverse(Company.repositories)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        strict = True
        title = ["url"]


class Tag(Node):
    name = Field(max=100, required=True)
    companies = Reverse(Company.tags)
    people = Reverse(Person.tags)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        strict = True
