"""The credential broker's HTTP front door (credential-broker.v1): the app factory.

Every route except the two probes (GET /health, GET /ready) and a sender's POST to a hook
(`/hooks/hk_…`, verified by its own signature in `hooks/receive.py`) requires an X-Vexa-Assertion signed
with a role key; the role decides what the caller may do (contract `x-routes`). An agent-role call
must ALSO carry the gateway's signed identity (gateway-identity.v1 `X-Vexa-Identity`) naming the
same person as the assertion's actor. On the agent role that identity must also have a person in
the loop (a worker dispatched without one may only list connections). broker.v1 `POST /request` is
checked by the brain core's Ed25519 signature in its route (`calls/request.py`). The broker owns three things nobody else writes:
connection metadata and its audit trail (metadata.sqlite), the credential store (ADR-0040), and
the OAuth state that binds a consent to the browser session that started it.

This module wires the assertion middleware, the error handlers and the probes, and includes
the routes (`connect/accounts.py`, `routes_sensors.py`, `hooks/receive.py`, `calls/request.py`);
the shared state and checks are `broker.py`, the request bodies `models.py`. The app it builds
serves exactly the owned routes of `broker-routes.v1.json` (`routes.py`) or is refused. A deployment whose own
service signs the calls has a route table of its own (`own_caller/`), never together with a brain's.

No route returns a stored credential to its caller, except those `broker-routes.v1.json` classes as a
`credential-handout`, each with its owner and ruling. The saved sign-ins of meeting bots are one: a door of
their own (`bots/`), mounted only when the deployment gives it its key. Errors are fixed sentences and never echo input. Every refusal and every fault is logged as a typed line — source, kind,
route — and never with a value.
"""
from __future__ import annotations

import hmac
import re

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .door import assertion, identity_token
from . import assemble, bots, routes as route_table
from .connect import accounts as routes_connections, grant, own_key as own_keys
from .google import providers, routes_sensors
from .held import door as routes_held
from .hooks import receive as routes_hooks
from . import own_caller
from .calls import recap as routes_recap, request as routes_request
from .broker import Broker, route_of, shared, signed_session, unwatched
from .outside.faults import UpstreamFault
from .obs import TraceMiddleware, log_event, set_session
from .door.refusals import OWN_ROUTE, ReasonedError, refusal_reason
from .store import StoreUnavailable


#: The probes an orchestrator calls without an assertion. Liveness is the process; readiness is the
#: credential store answering.
PROBES = ("/health", "/ready")
#: The one other route without an assertion: a sender posting to a person's hook. The sender's
#: signature, checked by the route against the hook's secret, is its only credential
#: (`hooks/receive.py`). Anything else under /hooks needs an assertion like every route.
HOOK_PATH = re.compile(r"^/hooks/hk_[0-9a-f]{32}$")


def _signed_in_the_call(method: str, path: str) -> bool:
    """A brain's routes whose only credential is a signature in the call, checked by the route: the core's Ed25519 one over the body
    (`calls/request.py`, `calls/lines.py`, `calls/recap.py`, `held/door.py`), or a sender's to a hook. ``path`` is the raw scope path, the one the
    router matches (`request.url.path` is rebuilt and loses \\t\\r\\n)."""
    return method == "POST" and (path in ("/request", "/stream", "/bytes", own_keys.PATH, routes_recap.PATH, *routes_held.PATHS.values())
                                 or HOOK_PATH.fullmatch(path) is not None)


