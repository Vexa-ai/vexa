from pkg import Component, Items, Text


# ── View · what a page may be made of ──────────────────────────────────────────────────────────────────────────────────────
class Frame(Component):
    """A page: its title, a small line above it, and what it holds. alt is its title when the record has none (a meeting's code);
    state, the record's state under the title (a green dot while it is active, grey while it is on its way); meta, more small
    values on that line, each in the Type's words when it names its field; words, those words (the host fills them from the
    Type's list view). A command with no ask the frame holds is drawn in its head, at the right."""
    title = Text(required=True)
    eyebrow = Text()
    alt = Text()
    state = Text()
    ahead = Text()        # with passed and passed_from: a time; an hour after it, a state among passed_from reads passed (Scheduled, never recorded)
    passed = Text()
    passed_from = Text()
    meta = Items("value", "field", "as", "from")   # as: clock, a number of seconds read 13:36; span, from `from` to value as a clock (not after a clock); joined, after the one before it with a dot
    words = Items("field", "value", "word", "mark")   # mark: on|going, from the Type view's marks (the head's dot)
    people = Text()                       # the host's, from the Type's list view: who was in it, asked on this connection call
    people_args = Text()                  # that call's arguments, the record's own values
    people_of = Text()                    # the host's: the record's id; a name that is a Person linked to it opens that Person
    quiet = Text()                        # the host's: a call in a live state past its limit (view.live.within), “No word since …”: no bar, no Live
    look = Text(values=["article"])       # article: the title in a serif face over a thin rule, section heads serif with a rule under them (an encyclopedia page); the body keeps the Shell's face
    solo = Text(values=["on"])            # one column: nothing goes to the rail
    board = Text(values=["on"])           # on: its kids side by side, a column each (a Flow list drawn as a board)
    lede = Text()                         # a line under the title: what the page is for
    add = Text()                          # a list's add, at the head's right (TablePage “+ Add person”): its words
    add_ref = Text()                      # what it copies for the person's agent: <ref_at>/<the list>/new
    up = Items("key", "name", "kind")     # the record it lives in (a page's space): the path goes through it, Spaces › Project X › the page
    tabs = Items("label", "href", open=True)   # links under the title that narrow the page (a board's owners): each {label, href, count, on}
    parts = Items("label", "href", open=True)  # the host's: a primitive's parts: under its title a switch of the lists folded under it, each {label, href, on}
    image = Text()        # the record's photo or logo url (https): drawn at 88 left of the title, else its initials
    image_shape = Text(values=["round", "square"])   # round: a person; square: a company
    image_field = Text()  # the field it is kept in (photo, logo): its source in <field>_src
    image_words = Text()  # the change press's words, split on |: Change photo|Photo|Paste an image link|Source|Ask your agent…|Remove photo|Cancel|Save
    image_srcs = Text()   # the sources it may come from, in page words: linkedin=LinkedIn|google=Google|site=Company site|other=Other
    image_ask = Text()    # the request for the person's agent, copied: {name} the title, {with} image_with
    image_with = Text()   # their company, a company's domain
    up_link = Text()      # a link code (151, Parent): the host walks it outward from the record, and up is that path, the top first
    chip_words = Text()   # a session's state chip beside the title, its words split on |: waits on you|working|idle|finished
    chip_waits = Items("id", "on", "at")   # its waits: one on chip_on still unanswered makes it “waits on you”
    chip_answers = Items("wait", "at")
    chip_seen = Items("at")   # more of its facts: the newest of all says working (under 15 min) or idle
    chip_on = Text()
    holds = True


