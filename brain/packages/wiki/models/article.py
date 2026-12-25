from base import Named, TheGroup
from pkg import Access, Field


# ── Shape ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
class Article(Named):
    """A wiki article: what the group knows about one subject, its lead first and then its sections."""
    name = Field(max=80, required=True, note="its title: one article a subject")
    lead = Field(max=4000, note="the opening paragraph, in markdown; [[Title|id]] links another article, [n] a citation")
    hatnote = Field(max=300, note="one line over the lead, its words in italics and its link after them: *For our project inside it, see* [[Rockets|id]].")
    infobox = Field(shape={}, note="a few label → value facts shown beside the lead; {}: none")
    start_here = Field(values=["yes", "no"], note="yes (pin_article): the article is under Start here, the first a reader opens; no (unpin_article): taken off")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "doc"
