"""Which Node answers a web address of the main host: the panel.

A Package for everybody says which: `web.shell` is {address: Node}. Nothing else is served.
A script here acts with the login of whoever looks, so a page is served only while its text is the one that was installed.
"""

import hashlib
import re
from urllib.parse import unquote

from core.api.nodes import in_force
from core.api.nodes.bytes import get_page_file
from core.api.request import outside
from core.api.request.forms import Page
from core.api.request.refusal import Refusal
from core.api.signin.login import account_of_login

FOR_A_YEAR = "public, max-age=31536000, immutable"
HAS_ENDING, ONE_WORD = re.compile(r"\.[A-Za-z0-9]{1,6}$"), re.compile(r"/[a-z0-9][a-z0-9-]{0,39}")

FOR_A_GUEST = {"Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"}      # what was shared by a link is told to no other site and found by no search


def page_at(asked):
    """* The file for this address, or 404. `/panel` and every address under it without an ending get the panel, which finds its way by itself. A page, which has
    no ending, is for whoever is signed in; a file of it holds nothing of anybody's."""
    path, panel = asked.request.path, in_force.declared().get("web.shell") or {}
    node = _of_panel(panel, path)
    if node: return _file_of_panel(_signed_in(asked), node)
    if not panel: raise Refusal(404, "not_found", "Nothing is served here yet: no Package that is installed brings pages.")
    if ONE_WORD.fullmatch(path) and set(asked.request.query) <= {"v"} and "/" in panel:      # one word is a page of the panel's own, whatever its name
        return _file_of_panel(_signed_in(asked), panel["/"])
    raise Refusal(404, "not_found", "There is no such page.")


def _signed_in(asked):
    if not HAS_ENDING.search(asked.request.path) and account_of_login(asked.host, asked.request) is None: raise Refusal(401, "sign_in", "Sign in.")
    return asked.request


def shared(asked):
    """* The empty page a Site is drawn in, `/shared` of the panel: the same for every address, whether there is such a Site or not."""
    node = (in_force.declared().get("web.shell") or {}).get("/shared")
    if not node: raise Refusal(404, "not_found", "Nothing is served here yet: no Package that is installed shows what was shared.")
    file = _file_of_panel(asked.request, node)
    return file._replace(headers={**file.headers, **FOR_A_GUEST})


def _of_panel(panel, path):
    if path != "/panel" and not path.startswith("/panel/"): return panel.get(path)
    path = unquote(path).rstrip("/")
    return panel.get(path) or (None if HAS_ENDING.search(path) else panel.get("/panel"))


def _file_of_panel(request, node):
    """An address that holds the sum of its content never means another content, so it is kept for a year; any other file is asked for each time."""
    file = get_page_file(node)
    headers, content_sum = {"Content-Security-Policy": _panel_rules()}, hashlib.sha256(file.body).hexdigest()
    version = (request.query.get("v") or [""])[0]
    if 12 <= len(version) <= 64 and content_sum.startswith(version):
        return Page(file.body, file.type, headers={**headers, "Cache-Control": FOR_A_YEAR})
    mark = 'W/"%s"' % content_sum[:32]
    headers.update({"Cache-Control": "private, no-cache", "ETag": mark})
    return unless_there(request, file, mark, headers)


def unless_there(request, file, mark, headers):
    """304 when the browser has this very content. The mark is weak: the same content goes out compressed or plain."""
    there = {one.strip() for one in request.headers.get("if-none-match", "").split(",")}
    return Page(b"", file.type, 304, headers) if there & {mark, "*"} else Page(file.body, file.type, headers=headers)


def _panel_rules():
    """Beside its own files: the picture of whoever is signed in, from the services they sign in with, and the rooms of pages."""
    settings = outside.outside().settings
    pictures = "".join(" https://*." + one.picture_host for one in settings["signin_services"] if one.picture_host)
    rooms = settings["pages_host"] and " https://*." + settings["pages_host"]
    return ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:%s; "
            "font-src 'self' data:; connect-src 'self'; frame-src 'self' blob: data:%s; form-action 'self'; frame-ancestors 'self'; base-uri 'none'" % (pictures, rooms or ""))
