from pkg import Component, Items, Text


class Columns(Component):
    """Parts of a page side by side, its kids Column, one under the other where there is no room; a column that draws nothing
    leaves its room to the others."""
    holds = True


class Column(Component):
    """A column of Columns, its sections a card each. wide: the main one."""
    wide = Text(values=["on"])
    holds = True


class Steps(Component):
    """Work that comes in parts, each part ticked once it is there: label, and value (a list read, a number or a text) that is
    done when it holds something; a list or a number says how many."""
    items = Items("label", "value", required=True)


class Strip(Component):
    """One line of counts over a list, each with its word and, when it has one, a link: 3 working · 1 stuck · 5 waiting. The host
    works them out (an Entry's view summary) and stores nothing; a count it could not read whole ends in +. tone bad: a count that
    needs a look, drawn with a red dot while it is more than 0."""
    items = Items("label", "count", "href", "tone", required=True)


class Switches(Component):
    """A list of switches, each item on or off. A press calls the declared tool as the viewer: args are the page's
    own (each {name, value}), each name in empty sent as [], the item's key in a one-item list in the arg on names when it is
    switched on, in the arg off names when it is switched off, the other of the two []. Refused, the switch goes back. An item with
    fixed on is drawn and never pressed; note is its tooltip."""
    items = Items("key", "label", "on", "fixed", required=True)
    tool = Text(required=True)
    on = Text(required=True)
    off = Text(required=True)
    args = Items("name", "value")
    empty = Text()
    note = Text()


class Figures(Component):
    """A row of big numbers, each with a small label under it."""
    holds = True


class Figure(Component):
    """One big number over its label, worked out from rows. take newest: the field of the first row that holds one (rows come newest first), as a
    date when format is date (a value that is no date: the missing mark); take count: the rows whose past field is before now
    and whose out field (“field=v|v”) is none of those values, counted again each minute against the clock. No value: the
    missing mark; a count of none is 0."""
    label = Text(required=True)
    rows = Items("key", open=True)
    take = Text(values=["newest", "count"], required=True)
    field = Text()
    format = Text(values=["date"])   # date: “15 Dec”
    past = Text()
    out = Text()


class Progress(Component):
    """One line over a list, at a page's top: how many rows are done of those not left out, the next open row by order (and when
    it should be finished), and how long ago the newest of another list's at was. It counts only the rows the page read."""
    rows = Items("key", "name", "stage", "order", "finish_by", required=True)
    done = Text()      # the stage that counts done; default done
    out = Text()       # stages left out of the count, comma-separated; default dropped
    updated = Items("at")   # the list whose newest at says when it last changed (a log)


class Sourced(Component):
    """Numbers read from somewhere else, each said with where it came from and how long ago, and a check of one of them against
    our own value, worked out here and never stored. rows: the reads, newest first (source, at, error, and the fields items
    name); only the newest counts. A read with an error, or with no source or no at, shows Can't check and the error, never a
    number: no number is drawn without its source. The check compares the newest read's field compare (in cents) with ledger,
    our value (ledger_per of its units a cent, 100 when a unit is a hundredth of a cent; default 1): agrees within one cent,
    else the read's source is higher or lower by how much; Can't check and why when there is no read, it failed, it is older
    than stale hours (default 24), or there is no ledger.
    The ledger may instead be adds minus takes, each a sum read ({sum, counted, skipped}); a sum that skipped records whose
    field is no number is never taken for the whole: Can't check, N records without a number (or skipped, the package's words).
    The core leaves out what the person may not see, so a sum the host marks not whole (the person is not one of its group's
    members) is never taken for the whole either: Can't check, only that group's members see every record.
    No compare: no check line. as cents: in cents, said with unit before it (unit $: $12.34); as number or text: as it is."""
    items = Items("label", "field", "as", required=True)
    rows = Items("source", "at", "error", open=True)
    compare = Text()      # the read's field the check compares, in cents
    ledger = Text()       # our own value for it: a number, or none and adds/takes
    adds = Items("sum", "skipped", open=True)    # sums (a View's total(...) reads) added up to make the ledger
    takes = Items("sum", "skipped", open=True)   # sums taken away from it
    ledger_per = Text()   # ledger units a cent; default 1
    stale = Text()        # hours after which a read is too old to check; default 24
    skipped = Text()      # what N skipped records are, in the package's words: “{n} items still open”; default the Shell's
    unit = Text()   # before a cents value and a diff: $


