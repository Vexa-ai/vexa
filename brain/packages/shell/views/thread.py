from pkg import Component, Items, Text


class Thread(Component):
    """Lines one under another, each with who or when it is from, and where it came from when it says."""
    items = Items("who", "text", "source", "act", "at", "field", "src", "topic", "made", "part", "person", "what", "anchor", "title", "depth", "order", required=True)   # anchor, title, depth, order: a page's own parts (every row an anchor, as Contents lists them): with look cards, drawn as the page's body (an h2 each, its markdown drawn, in their order); what (table): the id of the part a change is to, named by parts; src: the call it was said in, a link there at its second
    tones = Items("key", "tone", "name", "sort")   # (name: a turn whose speaker it is links the speaker to it) records a turn links ([[name|id]]): a chip is dashed while its record's tone is new or proposed
    kinds = Items("key", "sort")   # records its turns link, by what each is (technology, product, person): its chip takes that kind's colour; tones and more_tones may say sort too
    more_tones = Items("key", "tone", "name", "sort")   # a second such list (a page's people in tones, its companies here)
    field = Text()   # every row's text is a value of this field: said in the page's words (a history's stages)
    acts = Text()    # each row's act in page words, split on | and =: added=Added|removed=Removed
    sources = Text() # each row's source in page words, split on | and =: Shell=by you|=by your agent ("" for any other)   # act: what they did (asked); at: the second of a call
    empty = Text()
    by = Text(values=["day"])
    dense = Text(values=["on"])   # with look cards: a line a turn, not a card: its second, the speaker's initials, its first sentence bold and the rest under it
    look = Text(values=["prose", "cards", "table"])   # table: a change table, a row a change (when, who, which part, why); prose: the newest row's text alone; cards: a card a row, who and act on top, at at the right        # "day": dated rows, newest first, under the day they fall on
    limit = Text()    # by day: the newest this many, the rest behind Show all
    topics = Text()   # cards: the topics they raise, a chip each with its count of moments; a press narrows the cards (a row's topic, else its text naming it)
    order = Text(values=["oldest"])   # oldest: first thing first, a story (an action's history); else newest first
    first_text = Text()     # how it began, drawn as its first row: what (in the field's words)
    first_made = Text()     # the record's id: when it was made, read from it
    first_source = Text()   # who made it (in sources' words)
    first_src = Text()      # the call it came from, its name and moment a link there
    first_at = Text()       # that moment, the second of the call
    adds = Text()     # cards offered to take: what a taken row writes on the record, body key=row field split on | and = (Add / Skip)
    taken = Items("key")   # the rows already added or skipped (src|at|text), not offered again
    labels = Text()   # the offered row's presses: add=Add to page|skip=Skip
    undated = Text(values=["hide"])   # by day: a row with no date of its own (a raw import) is not drawn; agents still read it
    tiers = Text()    # Public|Private: each line says which its source is, in these words (public: a NamedSource called public, by its id or its address; anything else private)
    hide = Text()     # a row's Hide press, behind menu: the person hides a wrong line, logged in History, never shown again
    menu = Text()     # the press that opens a row's menu: ⋯
    menu_label = Text()   # what it says to a screen reader: More for this line
    hid = Text()      # what hiding says in History: Hid a line
    touch = Text()    # a field of the record each Add, Hide or Undo also sets to the row's text, so the record's Updated moves
    hides = Items("key", "what")   # the record's hidden and shown again facts, newest first: a row whose newest is hidden is not drawn
    adds_link = Text()   # a taken row also links the record to one it names: row field=link code (person=103, what it concerns)
    ghost = Text(values=["on"])   # on: while empty, two shimmering cards under its empty word (a call still listening)
    check = Text(values=["on"])   # on (with cards and hide): a check on each row closes it instead of the ⋯ menu (a gap closed)
    heads = Text()    # table: its column heads, split on |: When|Who|Section|Why
    parts = Items("key", "title")   # table: the parts a row's what names by id; one not among them (removed) says the Shell's part_gone
    whole = Text()    # table: what a row with no what (the whole record) says in its part column: Whole article


