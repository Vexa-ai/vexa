from base import About, Filed, GroupNote
from pkg import Entry, View, at, each, facts, it, links, ui, view
from ..models.company import Company
from ..models.geography import Country
from ..models.notes import AccountNote, PrivateNote
from ..models.person import Person


class CompanyView(View):
    on = Company
    sectors = each(links(it, Company.sectors), key=str(at.id), name=str(at.body.name))
    sites = each(links(it, Company.pages), where=at.body.category == "website", url=str(at.body.url))
    profiles = each(links(it, Company.pages), where=at.body.category == "linkedin", url=str(at.body.url))
    repos = each(links(it, Company.repositories), key=str(at.id), name=str(at.body.url))
    description = each(facts(it, "summary"), text=str(at.body.text))
    workforce = each(facts(it, "headcount"), count=str(at.body.count), note=str(at.body.note))
    assessment = each(facts(it, "assessment"), reason=str(at.body.reason), date=str(at.body.date))
    financing = each(facts(it, "funding"), text=str(at.body.text))
    quote = each(facts(it, "job_quote"), text=str(at.body.text))
    branding = each(facts(it, "logo", "logo_removed"), url=str(at.body.url))
    to_check = each(facts(it, "to_check"), at=str(at.at), why=str(at.body.why), call=str(at.body.meeting))   # the newest first: when a recap marked it to check, why, from which call
    people = each(links(it, Company.employees), key=str(at.id), to=str(at.id), name=str(at.body.name), sub=str(at.body.title),
                  manager=links(at, Person.manager).id)
    gaps = each(facts(it, "gap"), who=str(at.at), text=str(at.body.text))
    user_job = each(links(it, Company.needs), key=str(at.id), name=str(at.body.name), sub=str(at.body.words))
    gap_hides = each(facts(it, "hidden", "shown"), key=str(at.body.of), what=str(at.body.kind))
    researched = each(facts(it, "researched"), n=str(at.body.sources), at=str(at.at))
    # the calls it is in or is planned in, by the link alone: People names no Type below it
    calls = each(links(it, About, dir="out"), key=str(at.id), name=str(at.body.title), sub=str(at.body.started_at))
    met = each(facts(it, "met"), key=str(at.body.meeting), name=str(at.body.call), sub=str(at.body.at))   # the calls it was in (met_company writes it)
    leaders = each(links(it, Company.leadership), key=str(at.id), to=str(at.id), name=str(at.body.name), sub=str(at.body.title))
    countries = each(links(it, Company.country), key=str(at.id), name=str(at.body.name),
                     region=each(links(at, Country.region), key=str(at.id), name=str(at.body.name)))
    industries = each(links(it, Company.industries), key=str(at.id), name=str(at.body.name), to=str(at.id))
    tag_rows = each(links(it, Company.tags), key=str(at.id), name=str(at.body.name))

    # our next step is the group's own note, Base's GroupNote (next_step_for_us, sort next_step); an AccountNote or a fact that
    # holds one is read too
    next_step = each(links(it, About, dir="in", kind=GroupNote), where=at.body.sort == "next_step", order_by=at.body.at, desc=True, lim=1, text=str(at.body.text), source=str(at.body.call))
    next_step_acct = each(links(it, About, dir="in", kind=AccountNote), where=at.body.sort == "next_step", text=str(at.body.text), source=str(at.body.call))
    next_step_before = each(facts(it, "next_step"), text=str(at.body.text), source=str(at.body.call))
    told = each(facts(it, "told"), who=str(at.body.who), text=str(at.body.text), source=str(at.body.call), act=str(at.body.signal),
                src=str(at.body.meeting), at=str(at.body.said_at), topic=str(at.body.topic))
    timeline = each(facts(it, "timeline", "routine_update", "event_log", "email"), who=str(at.body.at), text=str(at.body.text))   # a row with no date of its own is a raw import, kept for agents, never drawn
    learned = each(facts(it, "learned"), who=str(at.body.at), text=str(at.body.text), source=str(at.body.learned_from))
    # a note says who wrote it (by, the record's own), when, and where it is kept: the collections it is filed in, so a note of one
    # department and a note of both are told apart; People is the writer's own collection, which says nothing
    group_notes = each(links(it, About, dir="in", kind=GroupNote), where=at.body.sort != "next_step", order_by=at.body.at, desc=True, who=str(at.by), at=str(at.at), text=str(at.body.text), source=str(at.body.learned_from),
                       kept=each(links(at, Filed, dir="out", kind="Collection"), where=at.body.name != "People", key=str(at.id), name=str(at.body.name)))   # Base's GroupNote (note_for_us)
    team_notes = each(links(it, About, dir="in", kind=AccountNote), where=at.body.sort != "next_step", who=str(at.by), at=str(at.at), text=str(at.body.text), source=str(at.body.learned_from),
                       kept=each(links(at, Filed, dir="out", kind="Collection"), where=at.body.name != "People", key=str(at.id), name=str(at.body.name)))
    # note and profile facts are raw imports (whole markdown files, front matter): kept for agents, never drawn
    open_items = each(facts(it, "question", "correction"), who=str(at.body.kind), text=str(at.body.text))
    source_list = each(facts(it, "source"), name=str(at.body.title))
    wiki = each(links(it, About, dir="in"), where=at.body.kind == "Article", key=str(at.id), to=str(at.id), name=str(at.body.name))
    # Linked from: the records About it but the kinds the page draws elsewhere or never draws (notes); its kind as sub
    linked_from = each(links(it, About, dir="in"), where=at.body.kind != "PrivateNote" and at.body.kind != "AccountNote",
                       key=str(at.id), to=str(at.id), name=str(at.body.name), title=str(at.body.title),
                       sub=str(at.body.kind))
    # the note: the newest of the reader's own PrivateNotes (see=ThePerson), by when it was written
    note = each(links(it, About, dir="in", kind=PrivateNote), order_by=at.body.at, desc=True, lim=1, text=str(at.body.text), at=str(at.body.at))
    # Sources (ui.sources): its source facts as numbered rows; no tier on a source fact (untiered: Private), no interval (never stale)
    source_rows = each(facts(it, "source"), name=str(at.body.title), href=str(at.body.url), kind=str(at.body.kind_), seen_at=str(at.body.seen_at))
    # The page: a head of one row (its logo, square, its name over its domain), its facts in one card under it, a column per
    # group, an empty one left out; its Website an extra field (aside), a link when https. Lists are tables. Update is the page
    # bar's, not the page's
    page = ui.frame(title=it.name, kids=[
        ui.prose(text=view.description["/0/text"], cites=""),
        ui.section(title="To check", count=view.to_check, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "why", "label": "Why", "as": "text"}, {"key": "call", "label": "From", "as": "text"}, {"key": "at", "label": "Marked", "as": "when"}], rows=view.to_check, empty="None")]),
        ui.section(title="Next step", quiet="on", look="note", kids=[
            ui.table(columns=[{"key": "text", "label": "Next step", "as": "text"}, {"key": "source", "label": "From", "as": "text"}], rows=view.next_step, empty=""),
            ui.table(columns=[{"key": "text", "label": "Next step", "as": "text"}, {"key": "source", "label": "From", "as": "text"}], rows=view.next_step_acct, empty=""),
            ui.table(columns=[{"key": "text", "label": "Before", "as": "text"}, {"key": "source", "label": "From", "as": "text"}], rows=view.next_step_before, empty="")]),
        # its people: a row each with their face (or initials), name and title, never a two-column table
        ui.people(title="People", items=view.people),
        # what we know: shared facts (learned_for_all), then our group's own notes (GroupNotes and AccountNotes), which no other group sees
        ui.section(title="What we know", quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "text", "label": "Line", "as": "text"}, {"key": "source", "label": "Source", "as": "text"}], rows=view.learned, empty=""),
            ui.table(columns=[{"key": "text", "label": "Our note", "as": "text"}, {"key": "kept", "label": "Kept in", "as": "text"}, {"key": "who", "label": "Written by", "as": "text"},
                              {"key": "at", "label": "When", "as": "when"}, {"key": "source", "label": "Source", "as": "text"}], rows=view.group_notes, empty=""),
            ui.table(columns=[{"key": "text", "label": "Our note", "as": "text"}, {"key": "kept", "label": "Kept in", "as": "text"}, {"key": "who", "label": "Written by", "as": "text"},
                              {"key": "at", "label": "When", "as": "when"}, {"key": "source", "label": "Source", "as": "text"}], rows=view.team_notes, empty="")]),
        ui.section(title="What they told you", count=view.told, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "text", "label": "Line", "as": "text"}, {"key": "source", "label": "Call", "as": "text"}, {"key": "at", "label": "When", "as": "when"}], rows=view.told, empty="None")]),
        ui.section(title="Gaps to close", count=view.gaps, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "text", "label": "Gap", "as": "text"}, {"key": "who", "label": "When", "as": "when"}], rows=view.gaps, empty="None")]),
        ui.section(title="Leadership", count=view.leaders, quiet="on", look="plain", kids=[
            ui.refs(items=view.leaders, look="rows", quiet="on")]),
        ui.section(title="Industries", count=view.industries, quiet="on", look="plain", kids=[
            ui.refs(items=view.industries, look="rows", quiet="on")]),
        ui.section(title="Tags", count=view.tag_rows, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "name", "label": "Tag", "as": "ref"}], rows=view.tag_rows, empty="None")]),
        ui.section(title="Open questions", count=view.open_items, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "text", "label": "Question", "as": "text"}, {"key": "who", "label": "Kind", "as": "text"}], rows=view.open_items, empty="None")]),
        ui.section(title="Timeline", count=view.timeline, quiet="on", look="plain", kids=[
            ui.table(columns=[{"key": "who", "label": "When", "as": "when"}, {"key": "text", "label": "What", "as": "text"}], rows=view.timeline, empty="None")]),
        # aside: People (a side section, above), Wiki, Linked from, then Fields (the Page part: the head and its Facts box
        # span the page; its aside facts join the aside at the Page's place in this list), the private note, Sources (a side
        # section, no title of its own)
        ui.links(title="Wiki", items=view.wiki),
        ui.links(title="Linked from", items=view.linked_from),
      ui.page(title=it.name, sub=it.domain, shortcuts=[
          {"key": "web", "place": "primary"},
          {"key": "link", "place": "more"},
          {"key": "industry", "place": "more"},
          {"key": "configure", "place": "more"}], image=view.branding["/0/url"], image_shape="square", facts=[
        {"group": "Company", "label": "Industry", "value": view.industries["/0/name"], "to": view.industries["/0/key"], "pill": "on"},
        {"group": "Company", "label": "Country", "value": view.countries["/0/name"], "to": view.countries["/0/key"]},
        {"group": "Company", "label": "Headcount", "value": view.workforce["/0/count"], "as": "count"},
        {"group": "Company", "label": "Job to be done", "value": view.user_job["/0/name"]},
        {"group": "Company", "label": "Sector", "value": view.sectors["/0/name"], "to": view.sectors["/0/key"], "pill": "on"},
        {"group": "Company", "label": "Region", "value": view.countries["/0/region/0/name"], "to": view.countries["/0/region/0/key"]},
        {"group": "Company", "label": "Not a company", "value": view.assessment["/0/reason"]},
        {"group": "Activity", "label": "Last met", "value": it.last_met, "as": "date"},
        {"group": "Activity", "label": "Calls", "value": it.meetings, "as": "count"},
        {"label": "Researched", "value": view.assessment["/0/date"], "as": "date", "aside": "on"},
        {"label": "Website", "value": view.sites["/0/url"], "to": view.sites["/0/url"], "aside": "on"}, {"label": "Funding", "value": view.financing["/0/text"], "aside": "on"},
        {"label": "LinkedIn", "value": view.profiles["/0/url"], "to": view.profiles["/0/url"], "aside": "on"},
        # the job in their own words, beside the linked job
        {"label": "Job, in their words", "value": view.quote["/0/text"], "aside": "on"}]),
        ui.note(note=view.note["/0/text"], at=view.note["/0/at"], write="PrivateNote"),
        ui.section(title="Sources", quiet="on", look="bare", side="on", kids=[ui.sources(items=view.source_rows)]),
    ])


