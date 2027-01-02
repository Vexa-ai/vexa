"""What a guest of a Site is given: a page of it, the rows of one of its questions, words and sound, a picture; and when something is not as it was.

The questions are those that the maker of the Site said yes to, read from the Site at each asking: a guest names one and brings nothing of their own. Which
Node may be read the database decides, for a caller who came by the way called site. Which fields of it go out is decided here, and nowhere else."""

import hashlib
import html
import json

from core.api.changes.wait import wait_for_change
from core.api.connections import ask as services
from core.api.guests.mended import ids_in, is_id, mended, names_another
from core.api.guests.who import not_there, opened
from core.api.language.site import MOST_ROWS, OPENED
from core.api.nodes import asked, link_kinds, settings
from core.api.nodes import bytes as files
from core.api.nodes.find import find
from core.api.nodes.form import read_lines
from core.api.request.refusal import Refusal
from core.api.request.time_limit import WAIT_SECONDS
from core.api.request.transaction import as_caller

ORDER = {"at": "changed", "seq": "new"}
MOST_TIED, MOST_TIED_IN_ALL = 200, 1000         # Nodes at the end of one kind of link of one row, and of all links of one question
MOST_FACTS = 100                                # of one row, the newest
MOST_NAMED = 2000                               # ids in the texts of one answer that are looked up. Any more go without a name


# ---- a page

def page(guest, at=""):
    """* The page at this address: its HTML, the names of its questions, and which other addresses there are. An address may be the id of a Node of the Site.
    `told`: that they were here is noted, and the maker is told; the page says so to them."""
    with as_caller(guest.caller) as base:
        site = _site(base, guest)
        said, line = _place(base, site, at)
        name, text = said.get("name") or _name_of(line), said["html"].replace(OPENED, line.id if line else "")
        inside = _names(base, [name, text], {line.id: _name_of(line)} if line else {})
    in_html = {id: html.escape(name) for id, name in inside.items()}         # a name that anybody wrote is no HTML
    return {"site": site["name"], "name": mended(name, inside) or "", "html": mended(text, in_html) or "",
            "asks": sorted(said.get("asks", {})), "to": sorted(to for to in site["pages"] if not is_id(to)), "by": site.get("by", ""),
            **({"told": True} if opened(guest) else {})}


def _site(base, guest):
    """The text of the Site, for whoever may see it."""
    line = read_lines(base, [guest.caller.site], {"body": True}).get(guest.caller.site)
    if line is None: raise not_there()
    return json.loads(line.body)


def _place(base, site, at):
    """(what the Site says of this address, the Node when the address is one). Such a page is there only while its Node is in the Site."""
    line = None
    if is_id(at):
        line = read_lines(base, [at], {"body": {"fields": ["name", "title"]}}).get(at)
        if line is None: raise not_there()
    said = site["pages"].get(at) or line and site.get("opens", {}).get(line.kind)
    if not said or "html" not in said: raise not_there()
    return said, line


def _name_of(line):
    """What a Node is called, in a form that may stand inside [[ ]]."""
    body = json.loads(line.body) if line else {}
    name = body.get("name") or body.get("title")
    return _plain(name) if isinstance(name, str) else ""


def _plain(name):
    return " ".join("".join(" " if sign in "[]|<>" else sign for sign in name).split())


def _names(base, texts, known):
    """{id: name} of those named in these texts that are in the Site. known: some that are in it."""
    ids = sorted(ids_in(texts) - set(known))[:MOST_NAMED]
    lines = read_lines(base, ids, {"body": {"fields": ["name", "title"]}}) if ids else {}
    return {**known, **{id: _name_of(line) for id, line in lines.items()}}


# ---- the rows of a question

def ask(guest, at, name):
    """* The rows of this question of this page. A row has the fields that the question names, and nothing else of its Node. `cut`: there are more."""
    link_kinds.names(fresh=True)                      # asked for now: inside a reading no second one may be opened
    with as_caller(guest.caller) as base:
        said, line = _place(base, _site(base, guest), at)
        said = said.get("asks", {}).get(name)
        if said is None: raise not_there()
    most, cut = min(said.get("lim", 50), settings.value_of("page_most") - 1), False
    if "of" in said: ids = [line.id] if said["of"] == OPENED else said["of"] if isinstance(said["of"], list) else [said["of"]]
    else:
        found = find(guest.caller, kind=said["kind"], where=said.get("where"), order=_order(said), fields=[], most=most + 1)["nodes"]
        ids, cut = [node["id"] for node in found[:most]], len(found) > most
    with as_caller(guest.caller) as base: rows = _Asking(base).rows(ids[:MOST_ROWS], said)
    return {"rows": rows, **({"cut": True} if cut else {})}


def _order(said):
    order = said.get("order", "at")
    return ("" if said.get("desc", True) else "-") + ORDER.get(order, order)


