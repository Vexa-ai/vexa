from pkg import Field, Tool, arg, do


class SearchWiki(Tool):
    """Find wiki articles (write_article) by words in their titles and text, newest first: before writing one, to extend the
    article a subject has."""
    words = Field(max=200, required=True)
    steps = [do.find(kind="Article", q=arg.words, lim=50)]
