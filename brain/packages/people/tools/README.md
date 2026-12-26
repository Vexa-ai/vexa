# people/tools

The tools an agent uses on people and organisations, by class name; an agent calls each in snake case (AddPerson is
`add_person`).

| File | Declares |
|---|---|
| `person.py` | AddPerson, EditPerson, SetOtherEmails, SetWorksAt, SetBadges |
| `company.py` | AddCompany, AddCompanyAt, EditCompany |
| `resources.py` | summaries and pages: RecordPersonSummary, RecordCompanySummary, RecordCompanyFunding, RecordCompanyJobQuote, AddPersonPage, AddCompanyPage, TagPerson, TagCompany |
| `classifications.py` | where and what: AddRegion, AddCountry, SetCountryRegion, SetCompanyCountry, SetPersonCountry, AddSector, AddIndustry, SetIndustrySector, SetCompanySector, SetCompanyIndustry |
| `research.py` | researching a company: RequestCompanyResearch, ResearchCompany, SetHeadcount, SetLeadership, ResearchAddPerson, ResearchReportsTo, AddResearchSource, AddResearchGap, FinishResearch |
| `sources.py` | AddPublicSource, AddPrivateSource, and NoteAbout: a note kept to the group |
| `pictures.py` | KeepPicture, SetPhoto, ClearPhoto, SetLogo, ClearLogo |
| `needs.py` | AddUserJob, SetUserJob, ClearUserJob |
