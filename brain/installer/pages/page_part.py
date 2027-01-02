"""What a Package adds where it is not at home: a part of the page of another one's Kind, or of a page the panel itself has. One Node for each it is on."""
import re

from installer.to_nodes.check import refuse_misfit
from installer.to_nodes.kind import whole
from installer.to_nodes.names import hyphenated
from installer.pages.html_page import added_to, links_of, number, refuse_strange_values

A_KIND = re.compile(r"[A-Z][A-Za-z0-9]{0,63}")
OF_THE_PANEL = ("start",)                                   # its own pages that take a part (shared/contracts/page)


def part_nodes(page, names):
    """Neither Package has to be there for the other: the page of the Kind shows whatever is added to it, and a part for a Kind that is not there
    waits. So a Kind this Package does not use is no mistake, and only then its fields cannot be looked at. A page of the panel's own, such as `start`, is of
    no Kind: what a value there means only the panel knows"""
    links = links_of(page, names)
    part = {"page_html": page.text, "rank": number(page.says.get("rank", "")), **({"page_links": links} if links else {})}
    refuse_misfit("page", "page_part", part, page)
    on = page.says.get("on", "").split()
    if not on or len(set(on)) < len(on) or not all(one in OF_THE_PANEL or A_KIND.fullmatch(one) for one in on):
        page.refuse('on="Book Author": the Kinds on whose pages it stands, or a page of the panel, on="start", each once')
    for kind in on:
        known = names.kind_called(kind)
        if known and known.package == names.package.name: page.refuse("%s is a Kind of this Package: it stands on its own page" % kind)
        if known: refuse_strange_values(page, whole(known, names, page.path))
    where = lambda one: ("page:" if one in OF_THE_PANEL else "type:") + one
    return [added_to("contribution:%s/%s/%s" % (names.package.short, page.called, hyphenated(one)), names, "section", part, on=where(one)) for one in on]
