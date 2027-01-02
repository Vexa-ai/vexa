"""What a Site may say: the pages its maker said yes to, and the questions that stand on them. core/api/guests asks those, and a guest can only name one.

    {"kind": "Site", "name", "by", "pages": {address: {"name", "html", "asks": {name: question}}}, "opens": {Kind: {"html", "asks", "calls"}}}

question: {"kind", "fields", "of" | "where", "order", "desc", "lim", "facts", "links": {name: {"link", "dir", "fields", "kind", "names", "links"}}}"""

import re

from core.api.language import check_value as form
from core.api.language.condition import check_as_it_is
from core.api.language.links import SAY_WHO_MAY, TIES

MOST_ASKS, MOST_ROWS, MOST_LINKS = 12, 100, 4             # questions of a page; rows of a question; kinds of link at a row, and as many below them
HTML_IN = {"pages", "opens"}                              # its fields with HTML in them: this Kind is the Brain's own, and no Package describes it
OPENED = "{of}"                                           # in `opens`: the id of the Node that is opened
OF_A_ROW = ("id", "at", "facts", "cut")                   # words of an answer, so no field and no link is called so


def check_site(body):
    """* What is wrong with it."""
    return form.looked_through(body, lambda place: _site(body, place))


# ---- the parts of a question

def _field(said, place):
    form.field(said, place)
    if said in OF_A_ROW: place.say("is a word of the answer itself")


def _link(said, place):
    form.link(said, place)
    if said in (*SAY_WHO_MAY, "shown_in"): place.say("tells who may do what, and no guest is told that")


def _of(said, place):
    if said != OPENED: form.list_of(_id, most=MOST_ROWS)(said if isinstance(said, list) else [said], place)


_id = form.text_like(form.ID, "an id")
_name = form.text_like(re.compile(r"[a-z][a-z0-9_-]{0,63}"), "a name in small letters")
_order = form.text_like(re.compile(r"at|seq|record\.%s" % form.FIELD.pattern), "at, seq or record.<field>")
_fields = form.list_of(_field, most=form.MOST_IN_ONE)


def _links(deeper):
    """Those of a row; with `deeper`, each of them may have its own, and those have none."""
    more = {"links": _links(False)} if deeper else {}
    each = form.object_of({"link": _link, "dir": form.way, "fields": _fields}, {"kind": form.kind, "names": form.true, **more})

    def check(said, place):
        if not isinstance(said, dict): return place.say("is an object")
        if len(said) > MOST_LINKS: place.say("has at most %d kinds of link" % MOST_LINKS)
        for name, one in said.items():
            _field(name, place.at(name))
            each(one, place.at(name))
            if isinstance(one, dict) and "names" in one and ("kind" not in one or one.get("link") in TIES):
                place.at(name).say("names are given of one Kind, at a link that a Package brought")
    return check


_parts = form.object_of({"kind": form.kind, "fields": _fields}, {
    "of": _of, "facts": form.list_of(form.word, most=20), "where": check_as_it_is, "order": _order, "desc": form.yes_or_no, "lim": form.number_from(1, MOST_ROWS),
    "links": _links(True)})


def _question(said, place):
    _parts(said, place)
    if not isinstance(said, dict): return
    if said.get("of") == OPENED and not place.where.startswith("opens."): place.say("is of what is opened, and here nothing is")
    if "of" in said and {"where", "order", "desc", "lim"} & said.keys():
        place.say("is of these Nodes, so it searches nothing: leave out where, order, desc and lim")
    links = said.get("links") if isinstance(said.get("links"), dict) else {}
    taken = said["fields"][:form.MOST_IN_ONE] if isinstance(said.get("fields"), list) else []
    for name in links:
        if name in taken: place.at("links").say("%s is a field already" % str(name)[:64])
    deeper = [one["links"] for one in links.values() if isinstance(one, dict) and isinstance(one.get("links"), dict)]
    if sum(map(len, deeper)) > MOST_LINKS:
        place.at("links").say("has at most %d kinds of link inside others" % MOST_LINKS)


# ---- the whole

def _by_name(name, check, most=None):
    """An object whose names are free."""
    def look(said, place):
        if not isinstance(said, dict): return place.say("is an object")
        if most and len(said) > most: place.say("has at most %d of them" % most)
        for one, inner in said.items():
            name(one, place.at(one))
            check(inner, place.at(one))
    return look


def _opened_kind(said, place):
    form.kind(said, place)
    if said == "Connection": place.say("asks a service, and no guest does")


_asks = _by_name(_name, _question, MOST_ASKS)
_html = form.text_of(0, 1 << 24)                                                      # how long a whole Node may be, the database says
_address = form.text_like(re.compile(r"(?:[a-z0-9][a-z0-9-]{0,63})?"), "small letters, digits and -, or empty for the first page")   # an id is one too
_pick = form.text_like(re.compile(r"(/[A-Za-z0-9_]{1,64}){1,4}"), "a path such as /segments")
_call = form.object_of({}, {"call": form.text_like(form.CALL, "the name of a call"), "pick": _pick, "fields": form.list_of(form.field, most=20)})


def _whole_call(said, place):
    """A list, of which some fields go out; or a file, and then nothing is said of it. `call`: what the service is asked, when this name is another."""
    _call(said, place)
    if isinstance(said, dict) and ("pick" in said) != ("fields" in said):
        place.say("says both which list and which of its fields, or neither: then it is a file")
    elif isinstance(said, dict) and "call" in said and "pick" not in said: place.say("is a file, and that is asked by its own name")


_pages = _by_name(_address, form.object_of({"name": form.text_of(0, 200), "html": _html}, {"asks": _asks}), 200)
_calls = _by_name(form.text_like(form.CALL, "the name of a call"), _whole_call, 10)
_opens = _by_name(_opened_kind, form.object_of({}, {"html": _html, "asks": _asks, "calls": _calls}), 50)
_site = form.object_of({"kind": form.one_of("Site"), "name": form.text_of(1, 200), "pages": _pages}, {"by": form.text_of(0, 200), "opens": _opens})
