from base import About
from pkg import Field, Ref, Tool, arg, do
from ..models.agent_job import AgentJob
from ..models.job_practice import JobPractice


class Followed(Tool):
    """At the end of a job, before finish_agent_job: the practice version it followed and, per rule in use, whether it was
    followed. The practice's page lists the run with it ("v5 · 4 of 4 rules followed")."""
    job = Ref(AgentJob, required=True, note="this AgentJob")
    practice = Ref(JobPractice, required=True)
    version = Field(max=20, required=True, note="the practice's version you read at the start")
    rules = Field(max=400, many=True, required=True, note="a line per rule in use: ✓ or missed, the rule's text, a short note")
    receipt = Field(max=120, required=True, note="the version and the count: v5 · 4 of 4 rules followed")
    summary = Field(max=400, required=True, note="what the run changed, in one line: 2 statements changed, 1 still stale")
    steps = [do.edit(on=arg.job, set={"practice_version": arg.version, "followed": arg.rules, "receipt": arg.receipt, "summary": arg.summary}),
             do.link(About, frm=arg.job, to=arg.practice)]
