"""The public pages of the site that a job names, opened by code and given as lines of text. No model reads here, and nothing is kept.

It opens the first page, those of its own that say who they are and how they are reached, and the others its menu leads to, one after the other, as far as the site lets
programs in and as slowly as it asks (robots.txt). When it says that this is too often, no more is opened. What a page says for machines (JSON-LD), and the addresses for post and telephone in its links,
stand among the lines. What is a menu stands once.
"""

import json
import re
import time
import urllib.parse
import urllib.robotparser
from html.parser import HTMLParser

from core.api.nodes import settings
from core.api.request.open_web import get_public
from core.api.request.refusal import Refusal
from core.api.tools import job_form

TURNS = 3                       # redirects: from a short name to the long one
CALLED = "brain"                # what we are called in a robots.txt
# Pages of a site that say who they are, and then how they are reached, in the languages in which we looked: others say `about` and `contact` in their address too
WHO = re.compile(r"about|team|ueber|über|sobre|yritys|meista|people|company|leadership|story|historia|quem", re.I)
WHERE = re.compile(r"impressum|imprint|contact|kontakt|yhtey|contacto|legal", re.I)
# says nothing of them, or the same in another language
NOTHING = re.compile(r"privacy|cookie|terms|log-?in|sign-?(in|up)|account|cart|feed|search|\.(pdf|jpe?g|png|svg|webp|gif|zip|xml|mp4)$|^/[a-z]{2}([-_][a-z]{2})?/?$", re.I)
WHO_MOST, WHERE_MOST, OTHERS_MOST, FURTHER_MOST = 4, 2, 5, 3        # pages of each; further: those on who they are to which only an opened page leads, such as a team under `about`
PAUSE, PAUSE_MOST = 1, 5        # seconds between two pages of one site, or as many as it asks for; whoever asks for more is read on the first page alone
TOO_OFTEN = (429, 503)
NO_MORE_AFTER = 60              # seconds from the beginning: whoever waits for the answer is given what was read by then
SILENT = {"script", "style", "noscript", "svg", "template", "iframe", "select"}
IN_A_LINE = {"a", "b", "strong", "em", "i", "span", "small", "sup", "sub", "mark", "u", "time", "abbr"}
FOR_MACHINES = {"legalName", "foundingDate", "numberOfEmployees", "telephone", "email", "streetAddress", "postalCode", "addressLocality", "addressCountry", "vatID", "taxID"}
LONGEST_LINE, LINES_MOST, ELSEWHERE_MOST, PICTURES_MOST = 600, 2000, 20, 5
DRAWN = re.compile(r"\.(png|jpe?g|webp|gif)$", re.I)               # what can be kept as a picture
SMALL = 96                      # an icon of fewer points is no picture of anybody


def read_site(caller, job):
    """* Of the site this job names, and of no other: what the agent has read cannot go out in an address it makes up. -> as pages_of.
    404 not_found: it is no job for one question."""
    written = job_form.Written(caller, job)
    once = job_form.once_of(written, job_form.work_of(written))
    if once is None: raise Refusal(404, "not_found", "This job reads no site.")
    return pages_of(once["site"])


def pages_of(address):
    """address: a domain, or an https address of a page. -> {"pages": [{"address", "lines"}], "elsewhere": [addresses], "pictures": [addresses]}. No pages: it did not open, or lets no program in.
    elsewhere: where every page of it leads to outside, such as its own profiles in networks; which these are, whoever reads them says.
    pictures: those by which its first page lets itself be known, the best first."""
    # both are asked for before the first page: a slow site takes longer than a request may ask the database
    limits, until = (settings.value_of("site_page_bytes"), settings.value_of("site_page_seconds")), time.monotonic() + NO_MORE_AFTER
    first, rules = _first(address, limits)
    if first is None: return {"pages": [], "elsewhere": [], "pictures": []}
    pause, chosen = float(rules.crawl_delay(CALLED) or PAUSE), [one for one in _own_pages(first) if rules.can_fetch(CALLED, one)]
    pages = [first, *_one_by_one(chosen, pause, limits, until)]
    if len(pages) > len(chosen):                # all of them opened: nobody was asked to stop
        pages += _one_by_one([one for one in _further(pages) if rules.can_fetch(CALLED, one)], pause, limits, until)
    seen: set = set()
    given = [{"address": page.address, "lines": [line for line in page.lines if not (line in seen or seen.add(line))]} for page in pages]
    everywhere = set.intersection(*(set(page.outside) for page in pages))
    return {"pages": given, "elsewhere": [one for one in first.outside if one in everywhere][:ELSEWHERE_MOST], "pictures": first.known_by()}


