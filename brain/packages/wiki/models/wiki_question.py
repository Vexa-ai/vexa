from base import Named, TheGroup
from pkg import Access, Field


class WikiQuestion(Named):
    """A question a call raised that no article answers yet: its words, About the call it was asked
    in (a link only those who may see that call see); answered once an article answers it (About that article too)."""
    name = Field(max=80, required=True, note="the question, in a short sentence")
    came_from = Field(max=200, note="not written by the package's tools: the record it is About says where it was raised")
    state = Field(values=["open", "answered"], required=True)

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "question"
