"""A picture that lies in the internet, read once and kept here: its address would tell others who looks at it, and when."""

from core.api.nodes import settings
from core.api.nodes.bytes import SHOWN, fields_of
from core.api.request.open_web import get_public
from core.api.request.refusal import Refusal

TURNS = 3           # redirects: from a short name to the long one, and on to where the files lie


def read_from(address):
    """* -> what a Node says that holds this picture. What it is its own first bytes say, never the site."""
    if not isinstance(address, str): raise Refusal(400, "invalid", "The address of a picture is a text.")
    status, content = get_public(address, settings.value_of("picture_bytes"), settings.value_of("picture_seconds"), ", ".join(SHOWN), TURNS)
    if status != 200: raise Refusal(503, "no_answer", "There is no picture at this address: it answered %d." % status)
    type = _type_of(content)
    if type is None:
        raise Refusal(400, "invalid", "This is no png, jpeg, webp or gif. An svg or an ico is not kept, and the address must be that of the picture, not of its page.")
    return fields_of(content, type)


def _type_of(content):
    if content.startswith(b"\x89PNG\r\n\x1a\n"): return "image/png"
    if content.startswith(b"\xff\xd8\xff"): return "image/jpeg"
    if content.startswith((b"GIF87a", b"GIF89a")): return "image/gif"
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP": return "image/webp"
    return None
