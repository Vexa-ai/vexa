from pkg import Component, Items, Text


class Command(Component):
    """One press that makes a call on a Connection through the core's connection door, as the person, under their own Grant
    (POST /api/connections/<name>, e.g. start or stop a bot). The call and its args are the page's: each arg {name, value}, a
    value a page word or a field of the record or row. With ask, a text box comes first and its text is the arg ask names
    (placeholder: its hint). With when and among, it is drawn only while that value is one of among's words (split on |).
    The door's answer is said under it: sent, or what refused it. The page then follows the record as it changes."""
    label = Text(required=True)
    connection = Text(required=True)
    call = Text(required=True)
    args = Items("name", "value")
    ask = Text()
    placeholder = Text()
    when = Text()
    among = Text()
    link = Text(values=["about"])   # about: what the call made is linked About this page's record (as a plan's own send), as the person


class Statebar(Component):
    """A record's one bar under its title, by its state: which of its kids (each a State) is drawn is the record's state as the Shell
    reads it; its one press, and what it does (ask first, stop, start; a plan's send, switch, paste), is the Shell's per state. With no
    kids, the Shell's own states (the view catalog's bar.states)."""
    state = Text(required=True)
    connection = Text(required=True)
    stop = Text(required=True)
    key = Text()                     # its state, as the package says it (a State kid's key); with it, the kids alone say each state
    start = Text(required=True)
    args = Items("name", "value", "field")   # field: read from the sent record (a plan's bar, keys)
    since = Text()
    asked = Text()
    ended = Text()
    done = Text()
    url = Text()
    sub = Text()
    reason = Text()
    shut = Text()
    keys = Items("field", "value", "key", "within", "from")   # a planned record's bar: the record sent for it, its state as data
    fields = Items("prop", "field")
    follow = Text()
    joins = Items("key", "where")
    finds = Items("name", "kind", "by", "from")
    planned = Text()
    switch = Text()
    holds = True


class State(Component):
    """One state of a Statebar, in its own words: key (which state), tag, one (its line), more, go (its press), keep (beside a press
    that asks first), hint, steps (each a word; at: the one it is on), a plan's press words (act_send, act_on, act_off, act_paste);
    {t}, {asked} and {sub} in a text are the bar's clocks and its sub. Which press a state has and what it does is the Shell's, never a
    State's. Drawn only inside a Statebar."""
    key = Text(required=True)
    verb = Text()                    # with the bar's key: its press, one of ask, stop, start (the Shell's closed set)
    word = Text()                    # that verb's words, by key: ask remove; stop remove, cancel, try_again; start send_back, ask_again
    phase = Text()                   # waiting, in or ended: whether it is read again soon, and can be taken out
    tag = Text()
    tag_when = Text(values=["live"])
    one = Text()
    role = Text(values=["timer"])
    more = Text()
    go = Text()
    look = Text(values=["quiet", "sure", "black"])
    off = Text(values=["on", "busy"])
    keep = Text()
    keep_shown = Text(values=["on"])
    hint = Text()
    steps = Items("word")
    at = Text()
    busy_go = Text()
    busy_more = Text()
    busy_quiet = Text(values=["on"])
    refused_more = Text()
    main = Text(values=["on"])        # a plan's presses drawn dark
    act_send = Text()                 # a plan's press words: which presses a state has, and what each does, is the Shell's
    act_on = Text()
    act_off = Text()
    act_paste = Text()
    paste = Text()
    paste_go = Text()
    paste_bad = Text()


class Modelaccess(Component):
    """Personal model permission for one role and purpose. Reads settings only, displays cost and disclosure, and checks again on return from the connection page."""
    role = Text(required=True)
    purpose = Text(required=True)
    title = Text(required=True)
    checking = Text(required=True)
    unavailable = Text(required=True)
    missing = Text(required=True)
    disabled = Text(required=True)
    enabled = Text(required=True)
    settings = Text(required=True)
    profiles = Text(required=True)
    refresh = Text(required=True)
    notice = Text(required=True)
    timing = Text(required=True)
    rates = Items("model", "text", required=True)


