"""To that service and back. People and programs both go this way.

What we need when they are back goes with the browser, closed into a cookie of its own. So nothing is written for somebody who only
left, and an answer opens for the browser that left and for no other.
"""

import hashlib
import hmac
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from core.api.keys import encrypted
from core.api.keys.as_text import bytes_of, text_of
from core.api.nodes.settings import value_of
from core.api.request import fault, outside, time_limit, transaction
from core.api.request.forms import SIGNING_IN, Request, Sent
from core.api.request.refusal import Refusal
from core.api.signin import login as logins
from core.api.signin import provider
from core.api.signin.admit import ADDRESS
from core.api.signin.forms import Proved
from core.api.signin.host import Host, one, own_path


def send_to(host: Host, service_id: str, back: dict) -> Sent:
    """Sends the person there. `back`: `why` they go, the page of ours to come back `to`, what to `keep`, and the `login` they have now."""
    service, why, login = provider.service_of(host, service_id), back["why"], back.get("login")
    if why in ("again", "add") and login is None: raise Refusal(401, "sign_in", "Sign in.")
    if why != "signin" and not service.trusted: raise Refusal(403, "not_by_this_service", "This cannot be done by way of this service.")
    if not own_path(back["to"]): raise Refusal(400, "bad_address", "One can come back only to a page of this Brain.")

    chance = outside.outside().chance
    state, verifier, nonce = (text_of(chance(32)) for _ in range(3))
    ask = {"client_id": service.client_id, "redirect_uri": _way_back(host, service), "response_type": "code", "scope": service.scope,
           "state": state, "nonce": nonce, "code_challenge": text_of(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
    if why != "signin": ask |= {"prompt": "login", "max_age": "0"}      # prove yourself anew: a service that knows them already would only wave them on
    expected = service.domains or (value_of("own_domains") if value_of("let_in") == "nobody" else ())
    if service.domain_hint and len(expected) == 1: ask[service.domain_hint] = expected[0]       # so that it offers the right account first

    left, may_take = int(outside.outside().clock()), value_of("connect_minutes") * 60
    kept = {"service": service.id, "state": state, "verifier": verifier, "nonce": nonce, "left": left, "until": left + may_take, "why": why, "to": back["to"],
            "keep": back.get("keep") or {}, "asked_by": logins.to_keep(login) if why in ("again", "add") else None}
    closed = encrypted.encrypt(kept, host.key_for(COOKIE), left + may_take)
    if len(closed) > COOKIE_MOST: raise Refusal(400, "invalid", "This is more than a browser can keep while you sign in.")
    # Lax: the way back begins on another site, and a Strict cookie would not come with it.
    return Sent("%s?%s" % (service.auth_url, urllib.parse.urlencode(ask)), (host.cookie(COOKIE, closed, may_take, "Lax"),))


def came_back(host: Host, service_id: str, request: Request) -> Proved:
    """Who it is, by the checked answer. It is taken once, and only from the browser that left."""
    service = provider.service_of(host, service_id)
    kept = encrypted.decrypt(host.cookie_of(request, COOKIE), host.key_for(COOKIE))
    state, code = one(request.query, "state"), one(request.query, "code")
    if not kept or kept["service"] != service.id or not state or not hmac.compare_digest(kept["state"].encode(), state.encode()): raise _start_again()
    if not code: raise _start_again()           # they said no there
    with transaction.as_caller(SIGNING_IN) as base:
        key = hashlib.sha256(("way back\0" + state).encode()).hexdigest()
        if not base.execute("SELECT core_use_once(%s, to_timestamp(%s))", (key, kept["until"]))[0][0]: raise _start_again()

    said = _claims(service, _asked(service, {"grant_type": "authorization_code", "code": code, "code_verifier": kept["verifier"],
                                             "redirect_uri": _way_back(host, service)}), kept["nonce"])
    address = said.get("email")
    if said.get("email_verified") is not True or not isinstance(address, str) or not ADDRESS.fullmatch(address.lower()):
        raise Refusal(403, "address_not_confirmed", "%s has not confirmed your email address." % service.name)
    asked_by = logins.from_kept(kept["asked_by"]) if kept["asked_by"] else None
    if asked_by and logins.is_over(host, asked_by): asked_by = None
    return Proved(service.id, service.issuers[0], said["sub"], address.lower(), service.trusted, _domain(service, said), _name(said), _picture(service, said),
                  kept["why"] != "signin" and _proved_anew(said, kept["left"]), int(outside.outside().clock()), kept["why"], kept["to"], kept["keep"], asked_by,
                  (host.no_cookie(COOKIE, "Lax"),))


def wanted(host: Host, request: Request) -> str:
    """The page of ours for which they left, when what went along is still there. Else the first page."""
    kept = encrypted.decrypt(host.cookie_of(request, COOKIE), host.key_for(COOKIE))
    return kept["to"] if kept else "/"


COOKIE = "away"
COOKIE_MOST = 3800          # a browser drops a cookie of more than 4096 signs, its name and rules included
ANSWER_MOST = 65536         # bytes: what a service says of one person is a few thousand
APART = 60                  # seconds by which the clock of a service may differ from ours
JUST_NOW = 300              # what a service calls "just now" may be so old


def _way_back(host, service): return "%s/api/auth/callback/%s" % (host.origin, service.id)


def _start_again(): return Refusal(403, "start_again", "You are not signed in.")


def _asked(service, form) -> dict:
    """The code for the answer, straight from the service. No redirect is followed. Its secret goes only there."""
    data = urllib.parse.urlencode({**form, "client_id": service.client_id, "client_secret": service.secret}).encode()
    ask = urllib.request.Request(service.token_url, data=data, headers={"Accept": "application/json"})
    try:
        with outside.outside().sign_in.open(ask, timeout=min(10, max(1, time_limit.time_left()))) as answer: said = json.loads(answer.read(ANSWER_MOST))
    except urllib.error.HTTPError as no:
        fault.say_no("signin", no.code, _word(no))       # a wrong secret on the machine shows here and nowhere else
        raise (_start_again() if no.code < 500 else _no_answer(service)) from no
    except (OSError, ValueError) as none:
        fault.say_fault("signin", none, None)
        raise _no_answer(service) from none
    return said if isinstance(said, dict) else {}


def _word(no):
    try: return json.loads(no.read(ANSWER_MOST)).get("error")
    except (OSError, ValueError, AttributeError): return None


def _no_answer(service): return Refusal(503, "no_answer", "%s does not answer, so you are not signed in." % service.name)


def _claims(service, answer, nonce) -> dict:
    """What the service says about them. Its signature is not looked at: the answer came straight from its own address, over TLS (OpenID
    Connect Core, 3.1.3.7). That it is for us, for this very time and still holds, is."""
    try: said = json.loads(bytes_of(answer["id_token"].split(".")[1]))
    except (KeyError, AttributeError, IndexError, ValueError): raise _start_again() from None
    right = (isinstance(said, dict) and said.get("iss") in service.issuers and said.get("aud") == service.client_id
             and isinstance(said.get("nonce"), str) and hmac.compare_digest(said["nonce"].encode(), nonce.encode())
             and _seconds(said, "exp") is not None and said["exp"] > outside.outside().clock() - APART
             and isinstance(said.get("sub"), str) and 0 < len(said["sub"]) <= 255)
    if not right: raise _start_again()
    return said


def _proved_anew(said, left):
    """They typed their password just now, and were not only waved on.

    `auth_time` says it, and when it is there it alone decides. Some services never send it. Then the answer itself must have been made
    after they left from here, with our wish that they prove themselves anew. That is weaker: somebody at this same browser could take the
    wish out of the address. A stolen cookie alone is still not enough for it."""
    now = outside.outside().clock()
    if "auth_time" in said:
        at = _seconds(said, "auth_time")
        return at is not None and now - JUST_NOW <= at <= now + APART
    at = _seconds(said, "iat")
    return at is not None and max(now - JUST_NOW, left - APART) <= at <= now + APART


def _seconds(said, name):
    value = said.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _domain(service, said):
    domain = said.get(service.domain_claim) if service.domain_claim else None
    return domain.lower() if isinstance(domain, str) and len(domain) <= 253 else None


def _name(said):
    name = said.get("name")
    if not isinstance(name, str): return None
    return " ".join("".join(sign if sign.isprintable() else " " for sign in name).split())[:200] or None


def _picture(service, said):
    """Only from the service's own host of pictures: whoever looks at a person must not be led to ask another one."""
    picture = said.get("picture")
    if not service.picture_host or not isinstance(picture, str) or len(picture) > 2048: return None
    right = r"https://([a-z0-9-]+\.)+%s/[A-Za-z0-9._~/=+%%-]+" % re.escape(service.picture_host)
    return picture if re.fullmatch(right, picture) else None
