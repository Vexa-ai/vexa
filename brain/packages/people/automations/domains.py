from pkg import Automation, change_on, copy, create_on, do, every, record
from ..setup.domains import Companies, CompanyDomains, DomainIndex
from ..setup.keys import COMPANY_DOMAIN, DOMAIN_COMPANY, FREE_MAIL


class CompanyDomainNew(Automation):
    """a Company of the shared Companies is given a domain: the domain names it, unless another already does"""
    scope = Companies
    trigger = change_on(kind="Company", field="domain")
    when = [record.domain != ""]
    steps = [do.create(in_=CompanyDomains, key=COMPANY_DOMAIN(copy(record.domain)), body={"kind": "CompanyDomain", "domain": copy(record.domain), "company": {"copy": "node"}})]
    interval = 86400


class CompanyDomainNewMade(Automation):
    """the same for a Company made with its domain in one write (most are): a change trigger never sees those"""
    scope = Companies
    trigger = create_on(kind="Company")
    when = [record.domain != ""]
    steps = [do.create(in_=CompanyDomains, key=COMPANY_DOMAIN(copy(record.domain)), body={"kind": "CompanyDomain", "domain": copy(record.domain), "company": {"copy": "node"}})]
    interval = 86400


class CompanyDomainEveryHour(Automation):
    """every hour, the next 200 of the shared Companies, wrapping round: the ones filed before install get their CompanyDomain.
    A domain that already names a Company changes nothing"""
    scope = Companies
    trigger = every(3600, for_each={"kind": "Company", "when": {"all": [{"path": "record.domain", "op": "ne", "value": ""}]}})
    steps = [do.create(in_=CompanyDomains, key=COMPANY_DOMAIN(copy(record.domain)), body={"kind": "CompanyDomain", "domain": copy(record.domain), "company": {"copy": "node"}})]


class DomainCompanyNew(Automation):
    """a new CompanyDomain is published to the index: its domain and Company id only"""
    scope = CompanyDomains
    trigger = create_on(kind="CompanyDomain")
    when = [record.domain != "", record.domain not in FREE_MAIL]
    steps = [do.create(in_=DomainIndex, key=DOMAIN_COMPANY(copy(record.domain)), body={"kind": "DomainCompany", "domain": copy(record.domain), "company": copy(record.company)})]
    interval = 86400


class DomainCompanyEveryHour(Automation):
    """every hour, the next 200 CompanyDomains, wrapping round: any the index lacks is published too. A domain already in the
    index changes nothing"""
    scope = CompanyDomains
    trigger = every(3600, for_each={"kind": "CompanyDomain", "when": {"all": [{"path": "record.domain", "op": "ne", "value": ""},
                                                                         {"path": "record.company", "op": "exists"}]}})
    when = [record.domain != "", record.domain not in FREE_MAIL]    # the same check as DomainCompanyNew: never an index row with no Company
    steps = [do.create(in_=DomainIndex, key=DOMAIN_COMPANY(copy(record.domain)), body={"kind": "DomainCompany", "domain": copy(record.domain), "company": copy(record.company)})]
