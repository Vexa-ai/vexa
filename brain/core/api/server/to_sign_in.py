"""Where somebody goes who has to sign in first, and how they come back to the page they wanted."""

import html
from urllib.parse import quote

from core.api.request.forms import Page, Sent
from core.api.server.answer import address_of
from core.api.signin import link, provider
from core.api.signin.look import BY_A_LINK, page
from core.api.signin.login import Login


def sign_in_first(host, request) -> Page | Sent:
    """For a page that somebody opens who is not signed in: there and back again. With several services they choose."""
    if from_elsewhere(request): return once_more(request)
    return sign_in_page(host, address_of(request))


def sign_in_page(host, to, again: Login | None = None, says: str = "") -> Page | Sent:
    """Off to sign in, and back `to` this page of ours. `again`: they are signed in, and prove that it is still them, by the way they came; `says`: what for."""
    ways = [way for way in provider.providers(host) if again is None or way["id"] == again.way.service]
    more = "?to=%s%s" % (quote(to, safe=""), "&again=1" if again else "")
    if again and provider.by_link(again.address): return link.sign_in_again(host, to, again)
    if not ways: return page("Sign in", BY_A_LINK)
    if len(ways) == 1 and not again: return Sent(ways[0]["address"] + more)      # `again` answers a form, and a form of ours leads to no other site
    return page("Sign in again" if again else "Sign in", ("<p>%s</p>" % html.escape(says) if says else "") + "<p class='do%s'>%s</p>" % (
        " each" if len(ways) > 1 else "", "".join("<a href='%s'>Continue with %s</a>" % (html.escape(way["address"] + more, quote=True), html.escape(way["name"])) for way in ways)))


def from_elsewhere(request) -> bool: return request.headers.get("sec-fetch-site") in ("cross-site", "same-site")


def once_more(request) -> Page:
    """The cookie of a login does not come along when another site sent the browser here. So the page asks for itself once more: then the request is
    our own, and the login is there."""
    again = html.escape(address_of(request), quote=True)
    return page("One moment", "<meta http-equiv=refresh content='0; url=%s'><p><a href='%s'>Go on</a></p>" % (again, again))

