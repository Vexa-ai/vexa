from pkg import Component, Items, Text, Type


class Tree(Component):
    """Records as a tree (the session tree): each node under its parent, a link to its page with its own line under it (sub) and
    a pill (tone warn, ok) at the right. A node whose parent is not in the list is a root, and so is one with no parent that others
    hang under (the tree's top); one with no parent and none under it is listed apart under orphans, the tree's own check."""
    nodes = Items("key", "name", "parent", "role", "sub", "pill", "tone", "open", "at", "ended", required=True)   # open: its waits on the reader; at: its newest fact
    orphans = Text()  # the heading over the nodes with no parent: No parent
    empty = Text()
    states = Text()   # the state chip's words, split on |: waits on you|working|idle|finished
    order = Text()    # roles in the order siblings are drawn, split on |, then by name


class Layer(Component):
    """One block at the top of a record's page, drawn in one of four generic shapes: checks (items, each marked per owner, and
    the reader's press), list (items, oldest first, each open or closed; or one row per label), band (the top one, what it is
    on and blocks, then the rest, oldest first) and text (the newest one's text). The block comes from the reader's ViewWords
    (Base's Type): its shape, its words, and the fact kind behind every slot the shape reads, so the Shell knows no role and
    no fact kind of its own. The host reads those facts and gives them as rows. Nothing to show: empty, so a quiet section is
    not drawn."""
    role = Text(required=True)
    block = Text(required=True)   # {shape: checks|list|band|text, words: "a|b|…", facts: {slot: kind}, blocks?, labels?, shares?, by?}
    you = Text()      # the on value that is the reader: said as “you”
    rows = Items("slot", "id", "json", "by", "at")   # the facts the block's slots name, newest first: json is the fact's body
    shares = Items("key", "name", "id", "check", "marked")   # checks, shares on: items on other records that name this one an owner, marked by it yes|no


class Board(Component):
    """Records by stage, for any Flow: one column per stage of the Type's Flow, in the Flow's order, read from the Type's
    Kind/2. A record whose stage the Flow does not list goes under a missing mark."""
    kind = Type(flow=True, required=True)
    items = Items("id", "name", "stage", required=True)
    empty = Text()


class Tally(Component):
    """Counts and sums over a list, as the core worked them out: one row per stage (in the Flow's order, when the Type is
    named) or per period a move was made in. A row the core did not give shows as missing; the page adds nothing up."""
    kind = Type(flow=True)
    by = Text(values=["stage", "moved"], required=True)
    rows = Items("key", "count", "sum", "unit", required=True)


class Concerns(Component):
    """An Objective's Concerns in their order, each with its boxes, and the ideas for it small and dashed. An idea's first press
    opens it; its second moves it to building and makes the AgentJob that builds it, or removes it, as the person."""
    of = Text()    # the Objective's id; none: the page's own record
    job = Text()   # the title of that job, and how to do it; with either missing an idea can only be removed
    how = Text()


class Nextsteps(Component):
    """What to do next: an Objective's Suggestions whose reasons still hold, each with the boxes they come from. The first press
    shows exactly what would happen; the second moves it to running, as the person, and makes the AgentJob that does it."""
    of = Text()
    how = Text()   # what that job says to do: {tool} and {inputs} are filled; with none there is no Do it


class Contents(Component):
    """A page's parts as a boxed, numbered list of links within the page, nested by depth (1 the top): each goes to the Section
    whose id is its anchor (Section's id), which opens if folded. The box's heading is the Shell's word."""
    items = Items("n", "key", "title", "text", "depth", "anchor", "order", required=True)   # n: its number as said (1, 2.1); anchor: a Section's id; key, text: the rows Text's items draw, read once for both
    number = Text(values=["on"])   # on: a row with no n is numbered by its place, 1, 2, 3, 3.1
    order_by = Text()   # a row field holding a number: rows go smallest first (order), as Text's items do
    tail = Text()       # a last entry, label=anchor, to a part that is no row: References=refs


class Infobox(Component):
    """Facts about the page's subject in a box beside the text: a caption, a picture, a label and its value a row, and a line at its
    foot saying where they come from. Floats right where there is room, above the text on a phone."""
    title = Text()
    image = Text()        # an https picture under the caption
    rows = Items("label", "value", "href")   # href: a record's id, this site's path or an https page; a row with no value is left out.
                          # value: a text or a list of texts (several people: a list of links); [[Title|id]] in it is a link,
                          # [[Title]] a red link (a record with no page yet), made by a press as Text's create
    of = Text()           # a record's id: its declared fields with a value drawn as rows after rows, read live (the foot says when)
    foot = Text()         # where the rows come from: From the Company record
    foot_href = Text()    # and a link there, as href
    create = Text()       # as Text's: a red link press makes a record of this Type
    create_link = Text()  # as Text's
    create_dir = Text()   # as Text's


