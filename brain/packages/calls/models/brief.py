from base import TheGroup
from pkg import Access, Field, Node


class Brief(Node):
    """A planned call's brief: the goal, its agenda, what to watch out for and the questions to ask. Its own record: About its
    Meeting and filed nowhere, so it is the person's who wrote it, and whoever sees the call in a shared space never sees the brief."""
    goal = Field(max=400, note="what the person wants from the call, in their words; one that was guessed says so")
    agenda = Field(max=200, many=True, note="the agenda, a line each, in order")
    watch_out = Field(max=400, many=True, note="what to watch out for, each with where it was learned")
    questions = Field(max=200, many=True, note="the questions to ask")
    # who it is with: write_brief and edit_brief always ask for these
    company = Field(max=120, note="the company the call is with, by name")
    job = Field(max=400, note="the job they hire us for, or would")
    industry = Field(max=200)
    headcount = Field(integer=True, min=0, note="how many people; 0: not found")
    headcount_note = Field(max=200)
    funding = Field(max=300)
    leadership = Field(max=200, many=True, note="who runs it, each \"Name — role (source)\", the role in 5 words or fewer")
    people = Field(max=400, many=True, note="who is coming from their side, each \"Name — title, and who they are in a line\"")
    meeting = Field(max=40, note="the id of its Meeting")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "task"
        strict = True