def _one_by_one(addresses, pause, limits, until):
    pages: list = []
    for one in addresses if pause <= PAUSE_MOST else []:
        if time.monotonic() > until: break
        time.sleep(pause)
        try: page = _open(one, limits)
        except TooOften: break          # what was read until then is the answer
        if page: pages.append(page)
    return pages


class TooOften(Exception): "The site asks to be left in peace for a while"


def _first(address, limits):
    """The page one comes to, with and without www., and what the site says to programs."""
    address = address.strip() if "//" in address else "https://" + address.strip().strip("/")
    parts = urllib.parse.urlsplit(address)
    for one in dict.fromkeys((address, "https://www.%s%s" % (parts.netloc.removeprefix("www."), parts.path))):
        rules = _rules_of(one, limits)
        if not rules.can_fetch(CALLED, one): continue
        try: page = _open(one, limits)
        except TooOften: break          # nor is its other name asked: the answer is that no page was read
        if page: return page, rules
    return None, None


def _rules_of(address, limits):
    rules = urllib.robotparser.RobotFileParser()
    try: status, text = get_public(urllib.parse.urljoin(address, "/robots.txt"), *limits, "text/plain", TURNS)
    except Refusal: status, text = 404, b""
    rules.parse(text.decode("utf-8", "replace").splitlines() if status == 200 else ["User-agent: *", "Disallow: /"] if status in TOO_OFTEN else [])
    return rules


def _open(address, limits):
    """limits: the most bytes, and seconds. None: it does not open, or is no page."""
    try: status, content = get_public(address, *limits, "text/html", TURNS)
    except Refusal: return None
    if status in TOO_OFTEN: raise TooOften
    if status != 200 or b"<" not in content[:1000]: return None
    page = Page(address)
    page.feed(content.decode(_letters_of(content), "replace"))
    page.close()
    return page


def _letters_of(content):
    found = re.search(rb"charset=[\"']?([\w-]+)", content[:2000])
    try: return found and "é".encode(found[1].decode()) and found[1].decode() or "utf-8"
    except (LookupError, UnicodeError): return "utf-8"


def _own_pages(page):
    own = [one for one in page.own if _path_of(one) and not NOTHING.search(_path_of(one)) and _path_of(one) != _path_of(page.address)]
    who = sorted((one for one in own if _says_who(one)), key=len)[:WHO_MOST]
    where = sorted((one for one in own if one not in who and WHERE.search(_path_of(one))), key=len)[:WHERE_MOST]
    others = [one for one in own if one not in who + where and _path_of(one).count("/") == 1]
    return who + where + others[:OTHERS_MOST]


def _further(pages):
    """Of the pages on who they are: those to which the first one does not lead."""
    known = {_path_of(one) for page in pages[:1] for one in (page.address, *page.own)}
    there = dict.fromkeys(one for page in pages[1:] if _says_who(page.address) for one in page.own if _says_who(one) and not NOTHING.search(_path_of(one)))
    return sorted((one for one in there if _path_of(one) not in known), key=len)[:FURTHER_MOST]


def _says_who(address): return WHO.search(_path_of(address).rpartition("/")[2])       # the page itself, and not that of everybody below `team`


def _path_of(address): return urllib.parse.urlsplit(address).path.rstrip("/")


