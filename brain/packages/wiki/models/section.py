from base import Named, TheGroup
from pkg import Access, Field


class Section(Named):
    """One section of an article: a heading and its text, in markdown. PartOf its article, so it is seen with it."""
    heading = Field(max=80, required=True)
    text = Field(max=20000, note="markdown; [[Title|id]] links another article, [n] a citation")
    order = Field(integer=True, required=True, note="its place in the article, smallest first")
    depth = Field(integer=True, min=1, note="1 a section (the default), 2 a part of the section before it")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "doc"