class _Asking:
    """One question while it is answered, all of it in one reading."""

    def __init__(self, base):
        self.base, self.room = base, MOST_TIED_IN_ALL
        self.numbers = {name: number for number, name in link_kinds.names().items()}
        self.known = {}                                       # id -> name of every row: those are in the Site
        self.written = []                                     # (a row or a Fact, which fields of it somebody wrote)

    def rows(self, ids, said):
        wants = {"body": {"fields": [*said["fields"], "name", "title"]}}
        if "facts" in said: wants["facts"] = {"most": MOST_FACTS, "kinds": said["facts"]}
        lines = read_lines(self.base, ids, wants)
        rows = [self._row(lines[id], said) for id in ids if id in lines and lines[id].kind == said["kind"]]
        self._tie(rows, said.get("links", {}))
        inside = _names(self.base, [[said[name] for name in names] for said, names in self.written], self.known)
        for row in rows:
            for kind, facts in row.get("facts", {}).items(): row["facts"][kind] = [fact for fact in facts if not names_another(fact, inside)]
        for said, names in self.written: said.update(mended({name: said.pop(name) for name in names}, inside))
        return mended(rows, inside)

    def _row(self, line, said):
        body, self.known[line.id] = json.loads(line.body), _name_of(line)
        row = {"id": line.id, "at": line.at.isoformat(), **{field: body[field] for field in said["fields"] if body.get(field) is not None}}
        self.written.append((row, [name for name in row if name not in ("id", "at")]))
        if "facts" in said:
            told = [{**fact["body"], "written": fact["at"]} for fact in line.facts["lines"]]
            self.written += [(one, [*one]) for one in told]
            row["facts"] = {kind: [fact for fact in told if fact.get("kind") == kind] for kind in said["facts"]}
        return row

    def _tie(self, rows, links):
        """Puts into each row what is tied to it, and one level deeper what is tied to that. A link that no installed Package names any more ties nothing."""
        ids = list(dict.fromkeys(row["id"] for row in rows))
        for name, said in links.items():
            number, of_kind = self.numbers.get(said["link"]), {"kinds": [said["kind"]]} if "kind" in said else {}
            ends = read_lines(self.base, ids, {"links": {"kind": number, "most": MOST_TIED + 1, **of_kind}}) if number and ids else {}
            ends = {id: [link["id"] for link in line.links["lines"] if link["way"] == said["dir"] and link["readable"] and not link["ended"]]
                    for id, line in ends.items()}
            nodes = read_lines(self.base, list({end for some in ends.values() for end in some}), {"body": {"fields": [*said["fields"], "name", "title"]}})
            named = self._names(ids, number, said) if said.get("names") and number and ids else {}
            deeper = []
            for row in rows:
                tied = [nodes[end] for end in ends.get(row["id"], ()) if end in nodes]
                given = tied[:min(MOST_TIED, self.room)]
                if len(given) < len(tied): row["cut"] = True
                self.room -= len(given)
                row[name] = [self._row(line, said) for line in given]
                deeper += row[name]
                row[name] = row[name] + _others(named.get(row["id"], ()), tied)
            if "links" in said: self._tie(deeper, said["links"])

    def _names(self, ids, number, said):
        """{id: the names at the other end}, of what need not be in the Site."""
        named = {}
        asks = (ids, number, said["dir"], said["kind"], MOST_TIED)
        for node, name in self.base.execute("SELECT node, name FROM core_names_linked(%s::uuid[], %s::smallint, %s, %s, %s)", asks):
            named.setdefault(node, []).append(name)
        return named


def _others(names, tied):
    """The names of those that are not rows already. Two of one name are two."""
    left = list(names)
    for line in tied:
        name = json.loads(line.body).get("name")
        if name in left: left.remove(name)
    return [{"name": name} for name in left]


# ---- what lies at a service, and pictures

def about(guest, node, name, after=None, limit=None):
    """* What was said there: a part of a list, and of each line only the fields that the Site names."""
    said = _call(guest, node, name)
    if "pick" not in said: raise not_there()
    given = services.ask_about(guest.caller, node, said.get("call", name), {"pick": said["pick"], "after": after, "limit": limit})
    return {**given, "items": [{field: line[field] for field in said["fields"] if field in line} for line in given["items"] if isinstance(line, dict)]}


def play(guest, node, name, start=None, file=None):
    """* Its sound, while the maker of the Site is who it belongs to. A stream of words is not given: nothing cuts its lines."""
    if "pick" in _call(guest, node, name): raise not_there()
    return services.play_about(guest.caller, node, name, start, file)


def _call(guest, node, name):
    """What the Site lets out of this call for a Node of this Kind."""
    node = asked.id_of(node, "node")
    with as_caller(guest.caller) as base:
        opens, line = _site(base, guest).get("opens", {}), read_lines(base, [node], {}).get(node)
    said = opens.get(line.kind, {}).get("calls", {}).get(name) if line else None
    if said is None: raise not_there()
    return said


def picture(guest, id):
    """* A picture that is in the Site. Any other file, and any other Node, is not there."""
    try: file = files.get_bytes(guest.caller, id)
    except Refusal as no: raise not_there() if no.status == 404 else no              # not a word more than about anything else that is not there
    type = file.type.split(";")[0].strip().lower()
    if type not in files.SHOWN: raise not_there()
    return file._replace(type=type)


# ---- when to look again

def wait(guest, since=None):
    """* Another `n` than `since`, as soon as something in the Site, or something it lies in, is not as it was. What it was is said nowhere.
    None: it is there no more, or has taken the place of the one before."""
    def news():
        with as_caller(guest.caller) as base: return next(iter(base.execute("SELECT nodes, number FROM core_site_news()")), None)

    def look():
        now = news()
        if now is None: return {"n": None}
        return {"n": _mark(now)} if _mark(now) != since else None
    first = news()
    if first is None: raise not_there()
    return {"n": _mark(first)} if _mark(first) != since else wait_for_change(first.nodes, WAIT_SECONDS, look).otherwise({"n": since})


def _mark(news):
    """The number itself counts what is written in the whole Brain, so no guest is told it. Nobody guesses it back: they do not know all the ids that go in."""
    return hashlib.sha256(json.dumps([news.number, *sorted(news.nodes)]).encode()).hexdigest()[:24]