class Page(HTMLParser):
    """Its lines, in order; its links to itself and those to others."""

    def __init__(self, address):
        super().__init__(convert_charrefs=True)
        self.address, self.lines, self.own, self.outside, self._pictures = address, [], [], [], []
        self._words, self._silent, self._machines = [], [], None

    def handle_starttag(self, tag, attrs):
        said = dict(attrs)
        if tag in SILENT:
            self._silent.append(tag)
            if said.get("type") == "application/ld+json": self._machines = []
        if tag not in IN_A_LINE: self._end_line()
        if tag == "meta" and said.get("name") == "description": self._line(said.get("content"))
        if tag == "meta" and said.get("property") == "og:image": self._picture(3, said.get("content"))
        if tag == "link" and "icon" in (said.get("rel") or "").lower(): self._icon(said)
        if tag == "a" and said.get("href"): self._link(said["href"].strip())

    def handle_startendtag(self, tag, attrs):
        if tag not in SILENT: self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in self._silent:
            while self._silent.pop() != tag: pass
        if tag == "script" and self._machines is not None:
            self._for_machines("".join(self._machines))
            self._machines = None
        if tag not in IN_A_LINE: self._end_line()

    def handle_data(self, data):
        if self._machines is not None: self._machines.append(data)
        elif not self._silent: self._words.append(data)

    def close(self):
        super().close()
        self._end_line()

    def _end_line(self):
        self._line("".join(self._words))
        self._words = []

    def _line(self, text):
        text = " ".join((text or "").split())
        if len(text) > 1 and len(self.lines) < LINES_MOST: self.lines.append(text[:LONGEST_LINE])

    def known_by(self):
        """An icon for a telephone is square and drawn to be small; then a large icon, the logo it names for machines, and what it shows where somebody links to it."""
        return list(dict.fromkeys(address for _, address in sorted(self._pictures, key=lambda one: one[0])))[:PICTURES_MOST]

    def _icon(self, said):
        points = [int(one) for one in re.findall(r"(\d+)x\d+", said.get("sizes") or "")]
        if "apple-touch" in said["rel"].lower(): self._picture(1 / max(points, default=SMALL), said.get("href"))      # of several the largest
        elif max(points, default=0) >= SMALL: self._picture(1, said.get("href"))

    def _picture(self, rank, to):
        try: there = urllib.parse.urlsplit(urllib.parse.urljoin(self.address, (to or "").strip()))
        except ValueError: return           # no address at all: the site wrote it wrong
        if there.scheme in ("http", "https") and there.hostname and DRAWN.search(there.path):
            self._pictures.append((rank, urllib.parse.urlunsplit(("https", there.netloc, there.path, there.query, ""))))

    def _link(self, to):
        if to.startswith(("tel:", "mailto:")): return self._line(urllib.parse.unquote(to.split("?")[0]))
        try: there = urllib.parse.urlsplit(urllib.parse.urljoin(self.address, to))
        except ValueError: return None
        if there.scheme not in ("http", "https") or not there.hostname: return None
        known, plain = self.outside, urllib.parse.urlunsplit(("https", there.netloc, there.path, "", ""))
        if there.hostname.removeprefix("www.") == urllib.parse.urlsplit(self.address).hostname.removeprefix("www."): known = self.own
        elif there.query or not there.path.strip("/"): return None          # a button to share, or somebody's first page: no place of their own there
        if plain not in known: known.append(plain)
        return None

    def _for_machines(self, text):
        try: waits = [json.loads(text)]
        except (ValueError, RecursionError): return         # the page itself is read all the same
        for _ in range(LINES_MOST):                     # so many at the most, however they stand in each other
            if not waits: return
            one = waits.pop(0)
            if isinstance(one, list): waits += one
            elif isinstance(one, dict):
                waits += [value for value in one.values() if isinstance(value, (dict, list))]
                logo = one.get("logo")
                logo = logo.get("url") if isinstance(logo, dict) else logo
                if isinstance(logo, str): self._picture(2, logo)
                for name in sorted(FOR_MACHINES & set(one)):
                    if isinstance(one[name], (str, int)): self._line("%s: %s" % (name, one[name]))
