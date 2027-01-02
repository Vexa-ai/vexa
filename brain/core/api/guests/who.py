"""Who looks at a Site: a person who signed in, or whoever has a link to it. And the key of such a link.

A link is a Node that the maker of a Site tied to it. Its key is written down nowhere: it is the id of that Node, closed for this one purpose, and it opens
only while the database lets that Node see the Site."""

from typing import NamedTuple

from core.api.keys.encrypted import decrypt, encrypt
from core.api.nodes import asked
from core.api.nodes.form import NOT_FOUND
from core.api.nodes.settings import value_of
from core.api.request.a_minute import place_of, too_often
from core.api.request.forms import SIGNING_IN, Caller, Request
from core.api.request.outside import outside
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.signin.host import Host

FOR_GOOD = 1 << 40              # a key has no end of its own: it ends with its Node, or when that is tied to the Site no more
COOKIE = "site"


class Guest(NamedTuple):
    caller: Caller              # through "site": the database shows what is in this Site, as its maker sees it, and nothing else
    counted_as: str             # whose askings are counted together
    signed_in: str | None = None                # who is signed in at the browser that came by a link


def guest_of(host: Host, request: Request, site: str, login=None) -> Guest:
    """* Who looks. Its maker is handed the Site that is to take the place of this one, if there is one: it is asked as any other. Of others the cookie of a link comes first;
    where it opens nothing any more, who is signed in. Each asking is counted here."""
    guests, site = [], asked.id_of(site, "site")
    kept = decrypt(host.cookie_of(request, COOKIE, _path(site)), _key("site"))
    if kept and kept["site"] == site: guests.append(Guest(_caller(kept["link"], site), "link " + kept["visit"], signed_in=login and login.account))
    if login: guests.append(Guest(_caller(login.account, site), login.account))
    if not guests: raise Refusal(401, "sign_in", "Sign in, or open the link you were given.")
    coming = _next(guests[-1].caller) if login else None
    if coming: guest = Guest(_caller(login.account, coming), login.account)
    else: guest = guests[0] if len(guests) == 1 or _sees(guests[0].caller) else guests[1]
    too_often("site", guest.counted_as, value_of("site_asks_a_minute"))
    return guest


def opened(guest: Guest) -> bool:
    """Notes that they were there, and says whether it did: not for the maker of the Site. Only then the page says that its maker is told."""
    with as_caller(SIGNING_IN) as base:
        [row] = base.execute("SELECT core_note_opened(%s, %s, %s) AS noted", (guest.caller.site, guest.caller.account, guest.signed_in))
    return row.noted


def enter(host: Host, request: Request, site: str, key) -> str:
    """* The cookie for whoever shows the key of a link: for this Site alone, and no script reads it. A key that opens nothing is answered as no Site is."""
    host.only_from_here(request)
    too_often("site key", place_of(request.came_from), value_of("site_keys_a_minute"))
    site, said = asked.id_of(site, "site"), decrypt(key, _key("link"))
    if not said or not _sees(_caller(said["link"], site)): raise not_there()
    lives = value_of("site_visit_hours") * 3600
    kept = encrypt({"link": said["link"], "site": site, "visit": outside().chance(16).hex()}, _key("site"), int(outside().clock()) + lives)
    return host.cookie(COOKIE, kept, lives, path=_path(site))


def key_of(caller: Caller, site: str, link: str) -> dict:
    """* {"key"}: that of a link, for the maker of the Site alone, by their own hand in a browser."""
    site, link = asked.id_of(site, "site"), asked.id_of(link, "link")
    with as_caller(caller) as base: [row] = base.execute("SELECT core_is_my_link(%s, %s) AS mine", (site, link))
    if not row.mine: raise not_there()
    return {"key": encrypt({"link": link}, _key("link"), FOR_GOOD)}


def not_there() -> Refusal:
    """One answer for all a guest does not get, whatever the reason."""
    return Refusal(404, "not_found", NOT_FOUND)


def _caller(who, site): return Caller(who, "site", site=site)


def _sees(caller): return bool(_found(caller, "SELECT id FROM core_access(ARRAY[%s]::uuid[])", caller.site))
def _next(caller): return next((row.id for row in _found(caller, "SELECT id FROM core_site_next()")), None)


def _found(caller, sql, *values):
    """An Account or a link that has ended is told as 401 by the database, and here it only finds nothing."""
    try:
        with as_caller(caller) as base: return base.execute(sql, values)
    except Refusal as no:
        if no.status != 401: raise
        return []


def _key(purpose): return outside().keys.encrypting.of(purpose)
def _path(site): return "/shared/" + site
