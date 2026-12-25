from base import About, Attended, Filed, GroupNote, Owes
from pkg import Entry, View, at, each, facts, it, links, ui, view
from ..models.company import Company
from ..models.notes import AccountNote, PrivateNote
from ..models.person import Person


class PersonView(View):
    on = Person
    description = each(facts(it, "summary"), text=str(at.body.text))
    portraits = each(facts(it, "photo", "photo_removed"), url=str(at.body.url))
    residences = each(links(it, Person.country), key=str(at.id), name=str(at.body.name))
    profiles = each(links(it, Person.pages), where=at.body.category == "linkedin", url=str(at.body.url))
    evidence = each(facts(it, "source"), confidence=str(at.body.confidence))
    managers = each(links(it, Person.manager), key=str(at.id), name=str(at.body.name))
    reports = each(links(it, Person.reports), key=str(at.id), name=str(at.body.name), to=str(at.id))
    to_check = each(facts(it, "to_check"), at=str(at.at), why=str(at.body.why), call=str(at.body.meeting))   # the newest first: when a recap marked it to check, why, from which call
    orgs = each(links(it, Person.employers), key=str(at.id), name=str(at.body.name), sub=str(at.body.domain))
    # the calls they were in or are invited to, by the link alone: People names no Type below it
    calls = each(links(it, Attended, dir="out"), key=str(at.id), to=str(at.id), name=str(at.body.title), sub=str(at.body.started_at))
    # what they owe: the action points a package above links to them, each with its stage and moment
    owes = each(links(it, Owes, dir="in"), key=str(at.id), name=str(at.body.title), kind=str(at.body.kind), stage=str(at.body.stage),
                at=str(at.body.said_at), src=str(at.body.meeting))
    # our next step is the group's own note, Base's GroupNote (next_step_for_us, sort next_step); an AccountNote or a fact that
    # holds one is read too
    next_step = each(links(it, About, dir="in", kind=GroupNote), where=at.body.sort == "next_step", order_by=at.body.at, desc=True, lim=1, text=str(at.body.text), source=str(at.body.call))
    next_step_acct = each(links(it, About, dir="in", kind=AccountNote), where=at.body.sort == "next_step", text=str(at.body.text), source=str(at.body.call))
    next_step_before = each(facts(it, "next_step"), text=str(at.body.text), source=str(at.body.call))
    told = each(facts(it, "told"), text=str(at.body.text),   # on their own page: no chip of their own name on each
                source=str(at.body.call), act=str(at.body.signal),
                src=str(at.body.meeting), at=str(at.body.said_at), topic=str(at.body.topic))   # many calls: no second to sort by; the call under each card
    # the calls they were in: a met fact each (a package above writes it; People cannot name the Meeting Type below it)
    met = each(facts(it, "met"), key=str(at.body.meeting), name=str(at.body.call), sub=str(at.body.at))
    timeline = each(facts(it, "timeline", "routine_update", "event_log", "email"), who=str(at.body.at), text=str(at.body.text))   # a row with no date of its own is a raw import, kept for agents, never drawn
    learned = each(facts(it, "learned"), who=str(at.body.at), text=str(at.body.text), source=str(at.body.learned_from))
    # each note says who wrote it, when, and the collections it is kept in, as on a company's page
    group_notes = each(links(it, About, dir="in", kind=GroupNote), where=at.body.sort != "next_step", order_by=at.body.at, desc=True, who=str(at.by), at=str(at.at), text=str(at.body.text), source=str(at.body.learned_from),
                       kept=each(links(at, Filed, dir="out", kind="Collection"), where=at.body.name != "People", key=str(at.id), name=str(at.body.name)))   # Base's GroupNote (note_for_us)
    team_notes = each(links(it, About, dir="in", kind=AccountNote), where=at.body.sort != "next_step", who=str(at.by), at=str(at.at), text=str(at.body.text), source=str(at.body.learned_from),
                       kept=each(links(at, Filed, dir="out", kind="Collection"), where=at.body.name != "People", key=str(at.id), name=str(at.body.name)))
    # note and profile facts are raw imports (whole markdown files, front matter): kept for agents, never drawn
    open_items = each(facts(it, "question", "correction"), who=str(at.body.kind), text=str(at.body.text))
    my_notes = each(links(it, About, dir="in", kind=PrivateNote), who=str(at.body.at), text=str(at.body.text))
    source_list = each(facts(it, "source"), name=str(at.body.title))
    sources = each(facts(it, "source"), who=str(at.body.seen_at), act=str(at.body.kind_), text=str(at.body.title), source=str(at.body.url))
    owes_open = each(links(it, Owes, dir="in"), where=at.body.stage == "todo", key=str(at.id), name=str(at.body.title))   # Owes us: its count, the actions they owe still to do
    wiki = each(links(it, About, dir="in"), where=at.body.kind == "Article", key=str(at.id), to=str(at.id), name=str(at.body.name))   # Wiki: the Articles about them (People names no Type above it)
    # Linked from: the records About them but the kinds the page draws elsewhere or never draws (notes:
    # the reader's own private note, the group's AccountNotes); its kind as sub. A call's name is its title (read; ui.links draws
    # name, so a call About them shows no name)
    linked_from = each(links(it, About, dir="in"), where=at.body.kind != "PrivateNote" and at.body.kind != "AccountNote",
                       key=str(at.id), to=str(at.id), name=str(at.body.name), title=str(at.body.title),
                       sub=str(at.body.kind))
    # the note: the newest of the reader's own PrivateNotes (see=ThePerson: the core answers no one else's), by when it was written
    note = each(links(it, About, dir="in", kind=PrivateNote), order_by=at.body.at, desc=True, lim=1, text=str(at.body.text), at=str(at.body.at))
    # Also at <company>: the other people of the company they work at (Person -> WorksAt -> Company <- WorksAt <- Person), a second hop
    also = each(links(it, Person.employers), key=str(at.id), name=str(at.body.name),
                people=each(links(at, Company.employees), where=at.id != it.id, order_by=at.body.name, key=str(at.id), to=str(at.id),
                            name=str(at.body.name), sub=str(at.body.title)))
    # Open actions (ui.actions): the actions they owe still to do; who is this person (Owes: they owe it); src_to the call it was
    # agreed in, and call (a second hop: the Meeting it is About) its title and when. Not read: proof and proof_to (FinishAction's
    # Cites link goes to a record of any Type, and a hop names one)
    acts = each(links(it, Owes, dir="in"), where=at.body.stage == "todo", name=str(at.body.title), to=str(at.id), who=str(it.name),
                src_to=str(at.body.meeting), ref=str(at.id),
                call=each(links(at, About, dir="out", kind="Meeting"), key=str(at.id), name=str(at.body.title), at=str(at.body.started_at)))
    # Sources (ui.sources): the person's source facts as numbered rows; no tier on a source fact (untiered: Private), no interval
    # (never stale)
    source_rows = each(facts(it, "source"), name=str(at.body.title), href=str(at.body.url), kind=str(at.body.kind_), seen_at=str(at.body.seen_at))
    # The page: a head of one row (their photo, their name over their title), its facts in one card under it, a column per group,
    # an empty one left out; then the main column and the aside. Lists are tables. Update is the page bar's, not the page's
    page = ui.frame(title=it.name, kids=[
        ui.prose(text=view.description["/0/text"], cites=""),
        ui.section(title="Direct reports", count=view.reports, quiet="on", look="plain", kids=[
            ui.refs(items=view.reports, look="rows", quiet="on")]),
        # main column: Next step, Open actions, Last call; each draws nothing with no data
        # Next step first: what to do next, over what they owe
        ui.section(title="Next step", quiet="on", look="note", kids=[
            ui.table(columns=[{"key": "text", "label": "Next step", "as": "text"}, {"key": "source", "label": "From", "as": "text"}], rows=view.next_step, empty=""),
            ui.table(columns=[{"key": "text", "label": "Next step", "as": "text"}, {"key": "source", "label": "From", "as": "text"}], rows=view.next_step_acct, empty=""),
            ui.table(columns=[{"key": "text", "label": "Before", "as": "text"}, {"key": "source", "label": "From", "as": "text"}], rows=view.next_step_before, empty="")]),
        ui.actions(items=view.acts),
        # Last call: its id last_met_call (the newest call's id, filled by the read, as Last met's opens) and when last_met; its
        # name the newest met fact's (facts come newest first); no quotes, as no call keeps one per person
        ui.lastcall(title=view.met["/0/name"], at=it.last_met, to=it.last_met_call),
        ui.section(title="To check", count=view.to_check, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "why", "label": "Why", "as": "text"}, {"key": "call", "label": "From", "as": "text"}, {"key": "at", "label": "Marked", "as": "when"}], rows=view.to_check, empty="None")]),
        # what we know: shared facts (learned_for_all), then our group's own notes (GroupNotes and AccountNotes), which no other group sees
        ui.section(title="What we know", quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "text", "label": "Line", "as": "text"}, {"key": "source", "label": "Source", "as": "text"}], rows=view.learned, empty=""),
            ui.table(columns=[{"key": "text", "label": "Our note", "as": "text"}, {"key": "kept", "label": "Kept in", "as": "text"}, {"key": "who", "label": "Written by", "as": "text"},
                              {"key": "at", "label": "When", "as": "when"}, {"key": "source", "label": "Source", "as": "text"}], rows=view.group_notes, empty=""),
            ui.table(columns=[{"key": "text", "label": "Our note", "as": "text"}, {"key": "kept", "label": "Kept in", "as": "text"}, {"key": "who", "label": "Written by", "as": "text"},
                              {"key": "at", "label": "When", "as": "when"}, {"key": "source", "label": "Source", "as": "text"}], rows=view.team_notes, empty="")]),
        ui.section(title="What they told you", count=view.told, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "text", "label": "Line", "as": "text"}, {"key": "source", "label": "Call", "as": "text"}, {"key": "at", "label": "When", "as": "when"}], rows=view.told, empty="None")]),
        ui.section(title="Open questions", count=view.open_items, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "text", "label": "Question", "as": "text"}, {"key": "who", "label": "Kind", "as": "text"}], rows=view.open_items, empty="None")]),
        ui.section(title="Timeline", count=view.timeline, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "who", "label": "When", "as": "when"}, {"key": "text", "label": "What", "as": "text"}], rows=view.timeline, empty="None")]),
        # aside: Also at <company>, Wiki, Linked from, then Fields (the Page part: the head and its Facts box span the
        # page; its aside facts join the aside at the Page's place in this list), the private note, Sources (a side section, no
        # title of its own)
        ui.people(title="Also at", items=view.also["/0/people"]),
        ui.links(title="Wiki", items=view.wiki),
        ui.links(title="Linked from", items=view.linked_from),
      # the Facts box: Contact (whom they report to, Company, Email), Activity (Last met opens that call, Calls);
      # the company's own facts (Industry, Headcount, Job to be done) are the Company page's, not the
      # person's
      ui.page(title=it.name, sub=it.title, image=view.portraits["/0/url"], image_shape="round", facts=[
        {"group": "Contact", "label": "Reports to", "value": view.managers["/0/name"], "to": view.managers["/0/key"]},
        {"group": "Contact", "label": "Company", "value": view.orgs["/0/name"], "to": view.orgs["/0/key"]},
        {"group": "Contact", "label": "Email", "value": it.email},
        {"group": "Activity", "label": "Last met", "value": it.last_met, "as": "date", "to": it.last_met_call},
        {"group": "Activity", "label": "Calls", "value": it.meetings, "as": "count"},
        {"label": "Location", "value": view.residences["/0/name"], "to": view.residences["/0/key"], "aside": "on"}, {"label": "Confidence", "value": view.evidence["/0/confidence"], "aside": "on"},
        {"label": "LinkedIn", "value": view.profiles["/0/url"], "to": view.profiles["/0/url"], "aside": "on"}]),
        ui.links(title="Calls", items=view.calls),   # every call they were in, a link each
        ui.note(note=view.note["/0/text"], at=view.note["/0/at"], write="PrivateNote"),
        ui.section(title="Sources", quiet="on", look="bare", side="on", kids=[ui.sources(items=view.source_rows)]),
    ])