class Checklist(Component):
    """Lines a person reads down, each in full: a dot by its stage, its title, a grey note under it, and on the right what is
    still owed. A done line says its stage's word; an open one “due HH:MM”, or “HH:MM · late” in plum once that time has
    passed (against the clock, so it can't go stale), or none when it has no time. group heads a run of lines; at puts a time
    on the left (a feed: newest first, as the rows come)."""
    items = Items("key", "group", "title", "note", "stage", "due", "at", "order", "size", "next", "who", required=True)   # order: lines by it, low first, none last; size: what is left, before its due; next: a line under the note
    words = Text()   # the stage's words: done=Met|working=Partly
    tones = Text()   # the stage's dot: done=good|working=wait|waiting=off (good, wait, going, bad, off)
    done = Text()    # the stage that is done; default done
    out = Text()     # stages left out, comma-separated; default dropped (as Progress)
    more = Text()    # due|late|no time: the words for an open line's right side; default “due {t}”, “{t} · late”, nothing
    size = Text()    # an open line's size before its due: “{v} min”; none, the bare value
    next = Text()    # the next-move line: “Next: {v}”; none, the bare value
    look = Text(values=["short"])   # short: each line its order, its title and one grey line, who · what is owed; no note, no next (a phone's list)
    fold = Text()    # a line's group is the part of its title before this (“Data · Feeds” with “ · ”: Data); its lines run together, in the order their groups first come
    empty = Text()


class Timeline(Component):
    """Bars over time, one row a lane, that cannot go stale. at is the server's last write on the item: a going one starts at it
    (its real start) and, past its planned end, is late and runs to now, growing as the page stays open; a done one ends at it
    (its real finish); one not begun keeps its planned starts and ends. A line marks now. When the newest at among the items and
    updated is older than stale minutes (default 20), a line at the top says nobody has updated it. No time at all: counted apart."""
    items = Items("key", "lane", "label", "starts", "ends", "crit", "done", "off", "going", "at", "short", required=True)   # short: the few words on its bar (else the title's first four after a “Who:”); the title is on hover   # crit, done, going: on, Yes, done or running marks it; off: on or dropped leaves it out
    updated = Items("key", "at")   # other writes that count as an update: the plan's pieces, its log
    also = Items("key", "at")      # a second such list
    stale = Text()   # minutes without a write before the top line shows; default 20
    ahead = Text()   # minutes the window looks past now (default 75; 0: from the first start to the last end): a job after it is its time at the right edge
    behind = Text()  # minutes it looks back before now (default 15): the jobs ended before it are listed under the lane's name; past two hours ahead (or ahead 0) the done ones join them, so the rows hold open work
    zooms = Text()   # “Next hour=15,75|Today=60,600|Whole plan=0,0”: buttons, each its minutes behind and ahead of now; the first is the start
    fold = Text()    # a lane is the part of its name before this (“Core · review” with “ · ”: Core); the whole name on hover
    top = Text()     # lanes drawn first, “|” between; a planned job of theirs past its start waits on them (amber ●), and their name says so
    rows = Text()    # rows a lane may take (default 3); the jobs past them gather into one span a run, open for each
    slide = Text()   # on: a planned job whose start has passed with no begin is drawn from now, its length kept, and late; a who's jobs planned back to back stay a chain: pushed when the one before runs late, pulled to now when it finished early
    words = Text()   # now|without a time|nobody has updated this for {n} min|late|done|running|planned|waiting: each bar says its state (planned dashed, running ▸, done ✓ struck, late ! hatched, waiting ● amber); a who's overlapping jobs stack in rows of its lane
    empty = Text()


class Kv(Component):
    """Labels and their values, one per line; a row naming its field says its value in the page's words. dense: rows with no
    value are left out."""
    rows = Items("label", "value", "field", "as", "href", "at", "note", "none", "none_if", "read", "share", "out_of", "low", "low_min", "low_pct", "opens", "references", required=True)   # as names: “Name — role (source)” lines, the name bold and the source on hover; href: an https pattern with {value} (a mail thread's address), the value put in it encoded; read <source> (or <Kind>:<source>, the kind not read): the value is when that source was last read, the last run of every Automation with a step that requests that connection (their run facts), missing when there is none or one was not ok, its error on hover; none, none_if: with no value, while none_if reads 0, the row says none (No bot yet: there were none, not unknown); note: what the value leaves out, shown on hover; as: count, a number 1,140 (0: no row); link, an https page or an email as a link; lines, a list a line each; clock, seconds read 23:28; date, a time read 10 Dec (its year when not this one); at: a call's row opens it at that second
    # share “{n} of {of} ({p}%)” (the page's words): the value, a count, as a part of out_of, a count; low (the page's words), low_min and
    # low_pct: a line under it when out_of is at least low_min and the value under low_pct percent of it. Computed when drawn, written nowhere
    # opens: a record's id; the row's value, when it has one, is a link to that record's page (Last met opens the call)
    dense = Text(values=["on"])
    missing = Text()   # what a row with no value says instead of the missing mark (Can't check); a count of 0 then reads 0
