from base import TheGroup
from pkg import Access, Field, Node


class CompanyDomain(Node):
    """Which Company a domain names, a free mailbox's domain too: made once a domain, by the first Company that has it."""
    domain = Field(max=200, required=True, note="as the Company gives it")
    company = Field(max=40, required=True, note="the Company's id")

    access = Access(see=TheGroup, change=TheGroup)


class DomainCompany(Node):
    """Which Company a domain names: the domain and the Company's id, nothing else. Copied by People's identity from CompanyDomain."""
    domain = Field(max=200, required=True, note="as the Company gives it")
    company = Field(max=40, required=True, note="the Company's id")

    access = Access(see=TheGroup, change=TheGroup)


class EmailDomains(Node):
    """People's one home for an email's domain: which domains are a personal mailbox (one names no company), and the
    rule that links a Person to a Company by the domain of their email. Seeded once, in PeopleRecords; a later install writes
    both again (owns), so it always says what People's own automations do. An agent reads it with find kind EmailDomains, never
    a copy of the list."""
    free_mail = Field(note="the domains of personal mailboxes: an email at one of these names no company")
    rule = Field(max=1000, note="how a Person is linked to a Company by their email's domain")
    access = Access(see=TheGroup, change=TheGroup)
