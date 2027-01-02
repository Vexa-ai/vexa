"""The services one can sign in with. Each is described by data.

Where a service is, and its secret, stand on the machine: whoever could change them from inside could come in as anybody. Which of them
are on, in what order and under what name, the Keepers set from inside.
"""

import json
import os
import re
import urllib.parse
from dataclasses import dataclass, field

from core.api.nodes.settings import value_of
from core.api.request import outside
from core.api.request.refusal import Refusal
from core.api.signin.host import Host


@dataclass(frozen=True)
class Service:
    """One service, by OpenID Connect. The page of this folder says how its file is written."""
    id: str
    name: str
    issuers: tuple[str, ...]        # the names it may sign its answers with. By the first one its people are known
    auth_url: str
    token_url: str
    client_id: str
    secret: str = field(repr=False)
    scope: str = "openid email profile"
    trusted: bool = False           # its word on an address also counts for others: what waits for that address is given out by it
    domains: tuple[str, ...] = ()   # only addresses in one of these, and all of them, whoever else may come in
    domain_claim: str = ""          # where it says that a domain is really theirs
    domain_hint: str = ""           # how it is told which domain we expect
    picture_host: str = ""          # pictures are taken from there alone


def providers(host: Host) -> list[dict]:
    """The services one can sign in with here, without anything secret. None: people come in by a link."""
    return [{"id": service.id, "name": name, "address": "%s/api/auth/signin/%s" % (host.origin, service.id)} for service, name in _on(host)]


def service_of(host: Host, id: str) -> Service:
    for service, _ in _on(host):
        if service.id == id: return service
    raise Refusal(404, "no_such_service", "One cannot sign in with this service here.")


def still_on(id: str, issuer: str) -> Service | None:
    """The service somebody came in by, while it is on and is still the same one."""
    return next((service for service, _ in _named() if service.id == id and service.issuers[0] == issuer), None)


def by_link(address: str = "") -> bool:
    """Whether this address comes in by a link that is made on the machine. Everybody does while no service is described there. Beside one only a made-up
    person does, where the machine says so: an address of `.test` belongs to nobody, so no service can ever confirm it."""
    return not _described() or bool(outside.outside().settings.get("made_up_people")) and address.endswith(".test")


def _on(host):
    """On the host of the confirm page only the trusted service can say who somebody is."""
    return [(service, name) for service, name in _named() if service.trusted or host.name == "main"]


def _named():
    """In the order of the Setting, with the names given there. Not set: all of them. A word that is not described on the machine is passed over."""
    known = {service.id: service for service in _described()}
    chosen = value_of("sign_in_services") if known else []
    if chosen is None: return [(service, service.name) for service in known.values()]
    return [(known[one["id"]], one["name"]) for one in chosen if one["id"] in known]


def _described(): return outside.outside().settings["signin_services"]


# ---- the files on the machine, read once at the start

OURS = ("link", "own")           # what somebody came by when it was no service
ID = re.compile(r"[a-z][a-z0-9-]{0,31}")
DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
WORD = re.compile(r"[a-z_]{1,32}")
MUST = {"id", "name", "issuers", "auth_url", "token_url", "client_id"}
MAY = {"scope", "trusted", "domains", "domain_claim", "domain_hint", "picture_host"}


def services_from(folder: str) -> tuple[Service, ...]:
    """`<id>.json` for each service, and its secret beside it in `<id>.secret`. A ValueError says which file is wrong and what is wrong
    in it, never what stands in the secret; server/start.py then does not start."""
    found, issuers = [], set()
    for file in sorted(name for name in os.listdir(folder) if name.endswith(".json")):
        try: service = _service(os.path.join(folder, file[:-len(".json")]))
        except (OSError, ValueError, TypeError) as wrong: raise ValueError("%s: %s" % (file, wrong)) from wrong
        same = issuers & {_bare(issuer) for issuer in service.issuers}
        if same: raise ValueError("%s: its issuer is another service's, and two would then answer for one person" % file)
        issuers |= {_bare(issuer) for issuer in service.issuers}
        found.append(service)
    if sum(service.trusted for service in found) > 1: raise ValueError("only one service may be trusted: it says who this Brain's own people are")
    return tuple(found)


def _service(path):
    with open(path + ".json", encoding="utf-8") as file: said = json.load(file)
    with open(path + ".secret", encoding="utf-8") as file: secret = file.read().strip()
    if not isinstance(said, dict) or not MUST <= set(said) <= MUST | MAY:
        raise ValueError("it must have %s and may have %s" % (", ".join(sorted(MUST)), ", ".join(sorted(MAY))))
    service = Service(**{key: tuple(value) if isinstance(value, list) else value for key, value in said.items()}, secret=secret)
    for right, wrong in (
            (ID.fullmatch(service.id) and service.id == os.path.basename(path), "id is the name of the file: 1 to 32 of a-z 0-9 -"),
            (service.id not in OURS, "id is a word of our own: %s" % ", ".join(OURS)),
            (secret, "its secret is empty"),
            (_plain(service.name, 200) and not set(service.name) & set("<>&\"'"), "name is 1 to 200 signs, none of < > & or a quote"),
            (_plain(service.client_id, 512), "client_id is 1 to 512 signs"),
            (_plain(service.scope, 200) and "openid" in service.scope.split(), "scope has openid in it"),
            (_all(service.issuers, lambda one: _plain(one, 512)) and service.issuers, "issuers is a list, not an empty one"),
            (_https(service.auth_url) and _https(service.token_url), "auth_url and token_url are https addresses without a query"),
            (isinstance(service.trusted, bool), "trusted is true or false"),
            (_all(service.domains, DOMAIN.fullmatch), "domains is a list of domains in small letters"),
            (not service.domain_claim or WORD.fullmatch(service.domain_claim), "domain_claim is the name of a claim"),
            (not service.domain_hint or WORD.fullmatch(service.domain_hint), "domain_hint is the name of a parameter"),
            (not service.picture_host or DOMAIN.fullmatch(service.picture_host), "picture_host is a domain")):
        if not right: raise ValueError(wrong)
    return service


def _plain(text, most): return isinstance(text, str) and 0 < len(text) <= most and text.isprintable()


def _all(values, fits): return isinstance(values, tuple) and all(isinstance(value, str) and fits(value) for value in values)


def _https(address):
    parts = urllib.parse.urlsplit(address) if _plain(address, 512) else None
    return bool(parts) and parts.scheme == "https" and bool(parts.hostname) and "@" not in parts.netloc and not parts.query and not parts.fragment


def _bare(issuer): return issuer.split("://")[-1].rstrip("/").lower()
