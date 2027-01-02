"""A service where each customer has an address of their own, such as Salesforce: where does a person sign in there, and where do their calls go?

Its Connection says `host: "{org}"`. The person says where they sign in: at the address of the Connection, at one of `also`, or at their company's own. The
answer of that sign-in names the address of their data; it is kept beside their token, and a call of theirs goes there and nowhere else. An address counts only
when it ends as this file says, for all that ends so is the service's own: neither a page, an answer nor a Connection sends a key anywhere else.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

PLACE = "{org}"                    # what a Connection says in place of its host, as in shared/contracts/broker/broker.schema.json#then/properties/host/const
#: also: other addresses where everybody may sign in. ending: of a company's own address. said_in: the field of the answer that names it. seconds: how long
#: a token is taken to be good, for such an answer does not say it; a company may set less, and then a 401 tells
CLIENTS: dict[str, dict[str, Any]] = {
    "salesforce": {"also": ("test.salesforce.com",), "ending": ".my.salesforce.com", "said_in": "instance_url", "seconds": 3600},
}
_BEFORE_THE_ENDING = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?){0,3}")


def has(client) -> bool:
    return isinstance(client, str) and client in CLIENTS


def client_of(connection) -> str:
    """The client of a Connection without a host of its own, or ""."""
    credential = (connection or {}).get("credential")
    oauth = credential.get("oauth2") if isinstance(credential, dict) else None
    client = oauth.get("client") if isinstance(oauth, dict) else None
    return client if has(client) else ""


def is_one(client: str, host) -> bool:
    ending = CLIENTS[client]["ending"]
    return isinstance(host, str) and len(host) <= 253 and host.endswith(ending) and bool(_BEFORE_THE_ENDING.fullmatch(host[:-len(ending)]))


def sign_in_at(oauth: dict, where: str) -> dict:
    """The `oauth2` block of a Connection with both its addresses at `where`; "" is where the Connection says. ValueError: that is no address of this service."""
    client = oauth.get("client")          # a customer's own app has none, and one address
    if not has(client):
        if where:
            raise ValueError("this service has one address")
        return oauth
    if where and where not in CLIENTS[client]["also"] and not is_one(client, where):
        raise ValueError("not an address of this service")
    there = {name: "https://" + where + urlsplit(oauth[name]).path for name in ("authorize", "token")} if where else {}
    return {**oauth, **there, "lifetime": CLIENTS[client]["seconds"], "where": where}


def learned(oauth: dict, answer: dict, before: dict) -> dict:
    """What is kept beside the token: where they signed in, for it is renewed there, and the address of their data. `before`: what is kept already; a renewal
    that names no good address leaves it. {}: a service with one address. ValueError: a first sign-in that names none."""
    client = oauth.get("client")          # a customer's own app has none, and one address
    if not has(client):
        return {}
    said = answer.get(CLIENTS[client]["said_in"])
    url = urlsplit(said) if isinstance(said, str) else None
    host = url.netloc.lower() if url and url.scheme == "https" and url.path in ("", "/") and not url.query and not url.fragment else ""
    if not is_one(client, host):
        host = before.get("org", "")
    if not host:
        raise ValueError("the sign-in does not say where the data is")
    return {"org": host, "where": oauth.get("where", "")}


def goes_to(connection: dict, kept: dict) -> dict:
    """The Connection as this person calls it. Looked at again on every call: what is kept is trusted no more than what came."""
    client = client_of(connection)
    if not client:
        return connection
    return {**connection, "host": kept["org"]} if is_one(client, kept.get("org")) else connection
