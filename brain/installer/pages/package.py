"""All that the pages of a Package come to. What a file is, the tag says that it begins with."""
from html.parser import HTMLParser

from installer import Refused
from installer.pages.html_page import PART, ROOTS, Page, added_to, called, html_pages, refuse_strange_names
from installer.pages.page_part import part_nodes


def drawn(names):
    """-> ({Kind: what stands of its pages in its Type}, the Nodes they are beside: lines of the menu, and what goes elsewhere)"""
    pages, parts, others = [], [], []
    for path, text in names.package.pages.items():
        tag, says = first_tag(path, text)
        if tag not in (*ROOTS, PART): others.append(other_node(path, text, tag, says, names))
        else: (parts if tag == PART else pages).append(Page(path, text))
    for page in pages + parts: refuse_strange_names(page, names)
    of_kinds, menu = html_pages(pages, names)
    labels = [line["body"]["part"]["label"] for line in menu]
    again = sorted({label for label in labels if labels.count(label) > 1})
    if again: raise Refused("miswritten", "two lines of the menu are called %s" % ", ".join(again), "package.py")
    return of_kinds, [*menu, *(one for page in parts for one in part_nodes(page, names)), *others]


def first_tag(path, text):
    """-> (its name, {attribute: text})"""
    reader, found = HTMLParser(), []
    reader.handle_starttag = lambda tag, attrs: found.append((tag, {name: said or "" for name, said in attrs}))
    reader.feed(text)
    if not found or not found[0][0].startswith("shell-"): raise Refused("miswritten", "a page begins with a <shell-…>, such as <shell-page>", path)
    return found[0]


def other_node(path, text, tag, says, names):
    """<shell-piece name="mill" opens="Mill">: what it is, only the Package that draws knows, and it looks for it by the slot `piece`. So nothing is
    asked of such a file here. What its tag says goes along; `opens` is the Kind it is about"""
    opens = "type:" + says["opens"] if says.get("opens") else None
    return added_to("contribution:%s/%s" % (names.package.short, called(path)), names, tag.removeprefix("shell-"), {**says, "html": text}, on=opens)
