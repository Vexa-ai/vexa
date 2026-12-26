from pkg import Field, NodeFact


class Learned(NodeFact):
    """Something learned about a record, as one plain statement: where it was learned (the meeting, the email thread, the
    page) and when. What a group knows about a person or a company is these facts, never a field: two sources saying one
    thing are two facts, each with its own."""
    text = Field(max=2000, required=True)
    learned_from = Field(max=500, required=True, note="the meeting, email thread or page it came from: its id or link")
    at = Field(max=40, required=True, note="when it was said or written, ISO date or time")


class Merged(NodeFact):
    """A record merged into another: the record that supersedes it."""
    into = Field(max=40, required=True, note="the id of the record it was merged into")


class Substrate(NodeFact):
    """A record that does not fit its Type, or whose kind no Type declares: read-only and never drawn. It moves one stage
    per install: substrate; elaborated once a live record supersedes it (Rebuild); marked for deletion once nothing else
    links to it. Erasing it is the owner's."""
    stage = Field(values=["substrate", "elaborated", "marked for deletion"], required=True)
    why = Field(many=True, max=300, note="why it is at this stage: what does not fit, what superseded it")

    class Meta:
        written_by = "install"
