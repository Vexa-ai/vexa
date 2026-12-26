from pkg import Access, Field, Node
from ..setup.access import TheGroup


class GroupNote(Node):
    """What the writer's group learned or decided about a record, kept to that group: its own record About the record, seen and
    changed by the writer's group only. Whoever sees the record but is not in that group (a member of another group in a shared space) never sees
    it: it is filed nowhere and passes nothing (its own kind, never a per-fact flag)."""
    text = Field(max=2000, required=True, note="one plain statement")
    learned_from = Field(max=500, required=True, note="the meeting, email thread or page: its id or link")
    at = Field(max=40, note="when it was said or written, ISO date or time; none: the note's own time")
    sort = Field(max=40, note="what kind of note, for the pages that draw it apart (next_step); none: a plain note")
    call = Field(max=120, note="for a next step: the call's title, as its page shows it")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        written_by = ["NoteForUs", "NextStepForUs", "LearnedAbout"]
