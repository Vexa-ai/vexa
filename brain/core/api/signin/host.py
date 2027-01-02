"""One host people sign in at: the main one, or the one of the confirm page. Its key, its cookies, and the fields of a form sent to it.

A login of one host opens nothing on the other: what is closed for one does not open for the other.
"""

import re
import urllib.parse
from typing import NamedTuple

from core.api.keys.encrypted import Key
from core.api.request.forms import Request
from core.api.request.refusal import Refusal

ON_THIS_COMPUTER = ("localhost", "127.0.0.1", "::1")      # only there an address may go without https


class Host(NamedTuple):
    name: str       # "main" or "confirm", the same word as Request.site
    origin: str     # such as https://brain.example, without a slash at the end
    key: Key

    def key_for(self, purpose: str) -> Key:
        """The host is part of what a key is for. So even two hosts that were given the same one do not open each other's texts."""
        return self.key.of("%s %s" % (self.name, purpose))

    def cookie(self, name: str, value: str, seconds: int, same_site: str = "Strict", path: str = "/") -> str:
        """For the browser alone: no script reads it. `Strict`: it does not come with a request that another site sent here. `path`: it comes only with what lies there."""
        secure = "; Secure" if self.origin.startswith("https://") else ""
        return "%s=%s; Path=%s; Max-Age=%d; HttpOnly; SameSite=%s%s" % (self._cookie_name(name, path), value, path, seconds, same_site, secure)

    def no_cookie(self, name: str, same_site: str = "Strict") -> str: return self.cookie(name, "", 0, same_site)

    def cookie_of(self, request: Request, name: str, path: str = "/") -> str | None: return request.cookies.get(self._cookie_name(name, path))

    def only_from_here(self, request: Request) -> None:
        """Refuses what another site sent: a browser says with every write whose page sends it."""
        if request.headers.get("origin") != self.origin: raise Refusal(403, "not_from_here", "This came from another site.")

    def _cookie_name(self, name, path):
        """By `__Host-` a browser takes it only from this very host, never from one beside or below it. One with a path of its own may not be called so."""
        return ("" if not self.origin.startswith("https://") else "__Host-" if path == "/" else "__Secure-") + "brain-" + name


PATH = re.compile(r"/(?!/)[A-Za-z0-9\-._~/?=&%+,]{0,511}\Z")


def own_path(to) -> bool:
    """Whether this leads to a page of our own and nowhere else: a browser reads `//other.example` as another host."""
    return isinstance(to, str) and PATH.match(to) is not None


def form_of(request: Request) -> dict[str, list[str]]:
    """The fields of a form that was sent, each with all its values."""
    try: return urllib.parse.parse_qs(request.body.decode(), max_num_fields=1000)
    except ValueError as wrong: raise Refusal(400, "invalid", "This is not a form.") from wrong


def one(fields: dict[str, list[str]], name: str) -> str | None:
    """The value of a field that came once. One that came twice counts as none: two readers could each take another."""
    values = fields.get(name) or []
    return values[0] if len(values) == 1 else None
