from pkg import Component, Items, Text


class Lastcall(Component):
    """Last call: one card, the whole of it a link to the call (to): its icon, the title bold, when muted; then
    a quote a line (two at most), “who, m:ss” muted after it. No title and no quotes: nothing drawn."""
    title = Text()
    at = Text()      # when the call was: a time, said as every time is
    to = Text()      # the call's record id
    icon = Text()    # a glyph of the Shell's icon set the package declares (none or unknown: camera)
    quotes = Items("text", "who", "at")   # at: the second in the call (or m:ss)


class People(Component):
    """A record's aside: people, a box of rows: “<title> · n”, each a 32 px round avatar (image, else initials),
    the name bold over a muted sub, the row a link to the record. No items: nothing drawn."""
    title = Text(required=True)     # Also at Example Ltd
    items = Items("name", "sub", "to", "image", required=True)   # to: a record id or https page (as Page.facts' to)


class Links(Component):
    """A record's aside: a heading, then one paragraph of links separated by “ · ” (Part of, Wiki, Linked from);
    a missing one (no record yet) muted, not a link; sub its tooltip; query (a name to a value or a read's field, 8 at most) URL-encoded
    after its address, which a query never moves, and a pair not there makes no link. No items: nothing drawn."""
    title = Text(required=True)     # Part of
    items = Items("name", "to", "sub", "missing", "query", required=True)   # missing (on): no record yet; query: {name: value}


class Note(Component):
    """A record's private note: “Only you” and a muted “nobody else sees this”, the note as a paragraph,
    else a muted “Add a note…” with a dashed underline. A press opens a box with Save and Cancel; Save writes a new record of the
    Type write, About this one (as Addfact's node), with text and at (at most 2000 characters, the note Type's own max, refused past that). An old note is
    never changed or removed. note is the reader's own: the newest of the notes the reader wrote (owner-only), never another
    person's, so a View gives it from the reader's own notes and nothing else."""
    note = Text()                   # the newest of the reader's own notes (owner-only), never another person's; none: Add a note…
    at = Text()                     # when it was written (RFC 3339), its tooltip
    write = Text(required=True)     # the Type a new note is written as: Note


# named Text on the page; declared after every Text() prop above, since the class name then stands for the component
class Text(Component):
    """Long text written in markdown (headings, paragraphs, lists, tables, links, code), read in full. With items instead of value:
    rows as prose, an article's sections: each row a heading (h2, h3 at depth 2) with its anchor, then its text, in order."""
    value = Text()         # the text; or items. A live value in it, {{read:<record id>/<field>}}, is that field's value now, read
                           # from the record when drawn, dotted underline, its hover says when and from where
    items = Items("key", "title", "text", "anchor", "depth", "order")   # key: its record; anchor: shell-s-<anchor>, where Contents links; depth 1 or 2
    order_by = Text()      # items: a row field holding a number, smallest first (order); none: as they come
    empty = Text()         # items: what none says
    look = Text(values=["note", "quote"])   # note: a hatnote, italic and muted, set in (For X, see Y); quote: words someone said, set off by a rule
    cite = Text()          # set (a doc's template): each [n] is a link to its source, and a paragraph or point with none is marked uncited
    cites = Items("n", "title", "url", "src", "at")   # the sources: url a public page; src and at a call and its second
    uncited = Text()       # what an uncited line says on hover: No source yet
    create = Text()        # a [[Title]] with no id names a record not written yet, drawn red; with create (a Type: Article) a press makes one
                           # of that Type named Title, as the person, and opens it; with none it is red text only
    create_link = Text()   # a link code from the made record to the page's own (103, About); none: no link
    create_dir = Text()    # out: that link goes from the page's own record to the made one (LinksTo, an article to the article it names)
    cite_to = Text()       # list: every [n] jumps to its line in the page's Citations (#r<n>), not to its source
