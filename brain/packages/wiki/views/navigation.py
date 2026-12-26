from pkg import Entry
from ..models.article import Article


# ── Entries ────────────────────────────────────────────────────────────────────────────────────────────────────────────
class WikiEntry(Entry):
    under = "wiki"   # the Shell's section it folds under
    label = "Wiki"
    kind = Article
    rank = 51
    icon = "doc"
    order = "name"   # a head time (at) is no opening order for a list; Edited sorts it newest first with a press
    columns = ["name", "links", "at"]
    # each article with its lead under it, the articles that link to it (LinksTo in, each a link), and when it was last edited
    view = {"sub": ["lead"], "headers": {"name": "Article", "links": "Linked from", "at": "Edited"}, "empty": "No articles yet. Ask your agent to write one about any record.",
            "about": "What your agent knows: articles it writes from your calls, docs and notes, each claim cited and linked to the others.",
            "linked": {"links": {"link": 165, "dir": "in", "kind": "Article", "names": "name"}},   # LinksTo (165), in: the articles whose text links here
            # the home: what the agent knows, counted as the person sees it; Start here (pin_article); what changed lately; the open
            # questions calls raised. The list: Show all
            "home": [
                {"type": "head", "title": "What Vexa knows", "ref": "Articles your agent writes from your calls, docs and notes, each claim cited and linked to the others.",
                 "counts": [{"label": "Articles", "kind": "Article"}]},
                {"type": "cards", "kind": "Article", "title": "Start here", "lim": 6, "where": {"all": [{"path": "record.start_here", "op": "eq", "value": "yes"}]}},
                {"type": "recent", "kind": "Article", "title": "Changed lately", "lim": 8},
                {"type": "rows", "kind": "WikiQuestion", "title": "Open questions", "lim": 8, "where": {"all": [{"path": "record.state", "op": "eq", "value": "open"}]}},
            ]}
