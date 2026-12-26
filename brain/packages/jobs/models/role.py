from base import TheGroup
from pkg import Access, Field, Node


class Role(Node):
    """One role an agent session can take: which jobs it works and what it needs. The person copies
    the ref on its page (@vexa/<this record's id>/watch) into any agent with the brain's MCP: the session claims the role's watch job
    and works its waiting jobs one after another (practices/work-the-queue.md). Data only: a package that files jobs for a role seeds
    the role itself. Who works now is the watch job's own beat, never a field here."""
    key = Field(max=40, required=True, note="the role as its jobs name it: meetings")
    name = Field(max=80, required=True, note="Meetings agent")
    about = Field(max=600, note="what this role does, in a line or two")
    consumes = Field(max=40, many=True, required=True, note="the AgentJob roles it works: meetings; only these. * = every role no other Role names")
    needs = Field(max=200, note="what the session must have: the brain's tools; a web browser")
    audience = Field(max=200, note="who may paste its ref: anyone in the group")
    bootstrap = Field(max=600, note="what the session reads first, before its first job")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "task"
        title = ["name"]
