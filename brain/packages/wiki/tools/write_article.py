from base import About, Cites, Filed, LinksTo, PartOf, Within
from pkg import Field, Node, Ref, Tool, arg, do, field
from ..models.article import Article
from ..models.category import Category
from ..models.section import Section
from ..models.wiki_question import WikiQuestion


# ── Tools: what an agent does; each reads or writes, never both ────────────────────────────────────────────────────────
class WriteArticle(Tool):
    """Start a wiki article: title and lead (markdown). search_wiki first: one a subject. Everyone let into the one wiki reads and
    edits it: never words from a record only you can read. Refused at link: closed to you until the operator allows it; tell
    the person. Then about_record, add_section. It opens."""
    name = Field(max=80, required=True, note="the title")
    lead = Field(max=4000, required=True, note="the opening paragraph, in markdown")
    request = Field(max=300, required=True, note="the person's request you act on, in their words")
    opens = True
    steps = [do.create(as_="a", body={"kind": "Article", "name": arg.name, "lead": arg.lead}),
             do.link(Filed, frm="a", to="@seed:collection:wiki/wiki-records"),
             do.fact(on="a", body={"kind": "edited", "why": arg.request, "section": "", "heading": ""})]   # "": the whole article, new (no rev before it)


class AboutRecord(Tool):
    """Say which record an article is about (a company, a person, a call, a doc): its page then lists the article."""
    article = Ref(Article, required=True)
    record = Ref(Node, required=True, note="the subject's record")
    steps = [do.link(About, frm=arg.article, to=arg.record)]


class AddSection(Tool):
    """Add a section: heading, markdown text, order, depth. The group sees it: only what the group may see, never words from a record
    only you can read. [[Title|id]] links an article (then link_article), [n] cites (then cite)."""
    article = Ref(Article, required=True)
    heading = Field(max=80, required=True)
    text = Field(max=20000, required=True)
    order = Field(integer=True, required=True, note="its place: 10, 20, 30, so one fits between later")
    depth = Field(integer=True, min=1, required=True, note="1 a section; 2 a part of the section before it")
    steps = [do.create(as_="s", body={"kind": "Section", "name": arg.heading, "heading": arg.heading, "text": arg.text, "order": arg.order, "depth": arg.depth}),
             do.link(PartOf, frm="s", to=arg.article)]


class EditSection(Tool):
    """Rewrite one section's text. old: its text now, word for word (refused if it changed meanwhile). why: what changed. Only
    what the group may see: never words from a record only you can read."""
    article = Ref(Article, required=True, note="the article it is part of: its History lists the edit")
    section = Ref(Section, required=True)
    text = Field(max=20000, required=True)
    old = Field(max=20000, required=True, note="the text as it is now, word for word")
    why = Field(max=300, required=True)
    steps = [do.edit(on=arg.section, set={"text": arg.text}, expect={"text": arg.old}),
             do.fact(on=arg.article, body={"kind": "edited", "why": arg.why, "section": arg.section, "rev": arg.rev})]   # the section by its id, never a copy of its heading; before: read_revision at rev, after: rev + 1


class ReplaceInSection(Tool):
    """Change one passage of a section, as an editor does: old_text must occur exactly once in its text now (refused otherwise),
    and becomes new_text; the rest stays as it is. why: what changed. Only what the group may see: never words from a record only
    you can read."""
    article = Ref(Article, required=True, note="the article it is part of: its History lists the edit")
    section = Ref(Section, required=True)
    old_text = Field(max=4000, required=True, note="a passage of its text now, word for word, found exactly once")
    new_text = Field(max=8000, required=True, note="what it becomes")
    why = Field(max=300, required=True)
    steps = [do.edit(on=arg.section,
                     check={"op": "eq", "args": [{"op": "len", "args": [{"op": "split", "args": [field("text"), arg.old_text]}]}, 2]},
                     say="old_text must occur exactly once in the section's text",
                     set={"text": {"op": "replace", "args": [field("text"), arg.old_text, arg.new_text]}}),
             do.fact(on=arg.article, body={"kind": "edited", "why": arg.why, "section": arg.section, "rev": arg.rev})]


class EditLead(Tool):
    """Rewrite an article's lead. old is the lead as it is now, word for word; why: what changed, in a line.
    Only what the group may see: never words from a record only you can read."""
    article = Ref(Article, required=True)
    lead = Field(max=4000, required=True)
    old = Field(max=4000, required=True, note="the lead as it is now, word for word")
    why = Field(max=300, required=True)
    steps = [do.edit(on=arg.article, set={"lead": arg.lead}, expect={"lead": arg.old}),
             do.fact(on=arg.article, body={"kind": "edited", "why": arg.why, "section": "lead", "heading": "Lead", "rev": arg.rev})]