class PeopleEntry(Entry):
    """The sidebar lists Person records as People."""
    under = "crm"   # the Shell's section it folds under
    label = "People"
    rank = 30
    kind = Person
    icon = "person"
    order = "name"   # the people you met lately first; those never met sink below
    # Name (photo, title under it), Company, Last talked (newest first); Meetings stays reachable in a saved list that names it
    columns = ["name", "company", "last_met"]
    view = {"sub": ["title"], "facts": {"face": {"kind": "photo", "off": "photo_removed", "value": "url"}}, "about": "Everyone your calls and emails touched", "empty": "The people you meet show here after your first call with {brand}.",
            # The employer is optional and stored only by WorksAt.
            "create": {"label": "Add person", "title": "Add person", "name_label": "Name", "name_aria": "Their name", "places_kind": "Company",
                       "goes_label": "Company", "place_none": "No company yet", "place_search": "Find a company",
                       "place_link": "102", "log": "off", "create": "Add person", "cancel": "Cancel"},
            "refs": {"company": "Company"}, "headers": {"name": "Name", "company": "Company", "meetings": "Meetings", "last_met": "Last talked"},
            # Company is the WorksAt link (102), as the person's page reads it, never a company text.
            # Last met and Meetings say only what the Person's Attended links prove: the newest started_at of the calls they were in,
            # and how many; no value always says why, from what the read found, never a stored field. A call counts once its time has
            # come and it was not cancelled or empty: completed, failed or stopping (a bot that failed mid-call still heard it), or a
            # calendar row still "scheduled" (the bot's own row is About it; the person Attended the calendar's); never one still ahead
            "linked": {"company": {"link": "WorksAt", "dir": "out", "kind": "Company", "names": "name"},
                       "last_met": {"link": "Attended", "dir": "out", "kind": "Meeting", "newest": "started_at", "where": {"status": ["completed", "failed", "stopping", "scheduled"]}, "count": "meetings",
                                    "opens": "last_met_call", "searched": [{"name": "calls"}, {"name": "calendar", "provider": "calendar"}],
                                    # no meeting of yours yet is said once over the list, never in each cell, and in no brand's name
                                    "says": {
                "never": "Never met",   # short, so a row stays on one line
                "off": "No calls of yours yet: the people you meet show here after your first call with {brand}.",
                "cut": "Can\u2019t check: too many calls to read here",
                "hidden": "Can\u2019t check: some of their calls aren\u2019t shared with you",
                "unread": "Can\u2019t check: their record couldn\u2019t be read \u00b7 reload the page",
                "unknown": "Can\u2019t check: couldn\u2019t tell whether your calls are connected \u00b7 reload the page"}}},
            "panel": {"fields": ["title"], "open": "Open full page"}}   # a row opens the person beside the list
