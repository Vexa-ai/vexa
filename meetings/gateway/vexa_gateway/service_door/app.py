"""The door as an app of its own: check the key, find the call on a list, ask for a ticket where the call acts for
a person, and send it on with this deployment's own credentials.

    /health                      the door is open
    /to-flows/{path}             a service calls the flows engine, with the internal secret
    /{domain}/{path}             the flows engine calls a service, with the door's key

The engine never holds the internal secret, and a service never holds the engine's key: each is swapped here. Of
the caller's headers only the listed ones pass, so the user id is the only word on identity the engine can say.
The door listens on a port of its own, which no deployment publishes, and only where its key is set.
"""
from __future__ import annotations

import hmac
import json
import os
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

import httpx
from fastapi import FastAPI, Request, Response

from vexa_gateway import declared_settings
from vexa_gateway.admission import identity_headers
from vexa_gateway.logs import log_event
from vexa_gateway.routing.paths import tail_path
from vexa_gateway.service_door import subject_ticket
from vexa_gateway.service_door.calls import FLOWS_OUTBOUND, Bound, allowed, allowed_inbound, bound_row
from vexa_gateway.service_door.tickets import (FILE_ISSUERS, GRANT_REQUEST_HEADER, KEYS_DIR_ENV, Check, NotProven,
                                               Proof, SeenTickets, meeting_of, own_tickets, proven, ticket_checks)

SERVICE_KEY_HEADER = "x-vexa-service-key"
INTERNAL_SECRET_HEADER = "x-internal-secret"
FLOWS_KEY_ENV = "VEXA_FLOWS_SERVICE_KEY"
DOOR_PORT_ENV = "VEXA_GATEWAY_SERVICE_DOOR_PORT"
DEFAULT_DOOR_PORT = 8002

#: What a person's identity is signed with on a call to the Meeting API, in place of a key's own scopes.
DOOR_SCOPES = ("bot", "tx")

#: Values published in this repository for a secret. A key that holds one opens nothing.
PLACEHOLDERS = frozenset({"vexa-internal-secret", "lite-internal-secret", "changeme", "change-me", "CHANGE-ME",
                          "default", "secret"})

#: The headers that pass, by direction. Everything else a caller sent stays here.
DELEGATION_HEADER = "x-vexa-internal-accepts-delegation"   # to Identity only
OUTBOUND_HEADERS = frozenset({"content-type", "accept", "x-user-id", "x-trace-id", DELEGATION_HEADER})
INBOUND_HEADERS = frozenset({"content-type", "accept", "x-trace-id", "x-vexa-service"})
_RESPONSE_DROP = frozenset({"content-length", "transfer-encoding", "connection", "content-encoding"})

METHODS = ["GET", "POST", "PUT", "DELETE"]


def build_door_app(env: Optional[Mapping[str, str]] = None, *, identity_key=None) -> Optional[FastAPI]:
    """The production door, or None where this deployment has no flows engine."""
    env = os.environ if env is None else env
    if not (env.get(FLOWS_KEY_ENV) or "").strip():
        return None
    key = usable_key(env.get(FLOWS_KEY_ENV))
    if not key:
        raise RuntimeError(f"{FLOWS_KEY_ENV} is a published placeholder — refusing to open the door")
    return create_door_app(
        flows_key=key,
        internal_secret=env.get("INTERNAL_API_SECRET", ""),
        upstreams={"identity": env.get("ADMIN_API_URL", "http://admin-api:8001"),
                   "meetings": env.get("MEETING_API_URL", "http://meeting-api:8080")},
        flows_api_url=env.get("FLOWS_API_URL", ""),
        identity_key=identity_key,
        checks=ticket_checks(env.get(KEYS_DIR_ENV, ""), identity_key))


def door_port(env: Optional[Mapping[str, str]] = None) -> int:
    """The door's own port."""
    env = os.environ if env is None else env
    return declared_settings.integer(DOOR_PORT_ENV, DEFAULT_DOOR_PORT, env)


def usable_key(value: Optional[str]) -> str:
    """The key as configured, or empty when it is unset or a published placeholder."""
    key = (value or "").strip()
    return "" if key in PLACEHOLDERS else key


