"""The bytes of files. A file is a Node, and its bytes stand in its text."""

import base64
import hashlib
import json

from core.api.nodes import asked, settings
from core.api.nodes.form import read_lines, refuse_not_there
from core.api.nodes.once import hash_of
from core.api.nodes.write import write
from core.api.request.forms import NOBODY, Page
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

SHOWN = ("image/png", "image/jpeg", "image/gif", "image/webp")   # everything else is a download. An SVG too: it can hold a program


def get_bytes(caller, id):
    """* The bytes of a file. Who sees it is asked each time, and nothing is remembered: it is shut the moment the Group it stands in is."""
    id = asked.id_of(id)
    with as_caller(caller) as base:
        line = read_lines(base, [id], {"body": True}).get(id)
    if line is None:
        refuse_not_there(caller, id)
    return _page_of(id, line.body)


def get_page_file(id):
    """* The bytes of a file that a Package for everybody brings: one of the panel, or of a host of its own. For everybody, who are not signed in too. Its script acts with the
    login of whoever looks, so it is given only while its text is the one that was installed."""
    id = asked.id_of(id)
    with as_caller(NOBODY) as base:
        [(text,)] = base.execute("SELECT core_page_file(%s)", (id,))
    if text is None:
        raise Refusal(404, "not_found", "No Package that is installed for everybody brings this page as it is now.", id=id)
    return _page_of(id, text)


def put_bytes(caller, id, content, type="application/octet-stream", request=None, try_only=False):
    """* Puts bytes in: into the Node of this id, or into a new one when it is None. What else the Node says stays.
    The same request twice puts them in once."""
    most = settings.value_of("file_bytes")
    if len(content) > most:
        raise Refusal(413, "too_big", "A file has at most %d bytes." % most, most=most, bytes=len(content))
    if not _fits_a_header(type):
        raise asked.refuse("type is the type of the file, such as image/png")
    file = fields_of(content, type)
    if id is None:
        ops = [{"op": "make", "body": {"kind": "File", **file}}]
    else:
        id = asked.id_of(id)
        with as_caller(caller) as base:
            line = read_lines(base, [id], {"body": True}).get(id)
        if line is None:
            refuse_not_there(caller, id)
        ops = [{"op": "edit", "id": id, "rev": line.rev, "change": {"body": {**json.loads(line.body), **file}}}]
    # the number stands for the file and where it goes, and not for the version it found there: the second time that is another one
    wrote = write(caller, ops, request, try_only, sent=hash_of({"node": id, "type": type, "sha256": file["sha256"]}))
    [written] = wrote["results"]
    return {"id": written["id"], "rev": written["rev"], "size": len(content), "sha256": file["sha256"],
            **{word: True for word in ("again", "tried") if wrote.get(word)}}


def fields_of(content, type):
    """* How the text of a Node holds bytes."""
    return {"content": base64.b64encode(content).decode(), "encoding": "base64", "content_type": type, "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest()}


def _page_of(id, text):
    """The file as it is sent. A text that is no file is sent as it stands, to be read and never to be run."""
    body = json.loads(text)
    if not isinstance(body.get("content"), str):
        return Page(text.encode(), "text/plain; charset=utf-8", headers=_headers(False))
    content = body["content"].encode()
    if body.get("encoding") == "base64":
        try:
            content = base64.b64decode(content, validate=True)
        except ValueError as error:                              # never served as if its text were the file
            raise Refusal(500, "fault", "This file is broken: its content cannot be read.", id=id) from error
    type = body["content_type"] if _fits_a_header(body.get("content_type")) else "text/plain; charset=utf-8"
    return Page(content, type, headers=_headers(type.split(";")[0].strip().lower() in SHOWN, body.get("csp")))


def _headers(shown, rules=None):
    """rules: what the Node itself says its page may do. The server sends its own beside it and a browser keeps to both, so it can only take away."""
    headers = {"X-Content-Type-Options": "nosniff", "Content-Disposition": "inline" if shown else "attachment"}
    return {**headers, "Content-Security-Policy": rules} if _fits_a_header(rules) else headers


def _fits_a_header(value):
    """Printable signs and no end of a line: anybody may write a body."""
    return isinstance(value, str) and 0 < len(value) <= 1024 and all(" " <= sign <= "~" for sign in value)
