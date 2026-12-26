from base import TheGroup
from pkg import Access, Field, Node


class CompanyResearch(Node):
    """People's one home for how a Company is researched: the text every "Research this company" job follows. Seeded once
    in PeopleRecords and written again by each install (owns), so it always says what this package means; read with find kind
    CompanyResearch, never a copy."""
    text = Field(max=8000, note="the practice, step by step")
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        title = ["text"]
