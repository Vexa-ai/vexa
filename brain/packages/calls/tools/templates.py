from base import About
from jobs import MakeAgentJob
from pkg import Param, StepTemplate, do
from ..setup.recap_practice import PrepPractice


class PrepJob(StepTemplate):
    """A waiting AgentJob "Prep this call" (role meetings) About a planned call, whose how sends the agent to PrepPractice, then
    says more (what to check first, or nothing). A tool's job is made at handle and linked About it (link)."""
    about = Param()
    more = Param(default="")
    handle = Param(default=None)
    in_ = Param(default=None)
    key = Param(default=None)
    link = Param(default=None)      # a tool's: its link from handle to about (About)
    fields = Param(default=None)    # more of the job's body: {"wanted": <the person's goal for the call>}
    steps = [do.use(MakeAgentJob, title=PrepPractice.job, practice="Meeting", role="meetings", about=about, more=more,
                    handle=handle, link=link, in_=in_, key=key, fields=fields)]


class PrepByHand(StepTemplate):
    """The prep job a tool makes for a Meeting, linked About it: first it stops when a prep is already on its way, or the call is
    already prepped and this is no redo. The goal goes on the job, which is the person's own, never on the Meeting, which a Space
    may show to others."""
    meeting = Param()
    goal = Param()
    steps = [do.use(PrepJob, handle="job", about=meeting, fields={"wanted": goal}, more=(
             " First, if another AgentJob titled Prep this call About the same Meeting was created before this one and is "
             "waiting or claimed, finish_agent_job saying a prep is already on its way, and stop. When the Meeting's prep is "
             "ready, or it already has a Brief linked About it and this is not a redo (its prep_ask has no slash), "
             "finish_agent_job saying it is already prepped, and stop."), link=About)]