class Citations(Component):
    """The sources a text's [n] name, numbered: each line is #r<n> (a [n] with no page of its own jumps to it), with a small
    tag of its kind in the Shell's words, its title as a link, when, and the words quoted."""
    items = Items("n", "kind_", "title", "href", "src", "at", "words", "state", "stale", required=True)   # state: a word on whether it still holds; stale (on): drawn as changed; kind_: call, doc, email, fact, site, record, read; href as Infobox's, else src: the cited record's id; at: a time or a call's second
    empty = Text()
    statements = Items("key", "text")   # the article's statements: a source a stale one names ([n] in its text, or its check's source) says it changed what the article says, else holds
    checks = Items("item", "state", "source", "at")   # their checked facts: the newest of each is its state (true, stale, cant)


class Page(Component):
    """A record's page head, one row (its photo or logo, else initials;
    its title over a one-line sub; its chips as tags at the right), then its facts as Fields, drawn by ui/head.js; then what it
    holds. Optional shortcuts declare actions below the title. On a phone the row wraps, the tags under the title."""
    title = Text(required=True)
    shortcuts = Items("key", "place")
    facts = Items("label", "value", "group", "to", "pill", "dot", "image", "image_shape", "aside", "as", "words", text=True)   # its facts: label and value rows in
    # ONE card under the head (the Facts box), a column per group (a heading in the package's own words; first-seen order,
    # up to 3; no group: one unnamed column); to: a record id or address, the value drawn as a link; pill (on): an outline pill;
    # image (+ image_shape round|square): an 18 px avatar or logo before it; dot (on): a small good dot before it (a Space);
    # as: date (a time said as a day, as kv's rows) or count (1,140); aside (on): in Fields, the extra fields (the aside, else under the box).
    # Or, as before, one line of text
    sub = Text()        # one line under the title (a person's role at their company, a company's domain)
    image = Text()      # its photo or logo (https or a kept picture), else its initials
    image_shape = Text(values=["round", "square"])   # round: a person; square: a company
    chips = Items("ref", "label", "image", "dashed")   # a linked record, small (its label, pressing opens it); one with no ref is a plain tag
    holds = True


class Sources(Component):
    """Sources, a numbered row each: its own heading “Sources · n” (“Sources · n stale”
    while any is stale), then each row #r<n>: its number, the title (a link with href) over “Kind · Public/Private” (untiered is
    Private), and a freshness dot at the right, good when fresh and warn when stale, its tip when it was read and is due again.
    Stale: now is past seen_at plus interval; never with an interval of 0 or none; with no seen_at, as stale says. A row whose href
    is a source's record id is anchored #src-<id>, once a page (a second Sources part never repeats an anchor); a Prose's [n] jumps
    there, but never numbers by these rows."""
    items = Items("name", "tier", "stale", "space", "href", "kind", "overdue", "seen_at", "interval", required=True)   # href: its title as a link (as Infobox's);


    # kind: its kind, said before Public or Private; overdue: days past its interval, said in the dot's tip (both used only with no
    # seen_at); seen_at: when it was last read (an ISO date or time); interval: how many seconds it holds before it must be read again


class Prose(Component):
    """A record page's prose (its lead and its titled sections): plain sentences; [label](<record id>) is a
    link to that record; ^n cites cites[n-1], the n-th source id of the Statement body's cites, never a Sources
    row's position. The Shell reads each cited id back as the reader (the records' own read); [n] links to that source (#src-<id>
    when the page's Sources anchors it, else its record) with an aria-label naming it, and stays plain text when the read gave
    nothing. With a title: a Public or Private chip after it, Public ONLY when cites is non-empty, every id reads back visible
    with tier public, and there are as many cites as the highest ^n; anything else (missing, hidden, a failed read, a count
    mismatch, no cites) is Private. The lead paragraph (no title) has no chip. A warn line names each cited source that is stale
    (now past its seen_at plus interval seconds; never with an interval of 0 or none) and when it was due; a stale citation is
    struck through. No text: nothing."""
    text = Text()      # the sentences; none: nothing drawn
    title = Text()     # a section's heading; none: the page's lead paragraph, no chip
    cites = Text()     # a read of the Statement body's cites (source ids, in order), or the ids written as one line; none: Private


class Actions(Component):
    """Open actions · n: ONE bordered box, a row an action: who's 22 px face, the action
    (a link to its record), “who · at” muted, a copy press on hover (its ref built from the action's record id, to), then a chip:
    proof (green, a link to proof_to) when done, the row struck through; else where it came from (src, a link to src_to) with
    the glyph its package declares (src_icon). No rows: nothing drawn."""
    items = Items("name", "to", "who", "at", "src", "src_to", "src_icon", "proof", "proof_to", "ref", required=True)   # to: the action's record id;
    # at: a time (said as every time is) or words (in 1–2 weeks); src_icon: a glyph of the Shell's icon set, play|mail (none or
    # unknown: play); ref: kept for the contract, never copied: the copy press is built from to alone
