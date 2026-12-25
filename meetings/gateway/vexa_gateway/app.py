"""``create_app``: the gateway, assembled.

A request finds its row in the route table, its caller is admitted, the signed identity is put on it, and it is
forwarded; the answer goes back as it came. This file only wires those parts together. Its collaborators arrive as
ports (``ports.py``): production passes the real clients (``adapters.py``), tests pass fakes, and both run this
same app.
"""
from __future__ import annotations

from typing import Optional

from fastapi import FastAPI

from vexa_gateway.admission import Admission, BodyLimitMiddleware
from vexa_gateway.forward import Forwarder
from vexa_gateway.logs import TraceMiddleware
from vexa_gateway.logs import scrub as log_scrub
from vexa_gateway.ports import Authorizer, DownstreamClient, MaintenanceStore, RedisBus
from vexa_gateway.route_table import SERVICES, Assembly, manifest, undeclared_routes
from vexa_gateway.routing.maintenance import MaintenanceCache
from vexa_gateway.routing.routes import account, calls, connect, mcp, meetings, own, sockets, user

MEETING_API_URL = "http://meeting-api"
IDENTITY_URL = "http://admin-api"
MCP_URL = "http://mcp:8010"


def create_app(
    authorizer: Authorizer,
    downstream: DownstreamClient,
    redis: RedisBus,
    *,
    meeting_api_url: str = MEETING_API_URL,
    account_api_url: Optional[str] = None,
    admin_api_url: str = IDENTITY_URL,
    mcp_url: str = MCP_URL,
    identity_key=None,
    rate_limiter=None,
    voice_note_dialer=None,
    vnc_connect=None,
    vnc_ticket_origins: Optional[str] = None,
    connect_limiter=None,
    call_guest_limiter=None,
    maintenance_store: Optional[MaintenanceStore] = None,
) -> FastAPI:
    """Assemble the gateway over the injected ports.

    ``authorizer`` resolves a key to its user and scopes. ``downstream`` sends forwarded requests. ``redis`` is the
    bus ``/ws`` reads from. ``identity_key`` is the private key that signs the resolved identity onto every
    forward; only the gateway holds it, and only a harness leaves it out. ``account_api_url`` is a hosted
    deployment's web app: named, it serves ``/account/*``; unset, those routes do not exist.
    ``vnc_ticket_origins`` is read from the environment when it is None. Without a ``maintenance_store``
    ``/status`` never tells of maintenance.
    """
    log_scrub.install()

    account_named = bool((account_api_url or "").strip())
    table = manifest.load(SERVICES | {"account"} if account_named else SERVICES)
    admission = Admission(authorizer, table, identity_key=identity_key, rate_limiter=rate_limiter)
    forwarder = Forwarder(admission, downstream)
    meeting_api = meetings.MeetingApi(forwarder, table, meeting_api_url)

    app = FastAPI(title="Vexa API Gateway")
    app.add_middleware(TraceMiddleware)
    app.add_middleware(BodyLimitMiddleware)
    app.state.maintenance_cache = MaintenanceCache(maintenance_store)   # adapters.py reads it for every reply

    # The first route that matches a request serves it, so this order is behaviour.
    own.register(app, admission, app.state.maintenance_cache)
    meetings.register(app, meeting_api)
    calls.register(app, downstream, meeting_api, call_guest_limiter)
    connect.register(app, downstream, admin_api_url, connect_limiter)
    user.register(app, forwarder, meeting_api, admin_api_url)
    if account_named:
        account.register(app, forwarder, table, account_api_url)
    mcp.register(app, forwarder, mcp_url)
    sockets.register(app, authorizer, redis, table, admission, meeting_api, identity_key=identity_key,
                     rate_limiter=rate_limiter, voice_note_dialer=voice_note_dialer,
                     vnc_connect=vnc_connect, vnc_ticket_origins=vnc_ticket_origins)

    refuse_undeclared_routes(app, table)
    return app


def refuse_undeclared_routes(app: FastAPI, table: Assembly) -> None:
    """Refuse to start when a registered route has no row in a manifest.

    A missing row shows here in every test and at container start, before any request.
    """
    missing = undeclared_routes(app, table.scopes, table.unscoped)
    if missing:
        raise RuntimeError(
            "gateway routes with no scope declaration: "
            + ", ".join(f"{method} {path}" for method, path in missing)
            + ". Declare each in the routes.v1.json of the service that owns it (with empty `scopes` when it needs "
            f"none). This gateway carries {sorted(table.domains)}.")
