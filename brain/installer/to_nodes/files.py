"""The files a Package brings, each served at its address."""
import fnmatch
import hashlib
import re

from installer import Refused
from installer.read import clean
from installer.to_nodes.names import SETUP, node
from installer.to_nodes.declaration import declaration

TYPES = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8", "json": "application/json; charset=utf-8",
         "svg": "image/svg+xml", "md": "text/markdown; charset=utf-8", "txt": "text/plain; charset=utf-8", "webmanifest": "application/manifest+json"}

NAMES_A_FILE = re.compile(r'(<(?:script|link)\b[^>]*?\s(?:src|href)=")(/[^"?#]+)(?=")')


def file_nodes(names):
    """The files, and one declaration that says which is served where"""
    words, texts = names.package.of("Files"), names.package.files
    if len(words) > 1: words[1].refuse("a Package has one Files, and %s is there" % words[0].name)
    served = {address: path for word in words for address, path in served_by(word, texts)}
    if not served: return []
    sums = {address: hashlib.sha256(texts[path]).hexdigest()[:16] for address, path in served.items() if not path.endswith(".html")}
    nodes = {path: file_node(path, texts[path], names, sums) for path in sorted(set(served.values()))}
    unclean = clean.found({path: one["body"]["content"] for path, one in nodes.items()})
    if unclean: raise Refused("unsafe", "%s; everybody could read it" % "; ".join(unclean[:5]))
    return [*nodes.values(), declaration("web.shell", {address: "@seed:" + nodes[path]["name"] for address, path in served.items()}, names)]


def served_by(word, texts):
    """[(address, path)]. A "*" stands on both sides for the same"""
    out = {}
    for address, pattern in (word.said.get("files") or {}).items():
        if not isinstance(pattern, str) or not address.startswith("/") or address.count("*") != pattern.count("*") or pattern.count("*") > 1:
            word.refuse('files = {"/app/start.js": "ui/start.js", "/app/ui/*": "ui/*"}')
        found = sorted(path for path in texts if fnmatch.fnmatchcase(path, pattern))
        if not found: word.refuse("no file is %s" % pattern)
        before, _, after = pattern.partition("*")
        for path in found:
            if path.rpartition(".")[2] not in TYPES: word.refuse("%s: a Package brings files that end in %s" % (path, ", ".join(TYPES)))
            at = address.replace("*", path[len(before):len(path) - len(after)])
            if at in out: word.refuse("two files are at %s" % at)
            out[at] = path
    return list(out.items())


def file_node(path, content, names, sums):
    try: content = content.decode("utf-8")
    except UnicodeDecodeError: raise Refused("miswritten", "is no text, and a Package brings only text", path) from None
    if path.endswith(".html"): content = NAMES_A_FILE.sub(lambda found: with_sum(found[1], found[2], sums), content)
    return node("file:%s/%s" % (names.package.short, path), {"kind": "File", "content": content, "content_type": TYPES[path.rpartition(".")[2]]},
                inside=[SETUP], literal=True)


def with_sum(before, address, sums):
    """A script or a style that a page of this Package names, with the sum of its content behind it: the Brain lets a browser keep that for a year, and another
    content has another address"""
    return before + address + ("?v=" + sums[address] if address in sums else "")
