from pkg import Component, Items, Text


class Create(Component):
    """A new record made in place, as the person: a press opens a dialog with its name, what it
    starts from (one of options, a meeting picked from meetings, or nothing), how many calls already mention the name (found,
    {n} the count), and where it goes (place, and who sees it there). Create writes it filed in this record and opens it; when
    calls matched, it first offers the request for the person's agent to fill it from them (ask, with after)."""
    label = Text(required=True)      # the press: Write a page
    title = Text(required=True)      # the dialog's heading: New wiki page
    kind = Text(required=True)       # the Type made: Page
    name_label = Text(required=True) # Name
    from_label = Text()              # Start from
    options = Text()                 # meeting=A meeting|blank=Blank
    meetings = Items("key", "name")  # the meetings it can start from
    found = Text()                   # Vexa found {n} calls that mention it
    found_kind = Text()              # the Type of the records it counts: Meeting
    found_name = Text()              # their field shown in the unfolded list: title
    found_when = Text()              # and their time: started_at
    fill_label = Text()              # the choice beside it, on by default: Fill from them
    name_aria = Text()               # the name field's name for a screen reader: Page name
    goes_label = Text()              # Goes in
    place = Text()                   # this record's name: Project X
    place_hint = Text()              # only people who see this space
    create = Text(required=True)     # Create page
    cancel = Text(required=True)     # Cancel
    ask = Text()                     # Ask your agent to fill it from those calls
    after = Text()                   # the request's last part, after the page's name and link
    open_label = Text()              # Open page
    places_kind = Text()             # on a list (no record of its own): Goes in picks among the person's records of this Type: Space
    place_none = Text()              # the pick may be none, said so: None (a record with no parent yet)
    place_search = Text()            # a find field over a long pick: Find a company
    place_field = Text()             # the new record's field that holds the picked one's id: company (else it is Filed in it)
    place_name_field = Text()        # and the field that holds its name: company_name
    place_link = Text()              # the link code from the new record to the picked one: 103 (About); else in (Filed)
    log = Text(values=["off"])       # off: no activity line on the picked record
    stage = Text()                   # the new record's stage, when its Type is on a Flow: lead
    stage_label = Text()             # with stages: the stage is picked, stage the first: Stage
    stages = Text()                  # lead=Lead|discovery=Discovery
    calls = Text()                   # the Type of the calls it may come from (From a call): Meeting
    calls_label = Text()             # From a call
    calls_none = Text()              # None
    calls_field = Text()             # the new record's field that holds the picked call: meeting
    me_field = Text()                # the new record's field set to the person's own name: owner_name (who made it owns it)


class Addfact(Component):
    """One line added to this record in place, as the person: a press opens a field; Add writes a fact of
    kind with the text, then the page reads it again."""
    label = Text(required=True)        # Add gap
    kind = Text(required=True)         # gap
    placeholder = Text()               # What we still need to find out
    save = Text(required=True)         # Add
    cancel = Text(required=True)       # Cancel
    node = Text()                      # instead of a fact: a record of this Type, About this one, with text and at (a note only its writer sees)


class Rulepress(Component):
    """One press on a JobRule's page (Keep, Drop, Turn off, Turn back on): the same steps as keep_rule and turn_off_rule. It
    sets the rule's state, puts the practice it is About one version on (vN → vN+1, refused when either was changed since it was
    read) and writes a changed fact with move, so “What changed it” and the next run's receipt both see it. As the person."""
    label = Text(required=True)      # Keep
    value = Text(required=True)      # in_use | off: the state it sets
    current = Text()                 # the rule's state now
    only = Text(required=True)       # drawn only while the rule says this (proposed)
    move = Text(required=True)       # kept | dropped | off | on: the changed fact's move
    text = Text()                    # the rule's words, for the changed fact's what
    stale = Text()                   # said when the rule or its practice changed since the page was read: Changed since you opened it: reload


