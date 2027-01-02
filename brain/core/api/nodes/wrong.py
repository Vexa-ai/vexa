"""A text that could not work, or is not safe to show, is refused when it is written, and not when somebody needs it.

HTML that is kept loads nothing from outside: an address there would learn who opened the page, and when. And it holds no frame, which could show somebody
else's page as ours. A link that a person presses loads nothing by itself, and stays. The page that shows the text forbids both once more; here whoever
writes it is told at once, and where."""

import json
import re
from html.parser import HTMLParser
from itertools import chain

from core.api.language.automation import check_automation, over_settings
from core.api.language.check_value import MOST_TOLD
from core.api.language.mapping import check_mapping
from core.api.language.site import HTML_IN, check_site
from core.api.language.tool import check_tool
from core.api.nodes import link_kinds, settings
from core.api.nodes.asked import as_json, refuse
from core.api.nodes.form import read_lines
from core.api.request.refusal import Refusal


# ---- one text, before it is kept

def refuse_wrong(base, body, node=None, within=None):
    """The body of a Node that is about to be kept. node: which one it is, None for a new one; within: where a new one will lie."""
    refuse_unworkable(body, lambda kind: required_of(base, kind))
    if any("<" in said for said in _texts_in(body)):            # only then can there be HTML in it
        rows = base.execute("SELECT html FROM core_kind_for(%s, %s, %s)", (node, body.get("kind") or "", within))
        refuse_unsafe(body, html_of(body.get("kind"), rows))


def refuse_unworkable(body, required, brought=None, **which):
    """An Automation, a Tool, a Mapping or a Site that could never work. required: gives for the name of a Kind the fields it requires. brought: {key: value} of the Settings
    that come with it, for those are not in force yet. which: what names the text to the caller, when there are many."""
    kind = body.get("kind")
    if kind is not None and not isinstance(kind, str):
        raise refuse("the kind of a Node is a text")
    if kind == "Tool":
        wrong = check_tool(body, shared=False, required_of=required)       # whether others get it is asked once it is written, below
    else:
        wrong = {"Automation": check_automation, "Mapping": check_mapping, "Site": check_site}.get(kind, lambda body: [])(body)
        if not wrong and kind in ("Automation", "Mapping"):
            wrong = over_settings(body, {**settings.values(), **(brought or {})})
    if wrong:
        raise Refusal(422, "could_not_work", "This %s could not work as it is written." % kind, wrong=wrong, **which)


def refuse_unsafe(body, html_fields, **which):
    """A field its Kind calls HTML that loads from outside or holds a frame."""
    wrong = [{"where": "%s, %s" % (field, found["where"]), "why": found["why"]}
             for field in sorted(html_fields) for text in _texts_in(body.get(field)) for found in unsafe_in(text)][:MOST_TOLD]
    if wrong:
        raise Refusal(422, "not_safe", "A page kept here loads nothing from outside and holds no other page.", wrong=wrong, **which)


def required_of(base, kind):
    """The fields that a Kind in force requires."""
    return required_by(base.execute("SELECT refuses, form FROM core_kind_named(%s)", (kind,)))


def required_by(descriptions):
    """The fields that all these descriptions of one Kind require. descriptions: [(does it refuse what does not fit, its text)]. Which one will hold is known
    only where the Node lies, so what one of them lets pass is not refused before."""
    each = [_required_in(form.get("fields")) if refuses else set() for refuses, form in descriptions]
    return set.intersection(*each) if each else set()


def _required_in(fields):
    return {name for name, field in fields.items() if isinstance(field, dict) and field.get("required") is True} if isinstance(fields, dict) else set()


def html_of(kind, rows):
    """The fields with HTML in them: those that at least one description of the Kind calls so. rows: as core_kind_for and core_kind_named give them."""
    return {field for row in rows for field in row.html or ()} | (HTML_IN if kind == "Site" else set())


