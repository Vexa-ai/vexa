"""A page, a list or a part of another's page: a file of HTML. The text is kept as it is, and the panel makes the page of it. Here is asked what is
known without a panel: whether what it names is there, and that it holds no program and asks nothing of anybody else."""
import re
from html.parser import HTMLParser

from installer import Refused
from installer.pages.address import VALUE, how_used, strange_address
from installer.to_nodes.check import brains_own, refuse_misfit
from installer.to_nodes.flow import tools_of
from installer.to_nodes.kind import whole
from installer.to_nodes.link import names_of
from installer.to_nodes.names import SETUP, hyphenated, node, snake

ROOTS = {"shell-page": "page_html", "shell-list-page": "list_html"}                   # what the text is called in the Type of its Kind
PART = "shell-page-part"                                   # it goes into no Type: page_part.py
SORTS = (*ROOTS, PART)
OF_THE_NODE = ("written",)                                  # when it was: the panel gives it with every Node, and no Kind says it
NAMES_A_LINK = ("link", "place-link")
# a program, a way out of the page, or a tag in which one reader sees text and another one tags
NEVER = {"script", "iframe", "frame", "frameset", "object", "embed", "link", "meta", "base", "form", "template", "noscript", "noembed", "noframes", "textarea",
         "title", "xmp", "plaintext", "foreignobject", "animate", "animatemotion", "animatetransform", "set"}
NOT_IN_A_STYLE = re.compile(r"url\s*\(|src\s*\(|image-set|@import|[\\<]", re.I)


def html_pages(pages, names):
    """-> ({Kind: {"page_html", "list_html", "page_links"}}, a line of the menu for each list). A Kind has one of each, in the Package that has the Kind"""
    out, lines = {}, []
    for page in pages:
        kind = kind_of(page, names)
        of_kind, sort = out.setdefault(kind.word.name, {}), ROOTS[page.sort]
        if sort in of_kind: page.refuse("%s has one already" % kind.word.name)
        of_kind[sort] = page.text
        links = links_of(page, names)
        if links: of_kind["page_links"] = {**of_kind.get("page_links", {}), **links}
        refuse_strange_values(page, kind)
        if sort == "list_html": lines.append(line_of(page, kind, names))
    return out, lines


class Page(HTMLParser):
    """`sort`: the tag it begins with, and `says`: what that says. `tags`: [(tag, {attribute: text}, line)]. `values`: [(the first word in the braces, line)].
    `columns`: [({attribute: text}, line)], those of the list itself: a <shell-table> in the page has its own"""

    def __init__(self, path, text):
        super().__init__()
        self.path, self.text, self.tags, self.values, self.columns, self.in_a_table = path, text, [], [], [], False
        self.feed(text)
        self.close()
        self.sort, self.says, _ = self.tags[0]

    @property
    def called(self): return called(self.path)

    def refuse(self, why, line=None, reason="miswritten"): raise Refused(reason, why, "%s line %d" % (self.path, line or 1))

    def handle_starttag(self, tag, attrs):
        line, said = self.getpos()[0], {name: text or "" for name, text in attrs}
        if len(said) < len(attrs): self.refuse("<%s> says one thing twice" % tag, line)
        if (tag in SORTS) != (not self.tags): self.refuse("a file is one <%s>, and all stands in it" % "> or <".join(SORTS), line)
        if tag in NEVER: self.refuse("<%s> stands in no page" % tag, line, "unsafe")
        for name, text in said.items():
            why = what_is_unsafe(tag, name, text)
            if why: self.refuse("<%s %s>: %s" % (tag, name, why), line, "unsafe")
            self.values += [(word, line) for word in VALUE.findall(text)]
        self.tags.append((tag, said, line))
        if tag == "shell-table": self.in_a_table = True
        if tag == "shell-column" and not self.in_a_table: self.columns.append((said, line))

    def handle_endtag(self, tag):
        if tag == "shell-table": self.in_a_table = False

    def handle_startendtag(self, tag, attrs):
        if tag.startswith("shell-"): self.refuse("<%s/> is not closed for a browser: write <%s></%s>" % (tag, tag, tag), self.getpos()[0])
        self.handle_starttag(tag, attrs)

    def handle_data(self, text):
        line = self.getpos()[0]
        if self.cdata_elem == "style":
            if NOT_IN_A_STYLE.search(text): self.refuse("a style names no address and holds no <", line, "unsafe")
        else: self.values += [(word, line) for word in VALUE.findall(text)]

    def handle_comment(self, text):
        if "<" in text: self.refuse("a comment holds no tag: a browser may end it elsewhere", self.getpos()[0], "unsafe")

    def no_tag(self, said): self.refuse("<! and <? stand in no page", self.getpos()[0], "unsafe")
    handle_decl = handle_pi = unknown_decl = no_tag


