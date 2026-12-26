"""Wiki · articles, one per subject, linked to each other, citing their sources, in categories, with talk and history.

An Article is about one subject (any record: a company, a person, a call, a doc) or a topic with no record of its own. Its
text is its lead and its Sections: each Section is a record of its own, PartOf its Article (seen by whoever sees the article),
so one section is edited at a time, with expect on the words it had, and its history is its own revisions (read_revision).
Links are data, not text alone: a [[link]] in the text is a LinksTo link to the article it names, so "what links here" is a
walk of the links coming in. A bare [[Title]] (no id yet) is allowed: the Shell draws it as a red link, and its press makes the
article (write_article with that name). The infobox draws the subject's kind and name, linked, and its logo (About, out).
A citation is a Cites link to the source record and a cite fact {n, kind_, source} (and, for a call, where in it): nothing of
what the source says, which a reader reads on the source itself, when they may see it. Categories are records; an article is Within each. Talk is a thread of talk facts on
the article.

An Article is the group's (seen and changed by the group) and is made of Sections edited one at a time. History is the core's
revisions (read_revision): an edited fact says who, why, which section (its id) and the revision it was at, never
the old text."""
from pkg import Package
from .models import article, wiki_question, section, category
from .views import article, section, category, navigation
from .tools import write_article, search_wiki
from .setup import groups

package = Package("Wiki", "0.2.2", uses={"Base": "^1.6.0", "Shell": "^3.0.10"}, audience="everyone")
