"""Where an address in a page may lead. Nobody else is told who reads a page, and what stands on it goes to nobody."""
import re

from installer.to_nodes.check import of_contract

VALUE = re.compile(r"\{(\w+)[\w.]*\}")                      # {title}, {books.stage}: the first word says of what
OF_THIS_SITE = re.compile(r"(?:/(?![/{])|[#?])[^,]*")        # no comma: a srcset holds several
NO_LOCK = re.compile(r"(?!https:)[a-z][a-z0-9+.-]*:|//", re.I)
UNSEEN = re.compile(r"[\x00-\x20\x7f]+")
# The attributes of plain HTML that a browser fetches by itself. Those of a component, a <shell-…>, stand in the contract
FETCHED = {"href", "xlink:href", "src", "srcset", "poster", "background", "data", "ping", "action", "formaction"}


def how_used(tag, name):
    """"fetched" by a browser itself, "pressed" by a person, or None: it is no address"""
    if (tag, name) == ("a", "href"): return "pressed"
    return tag.startswith("shell-") and of_contract("page/addresses.json")["inputs"].get(name.replace("-", "_")) or ("fetched" if name in FETCHED else None)


def strange_address(how, text):
    """What is wrong with it, or None. {person.image} alone is no address yet: which one it is, the panel sees when it draws"""
    address = UNSEEN.sub("", text).replace("\\", "/")          # as a browser reads it
    if VALUE.fullmatch(text) or OF_THIS_SITE.fullmatch(address): return None
    if how == "fetched": return "it is fetched by itself, so it lies on this site and begins with /"
    if VALUE.search(text): return "a value of ours goes into no address of somebody else"
    return "an address is https://.. or a path on this site" if NO_LOCK.match(address) else None