def create_door_app(*, flows_key: str, internal_secret: str, upstreams: Mapping[str, str],
                    flows_api_url: str = "", client: Optional[httpx.AsyncClient] = None,
                    identity_key=None, checks: Optional[Mapping[str, Check]] = None,
                    seen: Optional[SeenTickets] = None, clock: Optional[Callable[[], float]] = None) -> FastAPI:
    """The door over the given services. One with no address answers 404: it is not part of this deployment."""
    if not usable_key(flows_key):
        raise RuntimeError(f"{FLOWS_KEY_ENV} is unset or a published placeholder — the service door "
                           "does not open without a real key")
    if not usable_key(internal_secret):
        raise RuntimeError("INTERNAL_API_SECRET is unset — the service door forwards over the "
                           "internal tier and cannot without it")
    checks = dict(checks) if checks is not None else ticket_checks(identity_key=identity_key)
    if not any(issuer in checks for issuer in FILE_ISSUERS):
        log_event("subject_ticket_no_producer_keys", audience="system", level="warning", span="auth",
                  fields={"env": KEYS_DIR_ENV, "effect": "every bound flows call is refused"})
    door = _Door(flows_key=usable_key(flows_key), internal_secret=internal_secret,
                 upstreams={name: (url or "").rstrip("/") for name, url in upstreams.items()},
                 flows_url=(flows_api_url or "").rstrip("/"), client=client or httpx.AsyncClient(timeout=30.0),
                 identity_key=identity_key, checks=checks, seen=seen or SeenTickets(), clock=clock or time.time)

    app = FastAPI(title="Vexa gateway — service door", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "gateway-service-door"}

    app.add_api_route("/to-flows/{path:path}", door.to_flows, methods=METHODS)
    app.add_api_route("/{domain}/{path:path}", door.from_flows, methods=METHODS)
    app.add_exception_handler(Refused, _refusal)
    return app


class Refused(Exception):
    """The door does not let this call through."""

    def __init__(self, status: int, reason: str, request: Request, path: str, **more) -> None:
        super().__init__(reason)
        self.status = status
        self.body = {"reason": reason, "method": request.method, "path": path, **more}


async def _refusal(_request: Request, refused: Refused) -> Response:
    log_event("service_door_refused", audience="system", level="warning", span="auth", fields=refused.body)
    return _json(refused.status, {"detail": f"service door: {refused.body['reason']}", **refused.body})


class IdentityUnavailable(Exception):
    """Identity was not reached, or answered 5xx: the call may be tried again."""


