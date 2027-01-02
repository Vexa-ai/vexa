"""A program that will act for a person: an assistant, another MCP client.

It says who it is in one of two ways. It registers, and gets an id that carries what it said, so nothing is kept here. Or its id is the
address of a page of its own that says it (Client ID Metadata Document). Neither proves its name. What counts is where a key may go:
to this very computer, or to an address of the Setting `program_addresses`.

Many programs name several addresses at once, and this Brain knows only some of them. So a program may say what it likes here, and
whether a key goes there is asked when it is to go: before the page is drawn, at the yes, and with each key.
"""

import json
import urllib.parse
from typing import NamedTuple

from core.api.keys import encrypted
from core.api.nodes.settings import value_of
from core.api.request import open_web, outside, remembered
from core.api.request.a_minute import too_often
from core.api.request.refusal import Refusal
from core.api.signin.host import ON_THIS_COMPUTER, Host


def describe(host: Host) -> dict:
    """Where and how to ask: the .well-known addresses. One page for both that a program looks for, of the Brain (RFC 9728) and of where one
    signs in (RFC 8414): each takes what it knows."""
    at = issuer(host)
    return {
        "resource": resource(host), "resource_name": urllib.parse.urlsplit(host.origin).hostname, "authorization_servers": [at],
        "bearer_methods_supported": ["header"], "scopes_supported": ["brain"],
        "issuer": at, "authorization_endpoint": at + "/authorize", "token_endpoint": at + "/token", "registration_endpoint": at + "/register",
        "revocation_endpoint": at + "/revoke", "response_types_supported": ["code"],
        "response_modes_supported": ["query"], "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"], "authorization_response_iss_parameter_supported": True,
        "client_id_metadata_document_supported": True}


def register(host: Host, program: dict) -> dict:
    """The program says who it is (RFC 7591). It gets no secret: it could not keep one. The refusals here are in the words of OAuth."""
    addresses = program.get("redirect_uris")
    if not _are_addresses(addresses): raise Refusal(400, "invalid_redirect_uri", "redirect_uris: one to ten whole addresses")
    if sum(map(len, addresses)) > ADDRESSES_MOST: raise Refusal(400, "invalid_redirect_uri", "redirect_uris: together at most %d signs" % ADDRESSES_MOST)
    if program.get("token_endpoint_auth_method", "none") != "none":
        raise Refusal(400, "invalid_client_metadata", "token_endpoint_auth_method: none")
    grants = program.get("grant_types", ["authorization_code"])
    if not isinstance(grants, list) or not all(one in ("authorization_code", "refresh_token") for one in grants):
        raise Refusal(400, "invalid_client_metadata", "grant_types: authorization_code, refresh_token")
    now = int(outside.outside().clock())
    said = {"name": _name(program), "addresses": addresses, "number": outside.outside().chance(9).hex()}       # each registration is a program of its own
    id = encrypted.encrypt(said, host.key_for("program"), now + FOR_GOOD)
    return {"client_id": id, "client_id_issued_at": now, "redirect_uris": addresses, "client_name": said["name"], "response_types": ["code"],
            "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"], "scope": "brain"}


class Known(NamedTuple):
    """A program as it describes itself."""
    id: str
    name: str                   # not checked by anybody
    addresses: tuple[str, ...]  # where it would have its key. Whether one may go there: may_go_to
    described_at: str | None    # the host of its own page, when that is how it says who it is


def program_of(host: Host, id: str | None) -> Known | None:
    """None: nobody we know, or its page describes no program. 503 `busy`: its page cannot be read now."""
    if isinstance(id, str) and id.startswith("https://"): return _by_its_page(id)
    said = encrypted.decrypt(id, host.key_for("program"))
    return Known(id, said["name"], tuple(said["addresses"]), None) if said else None


def way_back(host: Host, id: str | None, address: str | None) -> tuple[Known, str]:
    """The program, and where its key goes. Both refusals are for the person to read, and never go on to that address: it may be anybody's."""
    program = program_of(host, id)
    address = program and _own_address(program, address)
    if not address: raise Refusal(400, "invalid", "This Brain does not know this program, or not the address its key would go to. Begin again from it.")
    if not may_go_to(address):
        raise Refusal(400, "invalid", "The key of this program would go to %s, and this Brain lets no key go there. If you know that address and trust it, ask a Keeper "
                      "of the Brain to add it, whole as it stands here, to the Setting program_addresses. Then begin again from the program." % address)
    return program, address


