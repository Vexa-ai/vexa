"""Texts, and what is read out of them: numbers, links, hosts. What is about to be built is measured first."""

import re
import unicodedata

from core.api.language.functions import ANYTHING, LIST, LONGEST_LIST, LONGEST_TEXT, NOTHING, NUMBER, TEXT, YES_OR_NO, Operation

HOST = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?){1,8}")
ADDRESS = re.compile(r"https?://(?:[^/?#]*@)?([^/?#@:]*)(?::[^/?#@]*)?(?:[/?#]|\Z)", re.IGNORECASE)      # its host, without who signs in and without the port
LINK = re.compile(r"https://[A-Za-z0-9.-]{1,253}(?::[0-9]{1,5})?(?:/[^\s<>\"']*)?")
AROUND = " \t\r\n"                                                      # taken off an address, for people paste it with them
NAMED = re.compile(r"\[\[([^\[\]|]{1,300})\|[^\[\]|]{1,100}\]\]")              # a Node in a text: [[its name|its id]]
DIGITS = re.compile(r"-?[0-9]{1,18}")
TEXTS_LOOKED_THROUGH, LETTERS_LOOKED_THROUGH, DEEP = 64, 20000, 8       # of all that first_link is given


def _concat(*texts):
    return "".join(texts) if sum(map(len, texts)) <= LONGEST_TEXT else NOTHING


def _join(members, between):
    if not all(isinstance(member, str) for member in members): return NOTHING
    long = sum(map(len, members)) + len(between) * max(len(members) - 1, 0)
    return between.join(members) if long <= LONGEST_TEXT else NOTHING


def _split(text, at):
    return text.split(at) if at and text.count(at) < LONGEST_LIST else NOTHING


def _replace(text, old, new):
    if not old: return NOTHING
    long = len(text) + text.count(old) * (len(new) - len(old))
    return text.replace(old, new) if long <= LONGEST_TEXT else NOTHING


def _to_text(value):
    if isinstance(value, bool): return "true" if value else "false"
    return str(value) if isinstance(value, (str, int, float)) else NOTHING


def _to_int(value):
    if isinstance(value, bool): return NOTHING
    if isinstance(value, int) or isinstance(value, float) and value.is_integer(): return int(value)
    return int(value) if isinstance(value, str) and DIGITS.fullmatch(value) else NOTHING


def _to_bool(value):
    if isinstance(value, bool): return value
    if type(value) is int: return {0: False, 1: True}.get(value, NOTHING)
    return {"true": True, "false": False}.get(value, NOTHING) if isinstance(value, str) else NOTHING


def _lower(text):
    """One spelling for a name that people type: a letter with its dots is one sign, as it is on most keyboards, and what stands around it goes."""
    lower = unicodedata.normalize("NFC", text.strip().lower())
    return lower if len(lower) <= LONGEST_TEXT else NOTHING


def _plain_text(text):
    """As a program outside can show it: of each Node that is named in it, the name alone."""
    return NAMED.sub(r"\1", text)


def _url_host(text):
    address = ADDRESS.match(text.strip(AROUND))
    host = address.group(1).lower() if address else ""
    return host if HOST.fullmatch(host) else NOTHING


def _email_domain(text):
    """What stands after the one @, with something before it that has no space."""
    before, at, host = text.strip(AROUND).partition("@")
    host = host.lower()
    return host if before and at and not any(letter.isspace() for letter in before) and HOST.fullmatch(host) else NOTHING


def _first_link(value, beginnings=None):
    """The first https link in the texts of a value, as it is written there; with `beginnings`, the first that begins with one of them."""
    for text in _texts_in(value):
        for found in LINK.finditer(text):
            link = found.group(0).rstrip(".,;:)]")
            if beginnings is None or any(_begins_with(link, beginning) for beginning in beginnings): return link
    return NOTHING


def _texts_in(value, deep=0):
    texts = []
    if isinstance(value, str): texts = [value[:LETTERS_LOOKED_THROUGH]]
    elif deep < DEEP and isinstance(value, (list, dict)):
        for inner in value.values() if isinstance(value, dict) else value:
            texts += _texts_in(inner, deep + 1)
            if len(texts) >= TEXTS_LOOKED_THROUGH: break
    return texts[:TEXTS_LOOKED_THROUGH]


def _begins_with(link, beginning):
    """`beginning` is "host/path", or "*.host/path" for that host and any under it. The link goes on past the path."""
    if not isinstance(beginning, str): return False
    host, _, path = link[len("https://"):].partition("/")
    host = host.split(":")[0].lower()
    wanted_host, _, wanted_path = beginning.partition("/")
    under = wanted_host.startswith("*.") and host.endswith(wanted_host[1:])
    return (under or host == wanted_host.removeprefix("*.")) and _is_plain(path) and path.startswith(wanted_path) and len(path) > len(wanted_path)


def _is_plain(path):
    """No step up in it, written out or hidden: "/meeting/../other" begins with "/meeting" and leads elsewhere."""
    path = path.split("?")[0].split("#")[0].lower()
    return not any(hidden in path for hidden in ("%2e", "%2f", "%5c", "\\")) and not {".", ".."} & set(path.split("/"))


OPERATIONS = {
    "concat": Operation(_concat, (TEXT,), TEXT, more=TEXT),
    "join": Operation(_join, (LIST, TEXT), TEXT),
    "split": Operation(_split, (TEXT, TEXT), LIST),
    "replace": Operation(_replace, (TEXT, TEXT, TEXT), TEXT),
    "to_text": Operation(_to_text, (ANYTHING,), TEXT),
    "to_int": Operation(_to_int, (ANYTHING,), NUMBER),
    "to_bool": Operation(_to_bool, (ANYTHING,), YES_OR_NO),
    "lower": Operation(_lower, (TEXT,), TEXT),
    "plain_text": Operation(_plain_text, (TEXT,), TEXT),
    "url_host": Operation(_url_host, (TEXT,), TEXT),
    "email_domain": Operation(_email_domain, (TEXT,), TEXT),
    "first_link": Operation(_first_link, (ANYTHING, LIST), TEXT, least=1),
}