class Suggest(Component):
    """Edits the agent suggests to a page from a call that shows a reader misread it: the quote with who and
    the call's moment, the change (old struck, new in green), and Accept (applies it to field, as the person, kept in History
    so Undo puts it back), Edit first, Dismiss. taken: those accepted or dismissed, not offered again."""
    items = Items("quote", "who", "src", "call", "at", "old", "new", "why", required=True)
    taken = Items("key")
    field = Text(required=True)   # the field a change applies to: summary
    words = Text(required=True)   # Accept|Edit first|Dismiss|Save|…|…|Accepted a suggested edit|Not saved
    empty = Text()


class Job(Component):
    """One press that asks the person's agent to do something About this record (Research this company): an
    AgentJob, waiting, filed where agents take them (file; with none, filed nowhere: only the person's own agent finds it), written
    as the person, its own and About the record (never filed in a collection: one the person cannot see refused the write); then it
    says so with the time. The app does not do the work."""
    label = Text(required=True)   # Research this company
    done = Text(required=True)    # Asked your agent
    kind = Text(required=True)    # AgentJob
    file = Text()                 # not read: the job is never filed in a collection, so a page that still names one is not refused
    title = Text(required=True)   # Research {name}: people, roles, sources
    role = Text(required=True)    # the role that takes it: any
    how = Text(required=True)     # what to do, {name} the record's name
    name = Text()


class Filing(Component):
    """The quick filing (Add to space): a press that opens a list of the person's records of one kind, each ticked
    while this page's record is filed in it; a tick files it there (a Filed link and an activity fact, as the person), an untick
    takes it out, and a new one is made by name. The bulk and judgment work is the person's agent's, over MCP (hint)."""
    label = Text(required=True)
    kind = Text(required=True)        # the Type filed into: Space
    name = Text()                     # this record's name, said on the space's activity
    new = Text()                      # the new one's press: New space
    hint = Text()                     # one line under the list: what to ask the agent for instead
    placeholder = Text()
    link = Text()                     # the link kind instead of filing: a code (102, works at); no activity is said then
    key = Text()                      # the record it links, when not the page's own (a row's panel)
    shares = Items("text", "source", "src")        # what goes along when it is filed: lines of the record, each counted public or private by its source
    shares_calls = Items("text", "source", "src")  # more such lines: what calls told
    shares_more = Items("text", "source", "src")   # and more
    shares_next = Items("text", "source", "src")   # the next step
    shares_open = Items("text", "source", "src")   # open questions
    shares_gaps = Items("text", "source", "src")   # gaps to close
    shares_words = Text()             # said above the list, always: the whole record goes along; {public} and {private} count its lines


class List(Component):
    """A record's many-valued field, an item a line: numbered or bulleted, each with a box to tick when box is on. split: where an
    item's title ends and its note begins (split on |); source: the word after which an item names where it was learned, drawn as a
    small pill under it; limit: the first this many, the rest behind “more” and the count."""
    items = Text(required=True)
    look = Text(values=["numbered", "bullets", "tiles"])   # tiles: a card an item, side by side (a brief's three things at a glance)
    head = Text()    # a small heading over it (a tile's: Your ask in the room)
    tags = Text()    # the tags an item may start with, “tag: ” (act|dont|know): cut off when drawn
    only = Text()    # this tag's items only; none: the items with no tag
    mark = Text()    # tag|word: a pill on an item with this tag (you|You speak)
    box = Text(values=["on"])
    split = Text()
    source = Text()
    limit = Text()
    more = Text()    # the press that shows the rest: Show all
    empty = Text()


class Tabs(Component):
    """One page in parts, a press each (a meeting's Prep, Call, Actions): its kids are Tab. The tab open first is the first whose
    first_when is among its first_among, else the first; the person's press is remembered while the page is open. A Drawer inside a
    tab is shown only while that tab is open."""
    id = Text(required=True)
    holds = True


class Tab(Component):
    """A part of Tabs: its label on the bar, with a badge while badge_when is among badge_among (live), else a count (a list counts
    its rows), else a small note (at 15:00)."""
    label = Text(required=True)
    note = Text()
    count = Text()
    badge = Text()
    badge_when = Text()
    badge_among = Text()
    first_when = Text()
    first_among = Text()
    solo = Text(values=["on"])  # When this tab matches first_when, draw its content without the tab bar.
    holds = True
