"""Shell · what people see: the frame, the sidebar and every page, drawn from what installed packages declare. It
declares the components a page may name and the tools that keep a person's sidebar, and carries the code that reads the brain
and draws them. It declares two Types of its own, PanelPresence (where a person's panel is) and Contribution (what a package adds
to another package's list or page); every other it draws is another package's.

A component is added here when a package's View needs it, never ahead. The compiler writes them out as the JSON the panel reads
in the browser; that JSON is generated, never edited. How a component is written: pkg/components.py.

A person's sidebar state is theirs alone (ThePerson): one Collection they own, named Pins, at their own key `shell:pins`, made
by their first press (ui/sidebar.js startOps). On it:
    a pinned page        an `In` link from Pins to the page; unpinning ends the link
    the pins' order      the newest `pin_order` fact: {"order": [page ids]}; pins it does not name follow, as the core lists them
    entries hidden       the newest `unpinned` fact, the whole state: {"entries": ["<package>:<Type>", ...]}; shown again by
                         a newer fact that leaves the entry out
    the theme            the newest `theme` fact: {"theme": "light" | "dark" | "system"}; none means the system's
    their name for it    the newest `brand_name` fact: {"name": text, at most 60}, from Settings: the name {brand} goes by for them,
                         in the words and in the calls the catalog's brand part names (the meeting bot's name); blank or none: the
                         face's brand name, else the Shell's own words and the service's own default
    where it was saved   the newest `brand_name_saved` fact: {"name"}: the name the catalog's brand save calls last took
    what a chat shows    a `show` fact: {"page", "highlight"?, "label"?}, written by the chat (show_in_panel); an open panel
                         follows its Pins, opens that page and marks the record until the person moves
    the current group    the newest `current_group` fact: {"group": <id>}; it counts only while whoami still lists that group,
                         so membership is never copied, only read

    ui/sidebar.js     sidebar(): fixed entries, the current group's shown entries in layer order, the pins, then Settings
    ui/board.js       Board: records by stage, columns from the Type's Kind/2 base.flow
    ui/tally.js       Tally: counts and sums the core worked out, by stage or by when a move was made
    ui/words.js       reads the compiled words (contracts/words.json) and icons (contracts/icons.json); holds none
    ui/drawable.js    which records a page may draw: never substrate
    ui/when.js        how a time reads: UTC, day month year, formats from the compiled words
    ui/statements.js  whether a written sentence is still true; ui/sentences.js draws it, with the records behind it
    ui/boxes.js       one Box: an explanation, a table or a graph; ui/pages.js: concerns, ideas and what to do next around them
    ui/head.js        a record page's head, one row, and its facts as label and value rows (Fields)
    ui/compose.js     checks a page against the components and draws it, every value as text
    ui/intake.js      files the viewer picks become records in the page's own; ui/files.js reads them, in a thread of its own
    ui/presence.js    the panel says where it is (its PanelPresence) and opens what the person's chat asks (a show fact on Pins)
    ui/shell.css      how a drawn page looks, light and dark"""
from pkg import Package
from .models import contribution, panel_presence
from .views import frame, create, columns, thread, command, tree, lastcall, intake
from .views import navigation, colors, words
from .tools import pin

package = Package(
    "Shell", "3.3.8",
    uses={"Base": "^1.6.0"},
    serves="/",                 # the panel's address, written into its files by pkg
    files=["ui/host.html", "ui/*.js", "ui/*.css", "ui/icons/*.svg", "view.catalog.json", "CATALOG.md", "THIRD_PARTY.md"],
    provides=["view.catalog"],  # the one catalog of what a package's UI may say (pkg/catalog.py reads it by this role)
)
