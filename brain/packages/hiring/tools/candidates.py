"""Tools for candidates. The stages' moves (screen_them_hiring, invite_hiring, offer_them_hiring, hire_hiring,
decline_hiring) come with them.

Every input is required: send empty text for what is not known.
"""
from base import About
from people import Person
from pkg import Field, Ref, Tool, arg, do, it

from ..models.candidate import Candidate


class AddCandidate(Tool):
    """Add a candidate for a role, as applied. Look for them first with find: a second call makes a second record."""
    name = Field(max=120, required=True)
    role = Field(max=120, required=True)
    source = Field(max=80, required=True, note="empty if not known")
    next_interview_at = Field(max=40, required=True, note="when the next interview is, as an ISO time with its zone; empty if none is planned")
    steps = [do.create(as_="candidate", body={"kind": "Candidate", "name": arg.name, "stage": "applied", "role": arg.role,
                                               "source": arg.source, "next_interview_at": arg.next_interview_at})]


class PlanInterview(Tool):
    """Set when the open candidate's next interview is; empty when none is planned."""
    on = Candidate
    next_interview_at = Field(max=40, required=True, note="an ISO time with its zone, or empty")
    steps = [do.edit(on=it, set={"next_interview_at": arg.next_interview_at})]


class OpenCandidate(Tool):
    """Open a candidate. The tools for the open one are offered next: plan_interview, candidate_person and the stages' moves."""
    opens = True
    candidate = Ref(Candidate, required=True)
    steps = [do.get(id=arg.candidate)]


class CandidatePerson(Tool):
    """Say which person in People the open candidate is. Each call adds the person it names; one linked by mistake stays."""
    on = Candidate
    person = Ref(Person, required=True)
    steps = [do.link(About, frm=it, to=arg.person)]
