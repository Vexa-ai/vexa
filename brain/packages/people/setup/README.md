# people/setup

What the install writes for People, and the keys its records are found by.

| File | Declares |
|---|---|
| `groups.py` | PeopleRecords: the Person and Company records their owner filed; DomainWriters: the group that keeps the domain index; NewPeople: each person's own People collection |
| `domains.py` | the collections Companies (the shared Companies the domain index reads), CompanyDomains (the index) and DomainIndex (its published copy); EmailDomainsRecord: the one EmailDomains record |
| `keys.py` | the record keys of the domain index (COMPANY_DOMAIN, DOMAIN_COMPANY), and FREE_MAIL: the free mailbox domains the index tests |
| `research.py` | CompanyResearchPractice and CompanyResearchRecord: the research job's practice and its one record |