class CompaniesEntry(Entry):
    under = "crm"   # the Shell's section it folds under
    label = "Companies"
    rank = 40
    kind = Company
    icon = "org"
    order = "name"
    columns = ["name", "industry", "sector", "country", "last_met"]   # who, what they do, where, when last met
    view = {"sub": ["domain"], "about": "The organizations behind the people you meet", "empty": "The companies of the people you meet show here after your first call with {brand}.",
            # the axes a company is segmented on, as filters over any tab (All, or a list the person saved, its where run by the
            # core); a tab and filters together are a cross-tab
            "filters": ["sector", "industry", "country"],
            "facts": {"face": {"kind": "logo", "off": "logo_removed", "value": "url", "shape": "square"},
                      "columns": [{"key": "headcount", "label": "Headcount", "kind": "headcount", "value": "count", "as": "number"}]},
            # Last contact and Meetings say only what its calls prove (the calls About it, completed), as a Person's do, never a
            # stored field; the record page reads the same values
            "linked": {"sector": {"link": "InSector", "dir": "out", "kind": "Sector", "names": "name"},
                       "industry": {"link": "InIndustry", "dir": "out", "kind": "Industry", "names": "name"},
                       "country": {"link": "HeadquarteredIn", "dir": "out", "kind": "Country", "names": "name"},
                       "last_met": {"link": "About", "dir": "out", "kind": "Meeting", "newest": "started_at", "where": {"status": ["completed", "failed", "stopping", "scheduled"]}, "count": "meetings",
                                    "opens": "last_met_call", "searched": [{"name": "calls"}, {"name": "calendar", "provider": "calendar"}],
                                    "says": {   # as People's
                "never": "Never met",   # short, so a row stays on one line
                "off": "No calls of yours yet: the companies you meet show here after your first call with {brand}.",
                "cut": "Can\u2019t check: too many calls to read here",
                "hidden": "Can\u2019t check: some of its calls aren\u2019t shared with you",
                "unread": "Can\u2019t check: its record couldn\u2019t be read \u00b7 reload the page",
                "unknown": "Can\u2019t check: couldn\u2019t tell whether your calls are connected \u00b7 reload the page"}}},
            "panel": {"fields": ["domain"], "open": "Open full page"}, "headers": {
                "name": "Company", "industry": "Industry", "sector": "Sector", "country": "Country",
                "meetings": "Meetings", "last_met": "Last contact"}}