class Refs(Component):
    """Other records, each a link to its page, labelled by that record's own name, with its own line under it (sub: the
    linked record's title, domain or the like, as the read picks it) when it has one."""
    items = Items("key", "name", "sub", "sort", "rel", "kind", "stage", "at", "src", "src_name", "over", "next", "pill", "tone", "img", "shape", "line", "email", "link", "badges", "links", "foot", "pinned", "faces", "day", "cover_icon", "cover_badge", required=True)   # cards of any record: line (its words under the name), links (its linked records, [[Name|<id>]] each, drawn as words in a sentence, never chips), foot (a quiet last line); pinned: a field where="pinned exists" can keep   # badges (rows): a few words each, on hover in place of line; “power: ”, “past: ”, “topic: ” or “care: ” first colours it   # img: a photo or logo url for its mark; shape: square for a company   # pill, tone (warn, ok): a card's state   # kind: the linked record's Type, for its colour; at: its second in a call, src/src_name: that call (cards: its moment)
    empty = Text()
    look = Text(values=["cards", "chips", "people", "rows", "checks", "groups"])   # groups: a line a group of rows (by their sort, as groups names them), each record an inline link
    groups = Text()   # groups: sort=Label|sort=Label|*=Label for every other sort, in this order (person=People|company=Companies|*=Concepts)   # checks: a tight checklist, a line an item: its box (the first move, Accept), its name, who owes it and its moment, a small × (the second move, Dismiss); the same thing said twice drawn once; rows: a small row each, its face, name and sub, its line on hover; people: a card each with its face (img), its line (what it is), and its email and link; cards: two to a row, the name and its line, no mark; chips: inline, a chip a record (pill after it, tone new dashed)
    counts = Items("item", "name", "at")   # chips: the mentions (a fact each): ×n is how many name the row's key, the order newest first
    newest = Text(values=["on"])   # chips: the newest one ringed (live)
    drop = Text(values=["on"])     # chips: a × on each proposed one, the person's press drops it (state dropped)
    keep_all = Text()              # chips: a button that keeps every row shown, its words
    head = Text()                  # chips: a line over them, the count and these words (new items to check)
    where = Text()    # field=v1|v2: only the rows whose field is one of those (a meeting's items of one kind); “field exists”: only the rows where it is set (unless: where it is not)
    unless = Text()   # field=v1|v2: not the rows whose field is one of those
    quiet = Text(values=["on"])   # on: nothing at all while it holds none (a second list under a first, Related's speakers)
    cover = Text(values=["tone", "none"])   # cards: tone, a band at the card's top in the record's own tone; none, no band
    clamp = Text()   # cards: slot=n|…, each named slot (name, line, links, foot, pill) shows at most n lines, 1–5, all of it on hover
    names = Text(values=["plain", "links"])   # cards: a card's linked records as plain words or as links (unset: words on a home card that is a link)
    group_by = Text(values=["day"])   # day: a small label a day (by each row's at), then that day's rows as the list draws them
    icon = Text()   # each mark this icon of the Shell's set (meeting: a call), not the name's initial, kept for people
    move = Text()     # cards: one Move press instead of the Flow's buttons, its popover's words (Moves' why); stages and calls as Moves'
    stages = Text()
    calls = Text()
    next_label = Text()   # cards: a row's next, said after this: Next
    next_none = Text()    # and while it has none, muted: No next step
    reasons = Text()  # with moves: a move that asks why first, its reasons as chips: dismiss=Not an action|Too vague|Wrong owner|Already done
    moves = Text(values=["on"])     # on (with cards): each card's Flow moves from its stage, pressed as the person (a start stage's


                                    # moves as buttons; a later one's move to a final stage as a checkbox; a final card muted)


