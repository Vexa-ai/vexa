from base import TheGroup
from pkg import Access, Field, Node


class JobPractice(Node):
    """How one kind of agent job is done:
    the package's default (base) and the person's rules (JobRule records About it). Every run of the job reads it first
    (job_rules) and its rules win over the job's own how. One per job kind for the group; space is for a later per-space
    practice, empty for the group's. Everyone reads it as its package ships it; a rule is the record of the person who made it."""
    job = Field(max=200, required=True, note="the job's title, exactly as its AgentJobs carry it: Recap this call")
    role = Field(max=40, note="the role that takes it: meetings")
    base = Field(max=20000, required=True, note="Vexa's default: the package's own instructions")
    version = Field(max=20, required=True, note="the version of base: v1, then one more with every new default; a person's rules do not count")
    last_change = Field(max=400, note="the last change, in a line")
    space = Field(max=40, note="empty: the group's practice; a Space's id: that space's own (later)")
    intent = Field(values=["update", "view", "write", "space", "copy", "listen", "new", "watch"], note="the page ref intent that files this job (use_ref); empty: none")
    record_kind = Field(max=40, note="the kind of record this intent's practice is for, when its own package does it its way: Meeting (Calls' \"Update this call\"); empty: any kind, the fallback")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "task"
        # only a package's install makes one (a Seeded record); of the calls, only this one edits one: the core refuses any other
        # write to a JobPractice, a generic batch included
        written_by = ["SetBase"]