class Section(Component):
    """A titled part of a page. quiet: not drawn while all it holds is empty."""
    title = Text(required=True)
    quiet = Text(values=["on"])
    look = Text(values=["plain", "bare", "note", "compact"])   # note: a card that stands out, what to do first; plain: no card, its title small and capitalised; bare: no card and no title
    count = Text()   # a number after the title (a board column's cards), or a list: its rows counted
    more = Text()       # with more_href: a link at the title's right to the whole list
    more_href = Text()
    when = Text()    # with among: drawn only while this value is one of among's words (split on |), as Command's
    among = Text()
    but = Text()     # with when: not drawn while this value is one of but's words (split on |); any other value, an empty one too, draws it (a call's sections after it: not live)
    unless = Text()  # a list read: not drawn once it holds a row (the after-call steps, gone once a recap is written)
    recent = Text()  # a time: drawn only within three hours after it (work that follows a call's end, not every old call)
    ahead = Text()   # a time: drawn only until an hour after it (a call's prep)
    behind = Text()  # a time: drawn only from an hour after it (a call that passed)
    until = Text()   # a value: drawn only until it holds something (a call's prep request, gone once a brief is asked)
    once = Text()    # a list read: drawn only once it holds a row (Recap again, after a recap is written); unless's opposite
    side = Text(values=["on"])   # on: in the frame's side column, whatever it holds (a wiki page's Who can see this)
    fold = Text(values=["on", "open"])   # on: folded to its title and count, a press unfolds it (a board's Lost · n); open: the same press, starting open. The person's last press on it is kept for the page however often it is drawn again
    id = Text()   # its anchor on the page: a more_href of “#<id>” opens it, folded or not, and scrolls to it
    holds = True


class Moves(Component):
    """The page's record's moves in its Flow, as buttons (a done or reopen press on its own page); a move that needs an approval
    is not drawn. labels: page words, the move's name then its word, split on | and = (finish=Mark done|reopen=Reopen).
    With why, one press instead: a popover to any other stage (stages, in page words), with why it
    moved (required) and the call and moment that caused it, written as the person: the stage, a moved fact, the call linked."""
    kind = Text(required=True)
    stage = Text(required=True)
    labels = Text()
    why = Text()      # the popover's words, split on |: press|Move to|Why|its placeholder|From a call|None|m:ss|Cancel|Move
    stages = Text()   # every stage it may go to, in page words: lead=Lead|discovery=Discovery
    calls = Text()    # the Type of the calls it may come from: Meeting
    stepper = Text(values=["on"])   # on: the stages in a row above the press, its own marked; a press on another opens Move set to it


class Adopt(Component):
    """A value an agent suggests for one of the page's record's fields (Suggested title · Use it): the
    suggestion, said after its text, and one press that writes it to the field as the person. Not drawn once they match."""
    text = Text(required=True)       # what it is: Suggested title
    label = Text(required=True)      # the press: Use it
    field = Text(required=True)      # the field it writes: title
    value = Text()                   # the suggestion
    current = Text()                 # the field's value now: nothing is drawn when it already says the suggestion
    only = Text()                    # drawn only while the field says this (Back to draft, on a final document)
    bare = Text(values=["on"])       # the press alone, in the page's head (Mark final), not a suggestion line


class Edit(Component):
    """The person edits one text field of the page's record in place (a wiki page's summary): a press in the head opens it,
    Save writes it as the person with a fact saying what it was before, so History can show it and Undo puts it back.
    history: the record's edits, newest first; the newest one's prev is what Undo restores."""
    label = Text(required=True)      # the press: Edit
    field = Text(required=True)      # the field it writes: summary
    value = Text()                   # the field's value now
    save = Text(required=True)       # Save
    cancel = Text(required=True)     # Cancel
    undo = Text()                    # Undo last edit
    why = Text(required=True)        # what the edit fact says it was: Edited by you
    undone = Text()                  # what an undo's fact says: Undid an edit
    shown = Text()                   # what undoing a hidden line says: Showed a line again
    touch = Text()                   # with a hidden line's Undo: the field set to its key, so the record's Updated moves
    body = Text(values=["on"])       # on: the field is the page's long text (a doc's): edited where the text is drawn, a tall box
    history = Items("prev", "what", "of")   # newest first; what: edited or hidden (Undo shows a hidden line again), of: that line