def _texts_in(value):
    """Every text in it, at any depth, as it is read and not as it was typed."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from _texts_in(inner)


# ---- where it lies, when all of a write is done

def refuse_where_it_lies(base, ops, results):
    """What a text may not be in the place it has now. Asked at the end of a write, for it is this write that may have filed it or given it to others."""
    touched, opened, filed = set(), set(), []        # Nodes this write changed; those whose contents others may see by it; (Node, the Collection or Group it lies in now)
    for op, result in zip(ops, results):
        touched |= {result[field] for field in ("id", "src", "dst", "node") if isinstance(result.get(field), str)}
        if op["op"] == "link" and op["kind"] == link_kinds.IN:
            filed.append((result["src"], result["dst"]))
            opened.add(result["src"])
        elif op["op"] == "link" and op["kind"] == link_kinds.LIES_IN:
            filed.append((result["src"], result["dst"]))
        elif op["op"] == "link" and op["kind"] in link_kinds.RIGHTS:
            opened.add(result["dst"])
        elif op["op"] in ("accept", "bring_back"):
            opened.add(result["id"] if op["op"] == "bring_back" else result["node"])
    _refuse_unsafe_there(base, filed)
    _refuse_tools_that_give_rights(base, touched, opened)


def _refuse_unsafe_there(base, filed):
    """Another place may have another description of the same Kind, and call a field HTML that was plain text before."""
    html, together = {}, {}                          # (Kind, place) -> its fields; place -> the Nodes put there, for they are asked about in one question
    for node, place in filed:
        together.setdefault(place, []).append(node)
    for place, nodes in together.items():
        for ids in chain([nodes], *(_pages_in(base, node) for node in nodes)):
            kinds = {id: line.kind for id, line in read_lines(base, ids, {}).items() if line.kind}
            for kind in set(kinds.values()):
                if (kind, place) not in html:
                    html[kind, place] = html_of(kind, base.execute("SELECT html FROM core_kind_for(NULL, %s, %s)", (kind, place)))
            to_look_at = [id for id, kind in kinds.items() if html[kind, place]]
            for id, line in read_lines(base, to_look_at, {"body": True}).items():
                refuse_unsafe(json.loads(line.body), html[kinds[id], place], id=id)


def _refuse_tools_that_give_rights(base, touched, opened):
    """A Tool that others get gives no Right: whoever calls it would give away what is theirs, by somebody else's words. When the database cannot tell
    whether others get it, it says that they do. One that was installed at «all» is left alone: a Keeper said yes to it there. One that a
    Group's own Package brought may file something, and give no Right either. What its Kinds require is
    asked only when a Tool is written: one from before they required it can still be filed and shared."""
    tools = [id for id, line in read_lines(base, sorted(touched), {}).items() if line.kind == "Tool"]
    tools = read_lines(base, tools, {"body": True})
    for collection in sorted(opened - set(tools)):
        for ids in _pages_in(base, collection, kind="Tool"):
            tools |= read_lines(base, ids, {"body": True})
    brought = {row.node for row in base.execute("SELECT node FROM core_brought(%s::uuid[])", (list(tools),))} if tools else set()
    for id, line in tools.items():
        if line.ended or not base.execute("SELECT core_reaches_others(%s) AS others", (id,))[0].others:
            continue
        wrong = check_tool(json.loads(line.body), shared=True, of_package=id in brought)
        if wrong:
            raise Refusal(422, "could_not_work", "A Tool that others get may not do this.", id=id, wrong=wrong)


def _pages_in(base, collection, kind=None):
    """The ids of all that lies in it, at any depth, some at a time."""
    after = None
    while True:
        *found, (_, after) = base.execute("SELECT id, place FROM core_find(kind => %s, words => NULL, cond => NULL, within => %s, right_of => NULL,"
                                          " sorted_by => 'new', ended => false, after => %s::jsonb, most => 50)", (kind, collection, as_json(after)))
        yield [id for id, _ in found]
        if after is None:
            return


# ---- does this HTML load something from outside

FRAMES = {"iframe", "frame", "frameset", "object", "embed", "applet", "portal", "fencedframe"}
LOADS = {"src", "srcset", "imagesrcset", "poster", "background", "data", "action", "formaction", "ping", "xlink:href", "manifest", "archive", "codebase"}
PRESSED = {"a", "area"}                         # their href waits for a person
STYLED = {"style", "fill", "stroke", "filter", "mask", "clip-path", "cursor", "marker-start", "marker-mid", "marker-end"}
INSIDE = ("data:", "blob:", "about:", "cid:")   # an address that goes nowhere
IN_STYLE = re.compile(r"""(?:url|src)\(\s*["']?([^"')]*)|@import\s*["']([^"']*)""", re.I)
IMAGE_SET = re.compile(r"image-set\(", re.I)
QUOTED = re.compile(r""""[^"]*"?|'[^']*'?|[()]""")
COMMENT = re.compile(r"/\*.*?(\*/|$)", re.S)
ESCAPED = re.compile(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", re.S)


def unsafe_in(html):
    """[{where, why}]: `where` is the line and the element. Empty: nothing is wrong."""
    look = _Look(convert_charrefs=True)
    look.feed(html)
    look.close()
    return look.wrong


class _Look(HTMLParser):
    def __init__(self, **how):
        super().__init__(**how)
        self.wrong, self.in_style = [], False

    def handle_starttag(self, tag, attributes):
        """An attribute that stands there twice is looked at twice: which of the two counts, each reader decides for itself."""
        self.in_style = tag == "style"
        if tag in FRAMES:
            self._say(tag, "holds another page")
        if tag == "base":
            self._say(tag, "turns every address on the page elsewhere")
        for name, value in [(name, value or "") for name, value in attributes]:
            if tag == "meta" and name == "http-equiv" and value.strip().lower() == "refresh":
                self._say(tag, "goes to another page by itself")
            if name in STYLED:
                self._look_at_style(tag, value)
            elif name in LOADS or name == "href" and tag not in PRESSED:
                for address in [part.split()[0] for part in value.split(",") if part.split()] if name.endswith("srcset") else [value]:
                    self._look_at(tag, address)

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        if tag == "style":
            self._say(tag, "is not closed: write </style>, for in a page <style/> goes on")
        self.in_style = False

    def handle_endtag(self, tag):
        self.in_style = False

    def handle_data(self, text):
        if not self.in_style:
            return
        self._look_at_style("style", text)
        if "<" in text:                         # inside a drawing a browser reads the elements in a style too
            for found in unsafe_in(re.sub("<(?=style)", "<x-", text, flags=re.I)):
                self._say("style", found["why"])

    def _look_at_style(self, tag, style):
        """With its comments and without them: a sign of a comment may stand in a text too."""
        style = ESCAPED.sub(lambda found: chr(min(int(found[1], 16), 0x10FFFF)) if found[1] else found[2], style)
        for style in (style, COMMENT.sub(" ", style)):
            for found in IN_STYLE.finditer(style):
                self._look_at(tag, found[1] or found[2] or "")
            for address in _in_image_sets(style):
                self._look_at(tag, address)

    def _look_at(self, tag, address):
        if goes_outside(address):
            self._say(tag, "loads from %s" % address.strip()[:200])

    def _say(self, tag, why):
        said = {"where": "line %d, <%s>" % (self.getpos()[0], tag), "why": why}
        if len(self.wrong) < MOST_TOLD and said not in self.wrong:
            self.wrong.append(said)


def _in_image_sets(style):
    """What stands in quotes in each image-set( ): addresses, and the types of pictures, which go nowhere. One that begins inside another ends in it too, so
    where the outer one was looked at the inner one has nothing new. Without this a thousand of them, none closed, would be read a thousand times over."""
    seen = set()
    for begin in IMAGE_SET.finditer(style):
        depth = 1
        for part in QUOTED.finditer(style, begin.end()):
            if part.start() in seen:
                break
            seen.add(part.start())
            if part[0] not in ("(", ")"):
                yield part[0].strip("\"'")
                continue
            depth += 1 if part[0] == "(" else -1
            if depth == 0:
                break


def goes_outside(address):
    """An address with a scheme or a host of its own. A browser passes over spaces and line ends, and reads \\ as /, so they are read so here."""
    plain = re.sub(r"[\x00-\x20]", "", address).replace("\\", "/").lower()
    return plain.startswith("//") or bool(re.match(r"[a-z][a-z0-9+.-]*:", plain)) and not plain.startswith(INSIDE)