class Live(Component):
    """One strip from the page record's open agent job (its rows read About the record, as the record's stream redraws them): Waiting
    for your agent; ● Updating: <said> while its beat is fresh; Agent stopped · Resume once a claimed job's beat is older than 90 s;
    its summary for 10 s once done; Agent couldn't finish · Retry when failed. Resume and Retry copy the job's own ref. No spinner, no age.
    look listen: the same job as an agent button (the Call page): ● Agent listening while claimed and its beat fresh, Agent
    stopped, last heard <its beat's time> · Resume once that beat is older than 90 s, else No agent listening · Ask agent to listen
    (copies target's listen ref). look watch: the same for an event feed (a feed record's page), watching and its watch ref.
    The strip (no look) names its job by title when it has one, so two jobs on one page never read as one agent in two states."""
    jobs = Items("stage", "beat", "said", "summary", "ref", "intent", "title")   # the record's agent jobs (title: what the job is, Recap this call; a ref as title is not said): stage waiting|claimed|done|failed|closed, beat RFC 3339 UTC, ref <ref_at>/<about>/<intent>; the open one (waiting, claimed) is drawn, else the first
    intent = Text(values=["update", "view", "write", "space", "listen", "watch"])   # only the jobs of this ref intent (those refCopy takes); none: any
    look = Text(values=["listen", "watch"])   # listen: the agent button for a call; watch: for an event feed; none: the strip
    target = Text()     # the record whose <ref_at>/<id>/<intent> every press copies (Ask, Resume, Retry); none: the page's own record, never the job's stored ref
    says = Items("value", "text", "press", "label", "mark")   # its words by the job's state (value, | split: waiting|updating|stopped|done|failed|none); text may hold {said} {summary} {title} {t} (the beat's time); press: again (the job's own intent ref) or ask (target's ref for this strip's intent), label its words; mark: on (the dot); no row or no text: hidden in that state
    skip = Text()   # intents (| split) this strip leaves out, to their own rows; none: every job


class Waits(Component):
    """What waits on someone, each with its options as presses (a record's page, a board): a wait not answered
    says what, on whom, since when and what it blocks, then one press per option (the first drawn as the main one) and a line
    for the person's own words; a press answers at once with an Undo, and when that runs out (or the page goes) an answer fact
    {wait, option, words, wkey} is written on the wait's record, as the person; wkey is <that record's id>/<the wait's id>, or the
    wkey the wait carries, so a job keyed by it finds the answer. An answered wait says the
    option picked, the words, who answered and when. key and name: the record a row is on, when not the page's own (a board)."""
    items = Items("id", "what", "on", "at", "options", "key", "name", "blocks", "why", "mark", "wkey", required=True)   # wkey: the wait's own, when it has one; options: [{label, answer}] or [label]; blocks: {kind, ref} it holds up; why: the line its queue gave it; mark: a tag beside it (the bottleneck, above)
    answers = Items("wait", "option", "words", "by", "who", "at")   # newest first; who: the answerer's name, when the read has it
    only = Text()     # only the waits on this one
    not_on = Text()   # only the waits on anyone but this one (waits on other agents)
    order = Text(values=["oldest", "given"])   # oldest: the longest waiting first; given: as the rows come (a queue's rank); else newest first
    answered = Text(values=["show", "hide", "only"])   # hide: answered waits are not drawn (the reader's own pile); only: those alone
    words = Text()    # split on |: Or say it|in your own words…|Answered|Undo|since|on|by|Blocks|Sent: it wakes and acts
    empty = Text()
    presses = Text(values=["off"])   # off: no option presses (waits on another agent, shown for the record)
    look = Text(values=["band"])     # band: the bottleneck alone, the oldest open wait that blocks something; older ones blocking nothing named under it
    band = Text()     # the band's words, split on |: Bottleneck now|On|you|waiting|since|asked by|Older but blocking nothing
    you = Text()      # the on value that is the reader: said as “you”
    pick = Text(values=["first"])   # band, first: the first row is the bottleneck as given (worked out elsewhere), not worked out here
    older = Items("what", "at")     # band, first: older waits that block nothing, named under it


class Checks(Component):
    """Definitions of done, each met or not: the newest row for a check counts (rows come newest first), with its source (a link
    when it is one) and when it was measured."""
    items = Items("check", "met", "source", "at", "owner", required=True)   # a row with an owner is a definition of done: Layer draws it
    look = Text(values=["links"])   # links: no mark, each check a link to its source (a page's outside links)
    words = Text()    # split on |: Met|Not met|measured
    empty = Text()


class Opens(Component):
    """Open items: each row an item still open, unless a closed row names its id; with whom it sits and since when."""
    items = Items("id", "item", "on", "at", required=True)
    closed = Items("id")
    empty = Text()
