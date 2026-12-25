from pkg import Param, StepTemplate, do


# ── Step templates: one shape for an agent job, used by any package that uses Jobs ────────────────────────────────────────
class MakeAgentJob(StepTemplate):
    """A waiting AgentJob About a record, for any connected session to claim (role any by default: the MCP inbox, no runner per role), whose
    how sends the agent to the job's practice (the JobPractice whose job is its title, or job), then says more when more is given.
    In a Tool's steps it is made at a handle and linked About the record: do.use(MakeAgentJob, title="Recap this call",
    about=arg.meeting, practice="Meeting", handle="job", link=About); later steps name the job by its handle. A record the same
    tool made has no id a body can hold: link_to names it by its handle and about is left out. In an Automation's
    steps it is a keyed create in a collection or an account (in_, key), with no handle and no link here (both left out): the
    automation links it itself, src and dst, when it links it.

    It is never Filed in Job records: a package's Collection is seeded with no reader but its installer, so that link would be
    refused to every other caller. The job is the caller's own, as its creator."""
    title = Param()          # what to do, in one line: also the job of the JobPractice it follows, unless job names another
    practice = Param()       # the kind of the record it is About, as the practice's how names it: Meeting
    job = Param(default=title)    # the job of the JobPractice it follows, when it is not the title: Follow a live call
    by = Param(default="job")     # the JobPractice field job is matched on: job, or intent (a page ref's job: job="this Job's intent")
    more = Param(default="")      # more how after the practice sentence, starting with a space: " Finish this Job when …"
    first = Param(default="")     # how before the practice sentence, ending with a space: a page ref's job says to claim it first
    about = Param(default=None)   # the record it is About, in its body and its About link; left out: neither (a keyed job linked by its automation)
    role = Param(default="any")   # who claims it: any connected session (the MCP inbox); a package that still names a role passes it
    handle = Param(default=None, tool=True)  # a tool's (a Tool must give it): the name later steps call it by (job); left out: no as (an automation's keyed create)
    in_ = Param(default=None)     # an automation's: the collection or account it is filed in
    key = Param(default=None)     # an automation's: its record key, so the same thing twice is one job; a tool's: keyed(arg.x, ...), one job per those inputs
    fields = Param(default=None)  # more of its body, a dict spread before its how: {"vexa_id": copy(record.vexa_id)}
    link = Param(default=None, tool=True)    # a tool's (a Tool must give it): its link from the handle to about (About); left out: no link here
    link_to = Param(default=about)  # what link points at, when not about: a record the same tool made, by its handle
    steps = [do.create(as_=handle, in_=in_, key=key,
                       body={"kind": "AgentJob", "title": title, "role": role, "stage": "waiting", "about": about, **fields,
                             "how": f"{first}Follow your practice: find kind JobPractice whose {by} is {job} and read it with job_rules; do what its base says, and its rules in use, which win over the base where they disagree, for the {practice} this Job is About.{more}"}),
             do.link(link, frm=handle, to=link_to)]
