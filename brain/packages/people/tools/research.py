from base import About, Filed
from jobs import MakeAgentJob
from pkg import Field, Ref, Tool, arg, do, keyed
from ..models.company import Company
from ..models.person import Person


class RequestCompanyResearch(Tool):
    """Get or create the caller's research job for this company. Return its id for a connected agent."""
    about = Ref(Company, required=True)
    steps = [do.use(MakeAgentJob, title="Research this company", practice="Company",
                    about=arg.about, handle="job", link=About, key=keyed(arg.about),
                    first="Claim this job with claim_agent_job. For a repeat run after done or failed, use again_agent_job first. "
                          "If already claimed, leave the current run in place. ")]


class SetHeadcount(Tool):
    """Set how many people a Company has: one exact number, so lists sort by it, and a note with what the number leaves out."""
    company = Ref(Company, required=True)
    headcount = Field(integer=True, min=1, max=10000000, required=True, note="one exact number; the low end of a range")
    note = Field(max=200, required=True, note="where it is from, and the range when it is one: More than 100, press, May 2026")
    steps = [do.fact(on=arg.company, body={"kind": "headcount", "count": arg.headcount, "note": arg.note})]


class ResearchCompany(Tool):
    """Record the dated evidence for a company assessment. Geography, industries and leadership are graph relations."""
    company = Ref(Company, required=True)
    not_a_company = Field(max=20, required=True, note="\"\" for a real business; else why it is none: free_mail, government, education, test, person, gone")
    evidence = Field(max=600, required=True, note="one line saying what the source states: \"About page: ovens for small bakeries, in Lyon; LinkedIn: 11-50 employees\"")
    source = Field(max=500, required=True, note="the https address you read (its own site, LinkedIn, Crunchbase, press), or a NamedSource id")
    seen_at = Field(max=40, required=True, note="when you read it, RFC 3339 or ISO date")
    steps = [do.fact(on=arg.company, body={"kind": "assessment", "reason": arg.not_a_company, "date": arg.seen_at, "source": arg.source}),
             do.fact(on=arg.company, body={"kind": "learned", "text": arg.evidence, "learned_from": arg.source, "at": arg.seen_at})]


class SetLeadership(Tool):
    """Connect an existing person to the company they lead. Use their Person record for their name and title."""
    company = Ref(Company, required=True)
    person = Ref(Person, required=True)
    steps = [do.link(Person.employers, frm=arg.person, to=arg.company),
             do.link(Person.leads, frm=arg.person, to=arg.company)]


class ResearchAddPerson(Tool):
    """Research: add a person at a company from a public, professional source (the company site, a filing, LinkedIn, a talk,
    press; never personal social media or home details): their name, title, the source, and whether it is confirmed or
    inferred. Then research_reports_to for who they report to."""
    company = Ref(Company, required=True)
    name = Field(max=80, required=True)
    title = Field(max=120, required=True)
    confidence = Field(values=["confirmed", "inferred"], required=True)
    url = Field(max=500, required=True, note="the public page it came from")
    kind = Field(values=["site", "filing", "linkedin", "talk", "press"], required=True)
    source_title = Field(max=200, required=True, note="the page's title, as it reads")
    seen_at = Field(max=40, required=True, note="when you read it, ISO date")
    opens = True
    steps = [do.create(as_="person", key=keyed(arg.company, arg.name, arg.title), body={"kind": "Person", "name": arg.name, "title": arg.title}),
             do.link(Person.employers, frm="person", to=arg.company),
             do.fact(on="person", body={"kind": "source", "confidence": arg.confidence, "url": arg.url, "kind_": arg.kind, "title": arg.source_title, "seen_at": arg.seen_at}),
             do.link(Filed, frm="person", to={"$account": "people"})]


class ResearchReportsTo(Tool):
    """Research: who a person reports to, another Person at the same company."""
    person = Ref(Person, required=True)
    manager = Ref(Person, required=True)
    steps = [do.link(Person.manager, frm=arg.person, to=arg.manager)]


class AddResearchSource(Tool):
    """Research: one more public, professional source for what we know of a person."""
    person = Ref(Person, required=True)
    url = Field(max=500, required=True)
    kind = Field(values=["site", "filing", "linkedin", "talk", "press"], required=True)
    source_title = Field(max=200, required=True)
    seen_at = Field(max=40, required=True, note="when you read it, ISO date")
    steps = [do.fact(on=arg.person, body={"kind": "source", "url": arg.url, "kind_": arg.kind, "title": arg.source_title, "seen_at": arg.seen_at})]


class FinishResearch(Tool):
    """Research: say a company's research is done for now, with how many public sources it rests on; its page shows
    "n sources · updated <date>" under How this was made."""
    company = Ref(Company, required=True)
    sources = Field(required=True, note="how many sources the people and roles rest on, a whole number")
    steps = [do.fact(on=arg.company, body={"kind": "researched", "sources": arg.sources})]


class AddResearchGap(Tool):
    """Research: something about a company we still need to find out (who signs, who reviews security). The person marks it
    closed on the company page."""
    company = Ref(Company, required=True)
    text = Field(max=300, required=True)
    steps = [do.fact(on=arg.company, body={"kind": "gap", "text": arg.text})]
