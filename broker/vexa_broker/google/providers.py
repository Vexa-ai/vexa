"""The OAuth engine: consent, the exchange of a code, and renewal, for whatever client a Connection names.

OAuth comes only from data: a node's `credential.oauth2` (the contract's shape and its per-client allow-list, checked by fits), held
to its client's allow-list on this deployment (oauth_clients.v1, a reviewed deploy file read at boot; `held`). Per client it lists the
authorize and exchange endpoints, the scope ceiling and the allowed values of each extra parameter, so a vouched edit of the node (or a
package's Connection) can neither send a consent or a code elsewhere nor ask for more than the client may. A block outside it is
refused with fixed words. The client pair is the deployment's (settings.oauth_client);
a person's grant lives in the credential store.

A refusal the person can act on is `ProviderError` (answered 409). An upstream that is unreachable, rate limiting, or answering
with something unusable is `faults.UpstreamFault` (502/503): reconnecting does not fix an outage, so it is never reported as if it
would.
"""
from __future__ import annotations

import time
from urllib.parse import urlencode

import httpx

from ..calls import declared_call
from ..connections import own_address
from ..outside import address as ssrf
from ..outside.faults import UpstreamFault
# The pieces every adapter shares (`provider_base`), and the change-feed adapter of the sensor route (until it retires),
# re-exported: callers and tests address them as `providers.<name>`.
from .provider_base import ProviderError, NO_ANSWER, fault_for_status
from .calendar_sync import calendar_changes  # noqa: F401


def authorize(o: dict, client: dict, redirect: str, state: str, challenge: str) -> str:
    """the consent link of an `oauth2` block: its endpoint, its scopes and extra parameters, and the engine's own"""
    args = {**(o.get("params") or {}),
            "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
            "scope": " ".join(o["scopes"]), "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    return o["authorize"] + "?" + urlencode(args)


#: The ceiling of a consent whose person chose the scopes on the provider's page of their own operator's application: what was
#: granted beyond the request is kept. Named, so that a ceiling that is merely missing never means this.
ANY_SCOPE = object()


def _kept(o: dict, result: dict, refresh, unechoed, ceiling, widened) -> dict:
    access = result.get("access_token")
    if not isinstance(access, str) or not access or result.get("token_type", "").lower() != "bearer":
        raise UpstreamFault("provider", "bad_answer", "Provider did not return a usable authorization; try again later")
    required = {s.lower() for s in o["scopes"]} - {s.lower() for s in unechoed}
    granted = {s.lower() for s in result.get("scope", "").split()}
    if not refresh and not required.issubset(granted):
        raise ProviderError("Required permission was not granted; reconnect this account")
    if ceiling is not ANY_SCOPE and not granted <= {s.lower() for s in ceiling}:
        if widened is not None:
            widened([t for t in (result.get("refresh_token"), access) if isinstance(t, str) and t])
        raise ProviderError("Granted permission is wider than allowed")
    if result.get("refresh_token") is not None and not isinstance(result["refresh_token"], str):
        raise ValueError("refresh_token")
    return {"access_token": access, "refresh_token": result.get("refresh_token") or refresh,
            "expires_at": time.time() + max(0, int(result.get("expires_in", o.get("lifetime", 0)))),
            "scope": result.get("scope", "")}


class Declined(ProviderError):
    """the token endpoint gave no tokens. `error` is the code it named (RFC 6749 5.2), such as invalid_grant; "" when it named none"""

    def __init__(self, words: str, error: str):
        super().__init__(words)
        self.error = error


def _error_of(response) -> str:
    try:
        said = response.json()
    except ValueError:
        return ""
    error = said.get("error") if isinstance(said, dict) else None
    return error if isinstance(error, str) else ""


def tokens(o: dict, client: dict, *, ceiling, unechoed=(), code=None, verifier=None, redirect=None, refresh=None, http=None,
           widened=None, basic=False, before=None) -> dict:
    """a code exchanged at the block's exchange endpoint (or a refresh): the grant to keep. The first consent must prove every scope
    of the block was granted (but those its client never echoes, `unechoed`); a refresh may omit them. Whatever is granted must lie
    within `ceiling` (the client's scope ceiling), else nothing is kept, and `widened` (when given) is handed the tokens to revoke. `before`: the grant
    that a refresh takes the place of. The call leaves through the same egress as every data call (declared_call.egress)."""
    # basic: the client authenticates with HTTP Basic (RFC 6749 2.3.1), its secret never in the form
    form = ({} if basic else {"client_id": client["client_id"], "client_secret": client["client_secret"]}) | {
        "grant_type": "refresh_token" if refresh else "authorization_code"}
    if refresh:
        form["refresh_token"] = refresh
    else:
        form.update(code=code, code_verifier=verifier, redirect_uri=redirect)
    try:
        if http is None:
            transport = declared_call.egress()
            with httpx.Client(transport=transport, timeout=15, follow_redirects=False, trust_env=False) as session:
                return tokens(o, client, ceiling=ceiling, unechoed=unechoed, code=code, verifier=verifier, redirect=redirect,
                              refresh=refresh, http=session, widened=widened, basic=basic, before=before)
        response = http.post(o["token"], data=form, auth=(client["client_id"], client["client_secret"]) if basic else None)
        if response.status_code == 429 or response.status_code >= 500:
            raise fault_for_status(response.status_code, "Provider authorization is unavailable; try again later")
        if response.status_code != 200:
            raise Declined("Authorization failed; reconnect this account", _error_of(response))
        answer = response.json()
        return {**_kept(o, answer, refresh, unechoed, ceiling, widened), **own_address.learned(o, answer, before or {})}
    except (*NO_ANSWER, ssrf.SSRFError):
        # an address outside the public ones is not reached at all: the endpoint cannot be reached, as a network fault
        raise UpstreamFault("provider", "unreachable", "Provider authorization is unavailable; try again later") from None
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        raise UpstreamFault("provider", "bad_answer", "Provider authorization is unavailable; try again later") from None


def refresh(o: dict, client: dict, value: dict, *, ceiling, unechoed=(), http=None) -> dict:
    o = own_address.sign_in_at(o, value.get("where", ""))          # a token is renewed where it was given
    result = tokens(o, client, ceiling=ceiling, unechoed=unechoed, refresh=value["refresh_token"], http=http, before=value)
    result["scope"] = result.get("scope") or value.get("scope", "")
    return result


def owner_of(node: dict, o: dict, value: dict, person: str) -> str:
    """whose grant `value` is: the block's declared call (`account`), made with it, and the string at its path, or "". Raises
    grants.Refused or grants.Failed as the call does."""
    who = o["account"]
    return at(declared_call.call(own_address.goes_to(node, value), who["call"], {}, value["access_token"], person=person), who["at"])


def at(answer, path: str) -> str:
    """the string at a dot path of an answer (a number indexes a list), or "" when there is none"""
    v = answer
    for k in path.split("."):
        if isinstance(v, dict):
            v = v.get(k)
        elif isinstance(v, list) and k.isdigit() and int(k) < len(v):
            v = v[int(k)]
        else:
            return ""
    return v if isinstance(v, str) and 0 < len(v) <= 320 and not any(ord(c) < 32 for c in v) else ""