def create_app(broker: Broker, routes: str, door=None) -> FastAPI:
    spec = route_table.load()
    route_table.check_deployment(routes, spec)
    app = FastAPI(title="credential-broker", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.broker = broker
    b = broker
    own = routes == "own"
    own_elsewhere = route_table.own_elsewhere(spec, routes)
    bots_door = bots.Door(b.settings.bots_key_file) if b.settings.bots_key_file else None

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        # Validation errors must not echo credential-bearing input.
        return JSONResponse({"detail": "Invalid request fields"}, 422)

    @app.exception_handler(ReasonedError)
    async def reasoned(request, exc):
        # `reason` is the caller's to act on (`door/refusals.py`); `detail` stays the person's sentence.
        return JSONResponse({"detail": exc.detail, "reason": exc.reason}, exc.status_code)

    @app.exception_handler(providers.ProviderError)
    async def provider_refusal(request, exc):
        # The person can act on it (reconnect, grant a permission, fix an argument).
        b.refused("provider", "refused", route_of(request.url.path))
        return JSONResponse({"detail": str(exc), "reason": refusal_reason(str(exc))}, 409)

    @app.exception_handler(UpstreamFault)
    async def upstream_fault(request, exc):
        # Google is down or answered unusably: 503/502, never a reconnect.
        b.fault(exc.source, exc.kind, route=route_of(request.url.path))
        return JSONResponse({"detail": str(exc), "reason": "provider_error"}, exc.status)

    @app.middleware("http")
    async def boundaries(request: Request, call_next):
        if request.method == "GET" and request.url.path in PROBES:
            return await call_next(request)
        if own_elsewhere(request.method, request.scope.get("path", "")):      # before any key or body is looked at
            log_event("route_not_served", level="warning", fields={"method": request.method, "route": route_of(request.url.path)})
            return JSONResponse(OWN_ROUTE, 404, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        if not own and _signed_in_the_call(request.method, request.scope.get("path", "")):
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response
        header = request.headers.get(assertion.HEADER.lower(), "")
        body = await request.body()
        path = request.url.path + ("?" + request.url.query if request.url.query else "")
        # the bot-account door and the rest know nothing of each other's keys (`bots/door.py`); in `own` one list holds every
        # role's key and each route names the roles it is for (`own_caller/broker.py`)
        key_for = bots_door.key_for if bots_door and not own and request.scope.get("path", "") in bots.PATHS else b.key_for
        try:
            if not header:
                raise assertion.AssertionRefused("missing")
            claims = assertion.verify(header, key_for=key_for, method=request.method, path=path,
                                      body=body, remember=b.remember)
            person = {}
            if claims["role"] in ("agent", "git"):
                person = b.person_signed(request.headers.get(identity_token.HEADER, "").strip(), claims["actor"])
            # THE SESSION IS THE GATEWAY'S WORD (Vexa-ai/vexa#1783). A worker's signed identity names
            # the unit its delegation was minted for; the assertion must audit under that unit and no
            # other, so `audit.session` joins to the logs of the chat or job that used the credential.
            unit = signed_session(person)
            if unit and not hmac.compare_digest(str(claims["session"]).encode(), unit.encode()):
                raise assertion.AssertionRefused("session_mismatch")
            set_session(unit)
        except assertion.AssertionRefused as exc:
            log_event("assertion_refused", level="warning",
                      fields={"kind": exc.kind, "method": request.method, "route": route_of(path)})
            return JSONResponse({"detail": "Product identity refused"}, 401)
        # A human- or sensors-role call has no signed person: `person` stays empty.
        # `memberships`: the shared workspaces the gateway signed for this person (agent role
        # only; the human role's person is resolved by the terminal, without them).
        # `unwatched`: the signed identity is a worker's, dispatched without a person in the loop
        # (`Broker.identity` refuses it on every agent-role route that reads or uses a credential).
        # `delegated`: any worker's identity, watched or not (the person's own setting refuses it).
        request.state.who = {"actor": claims["actor"], "session": claims["session"], "role": claims["role"],
                             "memberships": frozenset(str(w) for w in person.get("workspaces") or ()),
                             "unwatched": unwatched(person), "delegated": "delegation" in person,
                             # `shared`: other people read this turn's answer (ADR-0048); refused on
                             # every agent-role route (`Broker.identity`)
                             "shared": shared(person)}
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.add_middleware(TraceMiddleware)

    @app.get("/health")
    def health():
        """Liveness: the process answers. It stays ok while the store is down, because restarting
        the broker does not bring a store back."""
        return {"status": "ok", "service": "credential-broker", "store": b.store.name}

    @app.get("/ready")
    def ready():
        """Readiness: the credential store answers THIS broker (`Store.healthy`, an authenticated
        check). 503 while it does not, so no traffic is sent to a broker that would refuse every
        credential operation; the answer and the fault line name the kind (`config` for a store
        that refuses the broker's credential, `transport` for one that does not answer,
        `integrity` for a local store opened with another key)."""
        body = {"service": "credential-broker", "store": b.store.name}
        outside = getattr(app.state, "outside_list", None)
        if outside is not None:
            body["outside_list"] = {"revision": outside.revision, "stale": outside.stale()}
        kind = "unhealthy"
        try:
            healthy = bool(b.store.healthy())
        except StoreUnavailable as exc:
            healthy, kind = False, exc.kind
        except Exception:  # noqa: BLE001 — a probe that raises is an unready store, never a crashed probe
            healthy = False
        if healthy:
            return JSONResponse({"status": "ok", **body}, headers={"Cache-Control": "no-store"})
        b.fault("store", kind, route="/ready")
        return JSONResponse({"status": "unavailable", "reason": "store_unavailable", "kind": kind, **body}, 503,
                            headers={"Cache-Control": "no-store"})

    if routes == "brain":
        _brain_routes(app, b, door)
    if own:
        own_caller.mount(app, b)
    elif bots_door is not None:
        app.include_router(bots.accounts.build(b))
        app.include_router(bots.defaults.build(b))
        app.include_router(bots.livekit.build(b))      # takes delete alone unless VEXA_CONNECTIONS_LIVEKIT_SERVERS=on
    given = {"VEXA_CONNECTIONS_BOTS_KEY_FILE": b.settings.bots_key_file, "VEXA_CONNECTIONS_GIT_KEY_FILE": b.settings.git_key_file,
             "VEXA_CONNECTIONS_SENSORS_KEY_FILE": b.settings.key_files.get("sensors")}
    # exactly the owned list, or no app (`routes.py`)
    route_table.check_app(app, route_table.served(spec, routes, {name for name, file in given.items() if file}))
    return app


def _brain_routes(app: FastAPI, b: Broker, door) -> None:
    """What a brain calls: a person's connections, hooks, kept items and their own services."""
    for module in (routes_connections, routes_sensors, routes_hooks):
        app.include_router(module.build(b))
    app.include_router(routes_request.build(door) if door is not None else assemble.unconfigured())
    from .calls import lines as routes_stream  # noqa: PLC0415 — broker.v1 stream calls, signed as a request is
    app.include_router(routes_stream.build(getattr(door, "stream", None) or routes_stream.StreamDoor(door))
                       if door is not None else routes_stream.unconfigured())
    from .calls import file as routes_bytes  # noqa: PLC0415 — broker.v1 bytes calls, signed as a request is
    app.include_router(routes_bytes.build(getattr(door, "bytes", None) or routes_bytes.BytesDoor(door))
                       if door is not None else routes_bytes.unconfigured())
    held = getattr(door, "held", None) if door is not None else None    # held/door.py, signed by its callers
    app.include_router(routes_held.build(held) if held is not None else routes_held.unconfigured())
    connect = getattr(door, "connect", None)
    sign_in = getattr(door, "sign_in", None)
    if sign_in is not None:
        from .connect.sign_in import Either  # noqa: PLC0415
        b.gmail_connect = Either(sign_in, connect)  # type: ignore[attr-defined]  # the shared Google callback: a sign-in's state, else Gmail's
    else:
        b.gmail_connect = connect  # type: ignore[attr-defined]  # the shared Google callback dispatches its states here
    app.include_router(grant.connect_router(b, connect, sign_in, getattr(door, "grants", None), door))
    own = own_keys.build(b, door)                 # services a person connects themself, with their own key
    app.include_router(own)
    app.state.own_keys = own.own
    app.include_router(routes_recap.build(b, door, own_keys._holds))