def what_is_unsafe(tag, name, text):
    if name.startswith("on") and not tag.startswith("shell-"): return "a page holds no program"
    if name == "style" and (NOT_IN_A_STYLE.search(text) or VALUE.search(text)): return "a style names no address and holds no value"
    how = how_used(tag, name)
    return how and strange_address(how, text)


# ---- Is what it names there

def refuse_strange_names(page, names):
    """What a page reads and calls is of this Package, of one it uses, or of the Brain itself: so it is whole wherever its Package is"""
    words = [word for package in names.packages.values() for word in package.words.values()]
    called = lambda sort: {word.name for word in words if word.word == sort}
    kinds, facts = called("Kind") | brains_own(), set(map(snake, called("NodeFact")))
    tools = tools_of(names)
    for tag, said, line in page.tags:
        if not tag.startswith("shell-"): continue
        of_all = (("all", kinds, "Kind"),) if tag == "shell-read" else ()               # elsewhere `all` is an address: where all of them stand
        for names_it, there, what in (*of_all, ("kind", kinds, "Kind"), ("kinds", kinds, "Kind"), ("facts", facts, "Fact"), ("tool", tools, "Tool")):
            for one in re.split(r"[\s,]+", said.get(names_it, "")):
                if one and one not in there: page.refuse("%s is no %s of this Package or of one it uses" % (one, what), line)


def kind_of(page, names):
    name = page.says.get("kind")
    word = names.package.words.get(name)
    if word is None or word.word != "Kind": page.refuse('kind="%s" is no Kind of this Package' % (name or ""))
    return whole(names.name_of(word), names, word.where)


def links_of(page, names):
    """{the class of each Link it goes along: its name in the core}"""
    return {said[one]: name_of(said[one], names, page, line) for _, said, line in page.tags for one in NAMES_A_LINK if said.get(one)}


def name_of(link, names, page, line):
    """By which name the core knows it, as in everything else that is asked of it. A Link made of several goes along with each of them, so one finds all"""
    for package in (names.package, *names.packages.values()):
        word = package.words.get(link)
        if word and word.word == "Link":
            return names_of(word)[0]
    page.refuse("there is no Link %s" % link, line)


def refuse_strange_values(page, kind):
    """{x} is a field of the Node, one it once had, what a <shell-read> found, or one of an each. A retired field is only read here: what was written in it still stands in the Node"""
    read = {said.get("name") for tag, said, _ in page.tags if tag == "shell-read"}
    rows = {said.get("as") or "row" for _, said, _ in page.tags if "each" in said}
    known = {"name", *OF_THE_NODE, *kind.fields, *kind.retired, *read, *rows}
    for word, line in page.values:
        if word not in known: page.refuse("{%s} is no field of a %s, and nothing here is read under that name" % (word, kind.word.name), line)


def line_of(page, kind, names):
    """The line of the menu that opens this list. It stands under its Package"""
    says = page.says
    inside = lambda sort: [(said, line) for tag, said, line in page.tags if tag == sort]
    columns = [said.get("field", "") for said, _ in page.columns]
    known = {*kind.fields, *OF_THE_NODE, *(said.get("field") for said, _ in page.columns if said.get("link"))}
    named = [(one, line) for said, line in page.columns for one in (said.get("field", ""), said.get("under")) if one is not None]
    named += [(one, 1) for one in re.split(r"[\s,]+", says.get("filters", "")) + [says.get("order", "").lstrip("-")] if one]
    named += [(one, line) for said, line in inside("shell-panel") for one in re.split(r"[\s,]+", said.get("fields", "")) if one]
    for one, line in named:
        if one not in known: page.refuse("%s has no field %s" % (kind.word.name, one or "without a name"), line)
    entry = {"label": says.get("label", ""), "kind": kind.word.name, "columns": columns, "under": names.package.short, **{name: says[name] for name in ("icon", "order") if says.get(name)},
             **({"rank": number(says["rank"])} if says.get("rank") else {})}
    refuse_misfit("page", "menu_line", entry, page)
    return added_to("contribution:%s/%s" % (names.package.short, page.called), names, "menu", entry, on="type:" + kind.word.name)


def called(path):
    """pages/all_memos.html in the name of a Node: all-memos"""
    return hyphenated(path.removeprefix("pages/").removesuffix(".html"))


def added_to(name, names, slot, part, on=None):
    """What a Package adds to what is not its own: one Node of the Kind `Contribution`. `slot`: where it goes, `on`: the page it is about, type:<Kind>"""
    return node(name, {"kind": "Contribution", "slot": slot, **({"on": on} if on else {}), "part": part, "package": names.package.name}, inside=[SETUP])


def number(text): return int(text) if text.isdecimal() else text        # what is none, the form refuses