def _own_address(program, address):
    """One of those it named. On this computer the port may be another each time (RFC 8252, 7.3)."""
    if address is None: return program.addresses[0] if len(program.addresses) == 1 else None
    if address in program.addresses: return address
    if not _on_this_computer(address): return None
    same = any(_on_this_computer(own) and _without_port(own) == _without_port(address) for own in program.addresses)
    return address if same else None


def may_go_to(address: str) -> bool:
    """Exactly an address the Keepers let in, never a whole host; or this computer. What they change counts after some seconds."""
    return _on_this_computer(address) or address in value_of("program_addresses")


def issuer(host: Host) -> str: return host.origin + "/api/oauth"


def resource(host: Host) -> str: return host.origin + "/mcp"


ADDRESSES_MOST = 1024       # an id goes with the person into a cookie while they sign in, and must fit there
FOR_GOOD = 100 * 366 * 86400    # an id opens nothing by itself, so it has no end


def _name(said): return "".join(sign for sign in str(said.get("client_name") or "") if sign.isprintable())[:80]


def _parts(address):
    """None: it is no address at all, such as `https://[`."""
    try: parts = urllib.parse.urlsplit(address); parts.port
    except ValueError: return None
    return parts


def _are_addresses(said):
    return isinstance(said, list) and 0 < len(said) <= 10 and all(isinstance(one, str) and one.isprintable() and _parts(one) and _parts(one).scheme for one in said)


def _on_this_computer(address):
    parts = _parts(address)
    return bool(parts and len(address) <= 512 and parts.scheme == "http" and parts.hostname in ON_THIS_COMPUTER
                and "@" not in parts.netloc and not parts.query and not parts.fragment and address.isprintable() and not set(address) & set(" \\"))


def _without_port(address):
    parts = _parts(address)
    return parts.hostname, parts.path or "/"


# ---- its own page

PAGE_MOST = 10 * 1024                       # bytes; such a page has a dozen short lines
READ = remembered.Memory(3600, 1000)        # a page is read again after an hour
HELD = remembered.Memory(86400, 1000)       # and while it cannot be read, the one from before holds for a day
NO_PROGRAM = remembered.Memory(60, 1000)    # it describes none. Soon asked again: a program that hears so throws away what it has


def _by_its_page(id):
    if READ.get(id): return READ.get(id)
    if NO_PROGRAM.get(id): return None
    held, parts = HELD.get(id), _parts(id)
    if parts is None or not parts.hostname or len(parts.path) < 2 or len(id) > ADDRESSES_MOST: return None
    try:
        too_often("page of a program", parts.hostname, value_of("program_pages_a_minute"))          # one host uses up only its own share, and all strangers together only theirs
        if not held and not _is_known(parts.hostname): too_often("page of a strange program", "all", value_of("program_pages_in_all_a_minute"))
        found = _read(id, parts)
    except Refusal as no:
        if no.why in ("not_public", "too_big"): found = None
        elif held: return held
        else: raise Refusal(503, "busy", "The page of this program cannot be read now. Try again in a moment.") from no
    if found is None: NO_PROGRAM.keep(id, True)
    else: READ.keep(id, found); HELD.keep(id, found)
    return found


def _read(id, parts):
    """What a stranger names is read only from a public address, without going on to another one."""
    status, body = open_web.get_public(id, most=PAGE_MOST, seconds=5)
    if status == 429 or status >= 500: raise Refusal(503, "no_answer")
    try: said = json.loads(body) if status == 200 else None
    except ValueError: said = None
    if not isinstance(said, dict) or said.get("client_id") != id: return None
    addresses, how = said.get("redirect_uris"), said.get("token_endpoint_auth_methods_supported") or []
    without_secret = said.get("token_endpoint_auth_method", "none") == "none" or isinstance(how, list) and "none" in how
    if not without_secret or not _are_addresses(addresses): return None
    return Known(id, _name(said), tuple(addresses), parts.netloc)


def _is_known(hostname): return any(_parts(address).hostname == hostname for address in value_of("program_addresses"))