class _Door:
    """The two directions, over one deployment's keys and addresses."""

    def __init__(self, *, flows_key: str, internal_secret: str, upstreams: Dict[str, str], flows_url: str,
                 client: httpx.AsyncClient, identity_key, checks: Mapping[str, Check], seen: SeenTickets,
                 clock: Callable[[], float]) -> None:
        self._flows_key = flows_key
        self._internal = {INTERNAL_SECRET_HEADER: internal_secret}
        self._upstreams = upstreams
        self._flows_url = flows_url
        self._client = client
        self._identity_key = identity_key
        self._checks = checks
        self._seen = seen
        self._clock = clock

    async def to_flows(self, path: str, request: Request) -> Response:
        """A service's call to the flows engine: the engine's key takes the place of the internal secret."""
        tail, malformed = tail_path(path, request)
        if malformed is not None:
            return malformed
        target = "/" + tail
        if not _same(request.headers.get(INTERNAL_SECRET_HEADER), self._internal[INTERNAL_SECRET_HEADER]):
            raise Refused(403, "internal_secret_required", request, target)
        if not self._flows_url:
            raise Refused(404, "flows_not_deployed", request, target)
        if not allowed_inbound(request.method, target):
            raise Refused(403, "not_on_the_allow_list", request, target, domain="flows")
        headers = {**_passed(request, INBOUND_HEADERS), SERVICE_KEY_HEADER: self._flows_key}
        return await self._send(request, self._flows_url + target, headers)

    async def from_flows(self, domain: str, path: str, request: Request) -> Response:
        """The engine's call to a service: with the person's signed identity to the Meeting API, with the
        internal secret to Identity."""
        tail, malformed = tail_path(path, request)
        if malformed is not None:
            return malformed
        target = "/" + tail
        if not _same(request.headers.get(SERVICE_KEY_HEADER), self._flows_key):
            raise Refused(403, "service_key_required", request, target, domain=domain)
        if domain not in FLOWS_OUTBOUND:
            raise Refused(404, "unknown_domain", request, target, domain=domain)
        if not allowed(domain, request.method, target):
            raise Refused(403, "not_on_the_allow_list", request, target, domain=domain)
        base = self._upstreams.get(domain, "")
        if not base:
            raise Refused(404, "domain_not_deployed", request, target, domain=domain)

        bound = bound_row(domain, request.method, target)
        proof = await self._prove(domain, request, target, *bound) if bound else None
        headers = _passed(request, OUTBOUND_HEADERS)
        if domain == "meetings":
            headers.pop(DELEGATION_HEADER, None)
            headers.update(await self._person(headers.pop("x-user-id", ""), request, target))
        else:
            headers.update(self._internal)
        log_event("service_door_forwarded", audience="system", level="debug", span="proxy",
                  fields={"domain": domain, "method": request.method, "path": target})
        answer = await self._send(request, base + target, headers)

        if proof and proof.once_key and 200 <= answer.status_code < 300:
            self._seen.spend(proof.once_key, proof.claims["exp"], self._clock())
        if (domain, request.method, target) == ("identity", "POST", "/internal/validate"):
            self._add_own_tickets(request, answer)
        return answer

    async def _prove(self, domain: str, request: Request, path: str, row: Bound, segments: List[str]) -> Proof:
        """The ticket that allows a call for a person. The person is named by the row's body field, or by
        ``X-User-Id``; where both are given they must agree."""
        refusal = {"domain": domain, "cls": row.ticket_class}
        body = _parsed(await request.body())
        subject = str(request.headers.get("x-user-id") or "").strip()
        if row.subject_field:
            named = str(body.get(row.subject_field) or "").strip() if isinstance(body, dict) else ""
            if subject and subject != named:
                raise Refused(403, "subject_ticket_refused", request, path, **refusal, why=["subject_header_disagrees"])
            subject = named
        if not subject:
            raise Refused(400, "subject_required", request, path, domain=domain)
        try:
            proof = await proven(request.headers.get(subject_ticket.HEADER), row, subject,
                                 meeting_of(row, segments, body), checks=self._checks, seen=self._seen,
                                 now=self._clock(), address_of=self._address_of)
        except IdentityUnavailable:
            raise Refused(503, "identity_unavailable", request, path, domain=domain) from None
        except NotProven as error:
            why = {} if error.why is None else {"why": error.why}
            raise Refused(403, error.reason, request, path, **refusal, **why) from None
        log_event("subject_ticket_admitted", audience="system", level="debug", span="auth",
                  fields={"domain": domain, "method": request.method, "path": path, "cls": row.ticket_class,
                          "iss": proof.claims["iss"], "evt": proof.claims.get("evt", "")})
        return proof

    async def _person(self, user_id: str, request: Request, path: str) -> dict:
        """The person's identity as Identity answers it, signed by this gateway with ``DOOR_SCOPES``, so the
        Meeting API checks limits and workspaces as it does for anyone."""
        user_id = user_id.strip()
        if not user_id.isdigit():
            raise Refused(400, "subject_required", request, path, domain="meetings")
        try:
            user = await self._ask_identity(f"/internal/users/{user_id}/identity")
        except IdentityUnavailable:
            raise Refused(503, "identity_unavailable", request, path, domain="meetings") from None
        if user.get("user_id") is None:
            raise Refused(403, "subject_unknown", request, path, domain="meetings")
        user = {name: value for name, value in user.items() if name not in ("credential_class", "key_id")}
        return identity_headers(self._identity_key, {**user, "scopes": list(DOOR_SCOPES)})

    async def _address_of(self, user_id: str) -> str:
        """The person's address, for a ticket that names one; empty when Identity does not say."""
        if not user_id.isdigit():
            return ""
        answer = await self._ask_identity(f"/internal/users/{user_id}/email")
        return str(answer.get("email") or "").strip().lower()

    async def _ask_identity(self, path: str) -> dict:
        """Identity's answer, or nothing where it is not deployed or does not know the person. Raises
        IdentityUnavailable when it is not reached or answers 5xx, which says nothing of the person."""
        base = self._upstreams.get("identity", "")
        if not base:
            return {}
        try:
            answer = await self._client.get(base + path, headers=self._internal)
        except httpx.RequestError as error:
            raise IdentityUnavailable(type(error).__name__) from None
        if answer.status_code >= 500:
            raise IdentityUnavailable(str(answer.status_code))
        body = _parsed(answer.content) if answer.status_code == 200 else None
        return body if isinstance(body, dict) else {}

    def _add_own_tickets(self, request: Request, answer: Response) -> None:
        if answer.status_code == 200 and self._identity_key is not None:
            wanted = str(request.headers.get(GRANT_REQUEST_HEADER) or "").strip()
            answer.headers.update(own_tickets(self._identity_key, _parsed(answer.body), grant=wanted))

    async def _send(self, request: Request, url: str, headers: dict) -> Response:
        """Forward the call and return the answer as it came."""
        try:
            answer = await self._client.request(request.method, url, headers=headers,
                                                params=dict(request.query_params) or None,
                                                content=await request.body())
        except httpx.TimeoutException:
            return _json(504, {"detail": "upstream timeout", "reason": "upstream_timeout"})
        except httpx.RequestError as error:
            return _json(502, {"detail": f"upstream unreachable: {type(error).__name__}",
                               "reason": "upstream_unreachable"})
        kept = {name: value for name, value in answer.headers.items() if name.lower() not in _RESPONSE_DROP}
        return Response(content=answer.content, status_code=answer.status_code, headers=kept)


def _same(presented: Optional[str], expected: str) -> bool:
    return bool(presented) and hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))


def _passed(request: Request, names: frozenset) -> dict:
    return {name.lower(): value for name, value in request.headers.items() if name.lower() in names}


def _parsed(raw: bytes) -> Any:
    """A JSON body, or None when there is none that can be read."""
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _json(status: int, body: Mapping[str, Any]) -> Response:
    return Response(content=json.dumps(body), status_code=status, media_type="application/json")
