"""The sites that somebody published under a name of their own: what `web.host:<name>` of a Package for everybody says, and nothing else."""

import hashlib
import re
from urllib.parse import urlencode, urlsplit

from core.api.nodes import in_force
from core.api.nodes.bytes import get_page_file
from core.api.request import outside
from core.api.request.refusal import Refusal
from core.api.server.pages import unless_there

HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")

# What is served is fixed, so a cache in front may keep it for a minute and must ask again after it: what was taken back is gone from there too.
KEPT = "public, max-age=0, s-maxage=60, must-revalidate"

# Every page on a published host: no script and no picture but from its own files, and in nobody's frame.
OWN_FILES_ONLY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
                  "connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; base-uri 'none'")


def published_site(asked):
    """* The page this name has at this address, or 404. No address of the Brain itself is here."""
    request = asked.request
    return _file_of(request, _node_at(_addresses_of(request.host), request))


def is_ours(asked):
    """* What `edge` asks before it takes a certificate for a name: 200 it is published here, 404 it is not. 503 comes from `declared`."""
    _addresses_of((asked.request.query.get("domain") or [""])[0].strip().lower())
    return {"ok": True}


def _addresses_of(host):
    """{address: Node} of a name. The Brain's own hosts are never published, whoever says so."""
    settings = outside.outside().settings
    own = {urlsplit(settings[name] or "").hostname for name in ("panel_origin", "confirm_origin")}
    said = in_force.declared().get("web.host:" + host) if len(host) <= 253 and HOST.fullmatch(host) and host not in own else None
    if not isinstance(said, dict) or not isinstance(said.get("paths"), dict): raise Refusal(404, "not_found", "There is no such site.")
    return said["paths"]


def _node_at(addresses, request):
    for address in _spellings(request):
        if isinstance(addresses.get(address), str): return addresses[address]
    raise Refusal(404, "not_found", "There is no such page.")


def _spellings(request) -> tuple:
    """How a file may be named by its address: with its question, without it, and as the first page of a folder."""
    query = "?" + urlencode(request.query, doseq=True) if request.query else ""
    return request.path + query, request.path, request.path.rstrip("/") + "/index.html"


def _file_of(request, node):
    """One that its Package brings, and no other."""
    file = get_page_file(node)
    more = file.headers.get("Content-Security-Policy")      # a Node can forbid more and allow nothing: two sets of rules hold both
    mark = 'W/"%s"' % hashlib.sha256(file.body).hexdigest()[:32]
    return unless_there(request, file, mark, {"Content-Security-Policy": OWN_FILES_ONLY + (", " + more if more else ""), "Cache-Control": KEPT, "ETag": mark,
                                               "Vary": "Accept-Encoding"})