class Table(Component):
    """Records in rows, one column per field the page names. columns: key (the row field), label, as (text, ref, when,
    number, chip, due or money; none: text). due: a time a reply is owed by, against the clock (by 18:00; 2 hours late, in plum); money:
    a number of dollars ($1,200). The first column is the row's own ref, a link to its record. Rows come from the read; each row has
    its key. Sorted by the first when column, newest first, else by the first column; a header click re-sorts. With sort, the
    rows come sorted by the brain (a list longer than one read) and each header is a link, its column's href."""
    columns = Items("key", "label", "as", "href", "words", "refs", "tones", "usual", "blank", required=True)   # blank: the column's own word for a row with no value (a call with no title: Untitled call), grey; usual: a chip column's everyday values, left unsaid on a phone (Completed); refs: the kind whose record the cell names, a link to it; words: a chip column's values in page words, draft=Draft|final=Final
    rows = Items("key", required=True, open=True)   # each row also holds the fields its columns name
    sort = Text()     # the rows come in the brain's order, sorted by this column ("-" before it: Z to A); each header links to its href
    empty = Text()
    peek = Text(values=["on"])   # a press on a row, or on a record it links, opens that record in a side panel: the list stays (host.js)
    opens = Text()    # the id of a Drawer on the page: a row's press opens it with that row
    press = Text()    # with opens: no table at all, one button of this label in the page's head that opens the drawer with the first row
    live = Text(values=["on"])      # rows with shell_live "on" are drawn apart above the table: a green Live row each (host.js, an Entry's view)
    filters = Text()  # column keys, comma-separated: a search box, then a switch or a pick per key, of the values its rows hold
    period = Text(values=["on"])
    next = Text(values=["on"])       # planned rows still ahead (shell_next): a group of their own above the past, each with its switch    # a time pick (today, 7 days, 30 days) on each row's shell_at
    group = Text(values=["on", "due"])   # on: the rows grouped by their shell_day (Today, then each month), newest first; due: by the first due column, soonest first: Late, Today, Tomorrow, Later, then each row's shell_group (Waiting for them) as it first comes
    attention = Text(values=["on"])  # a Needs attention filter: the rows with a shell_tone (a red or amber badge)
    anys = Text()             # a pick's first word per field, "field=word;..." (All platforms), from the view's labels[field][""]
    tabs = Items("label", "href", open=True)   # links above the table, as Open / Closed: each {label, href, on}; on marks the one shown
    add_view = Text() # list:<name>: “New view” at the tab row's right copies its view ref
    rowref = Text(values=["on"])   # each row's “Copy ref” on hover: copies <ref_at>/<its key>/view


class Drawer(Component):
    """A panel docked to the page, never over it: beside the page once the page has 900 px of its own, else at its foot. Its edge drags to size it; its width, height
    and collapse (to its one head line) are remembered in the browser. Opened by a Table row's press (the Table's opens names its
    id) with that row, or by itself with the Table's first row (open="first") until the person closes it. Its kids draw for the
    picked row: a value {"row": "/<field>"} is that row's field, and a read with "pick": <id> is read for it, only while it is
    open. While a read feeds it live it follows the newest line; scrolled up, Latest brings it back. Close or Esc closes it; a
    redraw of the page keeps it open, and a playing recording keeps playing."""
    id = Text(required=True)      # written, never read: the Table's opens names it
    title = Text()
    sub = Text()
    open = Text(values=["first"])   # opens itself with the Table's first row
    unfolds = Text()   # the sub values (split on |) while which it opens unfolded, as live; none: never
    streams = Text()   # the sub values (split on |) while which its reads stream and it reopens when the row crosses them; none: never
    says = Items("value", "text", "mark")   # its head's word while its sub is one of value's words (split on |); mark: done draws a check; no row or no text: no word
    holds = True


class Transcript(Component):
    """A call's lines in speaker turns (who, start and end in seconds from the call's start, text), with its recording's player
    when the page names one: the bytes door's connection, call, node and value. A line's press plays from its start; the line
    playing is marked. When the lines are stamped in seconds since 1970 (a live call), origin is the recording's own start (seconds
    or milliseconds since 1970), so a line's time is where it plays; with no origin they read from the first line."""
    lines = Items("who", "start", "end", "text", required=True)
    connection = Text()
    call = Text()
    node = Text()
    media = Text()
    origin = Text()
    live = Text()     # the call's state: while it is going on (requested, joining, awaiting_admission, active) no player, the recording not done
    empty = Text()
    says = Items("value", "text")   # with no lines, the line to say while live is one of value's words (split on |); none matching: empty
    waiting = Text()   # the live values (split on |) while which there is no player yet; none: a player whenever there is media
    names = Items("name")   # who the call's service says was in it: a voice nobody named is the one of them not named in the lines, if only one is; else “Speaker N”


class Press(Component):
    """One press that leaves the page for a press the operator declared: a Connection's connect (GET /api/connections/<name>/connect,
    e.g. a calendar's consent). Its label is a page word; its connection a name, never an address."""
    label = Text(required=True)
    connection = Text(required=True)