class SetHatnote(Tool):
    """Set the line over an article's lead that points elsewhere, its words in italics, the link after: *For our project
    inside it, see* [[Rockets|id]]. "" takes it away. why: in a line. Only what the group may see: never words
    from a record only you can read."""
    article = Ref(Article, required=True)
    hatnote = Field(max=300, required=True)
    why = Field(max=300, required=True)
    steps = [do.edit(on=arg.article, set={"hatnote": arg.hatnote}),
             do.fact(on=arg.article, body={"kind": "edited", "why": arg.why, "section": "hatnote", "heading": "Hatnote", "rev": arg.rev})]


class LinkArticle(Tool):
    """Record a [[link]] from one article to another, so the other's "what links here" lists it. Find the target with
    search_wiki; write it in the text as [[its title|its id]]."""
    article = Ref(Article, required=True, note="the article whose text holds the link")
    to = Ref(Article, required=True, note="the article it links to")
    steps = [do.link(LinksTo, frm=arg.article, to=arg.to)]


class Cite(Tool):
    """The source behind an article's [n]: its record. The article keeps the number and the record's id, never its title or words: a
    reader sees those on the source itself, when they may see it. For a call, where in it ("" otherwise)."""
    article = Ref(Article, required=True)
    n = Field(integer=True, required=True, note="the number in the text, 1 for [1]")
    kind_ = Field(values=["call", "doc", "email", "fact", "site", "record"], required=True, note="what the source is")
    source = Ref(Node, required=True, note="the source's record")
    said_at = Field(max=8, required=True, note="for a call, where in it: m:ss or h:mm:ss; otherwise \"\"")
    steps = [do.fact(on=arg.article, body={"kind": "cite", "n": arg.n, "kind_": arg.kind_, "source": arg.source, "said_at": arg.said_at}),
             do.link(Cites, frm=arg.article, to=arg.source)]


class MakeCategory(Tool):
    """Make a category: its name and a line about it. Run search_wiki first; one category a name. Everyone let into the one wiki
    reads and edits it. Refused at link: closed to you until the operator allows it. It opens."""
    name = Field(max=80, required=True)
    about = Field(max=400, required=True)
    opens = True
    steps = [do.create(as_="c", body={"kind": "Category", "name": arg.name, "about": arg.about}),
             do.link(Filed, frm="c", to="@seed:collection:wiki/wiki-records")]


class PinArticle(Tool):
    """Put an article under Start here: one of the few a reader should open first (the plan, how we work). Only when the person
    asks for it."""
    article = Ref(Article, required=True)
    steps = [do.edit(on=arg.article, set={"start_here": "yes"})]


class UnpinArticle(Tool):
    """Take an article off Start here; the article itself stays. Only when the person asks for it."""
    article = Ref(Article, required=True)
    steps = [do.edit(on=arg.article, set={"start_here": "no"})]


class AskWiki(Tool):
    """File a question no article answers yet (search_wiki first), in words of its own: everyone let into the wiki reads it, never
    words from a record only you can read. The record it was raised in is linked, for those who may see it. Refused at link:
    closed to you until the operator allows it."""
    question = Field(max=80, required=True, note="the question, in a short general sentence: what is asked, never who asked or where")
    record = Ref(Node, required=True, note="the call, email or note it was raised in")
    steps = [do.create(as_="q", body={"kind": "WikiQuestion", "name": arg.question, "state": "open"}),
             do.link(Filed, frm="q", to="@seed:collection:wiki/wiki-records"),
             do.link(About, frm="q", to=arg.record)]


class AnswerQuestion(Tool):
    """Mark an open question answered by an article (write_article first when none does)."""
    question = Ref(WikiQuestion, required=True)
    article = Ref(Article, required=True)
    steps = [do.edit(on=arg.question, set={"state": "answered"}),
             do.link(About, frm=arg.question, to=arg.article)]


class AddCategory(Tool):
    """Put an article in a category."""
    article = Ref(Article, required=True)
    category = Ref(Category, required=True)
    steps = [do.link(Within, frm=arg.article, to=arg.category)]


class TalkAbout(Tool):
    """Say something on an article's talk thread: a question about it, a disagreement, a source to check. topic: a new
    thread's title; reply_to: the talk line it answers (then topic is ""). Whoever sees the wiki reads it: never words from a
    record only you can read."""
    article = Ref(Article, required=True)
    text = Field(max=2000, required=True)
    topic = Field(max=120, required=True, note="a new thread's title, or \"\" for a reply")
    reply_to = Field(max=40, required=True, note="the fact id of the talk line it answers, or \"\"")
    steps = [do.fact(on=arg.article, body={"kind": "talk", "text": arg.text, "topic": arg.topic, "reply_to": arg.reply_to})]
