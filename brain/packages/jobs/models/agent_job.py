from base import TheGroup
from pkg import Access, Field, Node
from .flows import agent_job


class AgentJob(Node):
    """Work a package asks an agent to do, About one record: which role takes it and what to do. Any agent of the group whose
    roles hold its role, or any, may claim it; the first claim wins, as the core checks the rev and that it is still waiting. Who took it and when is its
    History."""
    flow = agent_job
    title = Field(max=200, required=True, note="what to do, in one line")
    role = Field(max=40, required=True, note="the role that takes it: support, sales, any")
    executor = Field(max=40, note="requested executor for this revision")
    dispatch = Field(max=2000, note="browser-approved MCP handoff and model selection")
    submission = Field(max=100, note="browser submission proof")
    request = Field(max=64, note="stable submission id")
    findings = Field(max=12000, note="cited research for the linked page")
    how = Field(max=20000, required=True, note="the instructions the agent follows")
    wanted = Field(max=400, note="what the person who asked wants from it, in their words: a prep's goal for the call; on the job, so only those who see the job read it")
    about = Field(max=80, note="the id of the record it is about (or, from use_list_ref, a list's read name: meetings); an Automation sets it, since it cannot link to what it just made")
    about_row = Field(max=40, note="a calendar job: the event row whose Meeting it is about (cal_meeting:<about_row> in about_space), when about cannot be set; a calendar package writes it")
    about_space = Field(max=40, note="the key space of about_row's Meeting: the calendar package's group id")
    needs = Field(max=200, note="what it waits for, said on the job: empty is \"any open Claude session connected to the brain\"; a web job: \"a session with web tools\"")
    due_at = Field(max=40, note="a job tied to a time (auto-prep: the call's start): the runner takes it only within the lead before it, reading the time again from the record it is about")
    next = Field(max=400, note="what comes next, or what was done")
    practice_version = Field(max=20, note="the version of its job's practice this run followed (followed)")
    followed = Field(max=400, many=True, note="a line per rule of the practice: ✓ or missed, the rule, a note (followed)")
    receipt = Field(max=120, note="v5 · 4 of 4 rules followed (followed)")
    ref = Field(max=120, note="the page ref it was filed from (use_ref, use_list_ref): @vexa/<about>/<intent>")
    intent = Field(values=["update", "view", "write", "space", "copy", "listen", "new", "watch"], note="the page ref's intent (use_ref, use_list_ref): its practice is the JobPractice of this intent")
    beat = Field(max=40, note="the last time the agent working it said it is still at it (job_beat), RFC 3339 UTC by the server's clock; a claimed job whose beat is older than 90 s has stopped")
    said = Field(max=200, note="what the agent working it is doing now, in one short line, from its last job_beat")
    summary = Field(max=400, note="what the run changed, in one line: 2 statements changed, 1 still stale (followed, at the end)")
    cursor = Field(max=80, note="a watch job's place in what it watches: the time of the last item handled (RFC 3339) and its id, \"<time> <id>\"; a new claimer reads on from it (job_cursor)")
    consumer_kind = Field(values=["session", "runner", "claude-runner"], note="what took the job: a person's open agent session, Jobs' runner, or a hosted runner, as it said itself (took_job); for display, never for access. Who claimed it is the claim's own moved fact")
    consumer_ref = Field(max=120, note="the id of that session or run, as it said itself (took_job)")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "task"
