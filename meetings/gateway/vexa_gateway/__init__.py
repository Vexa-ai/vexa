"""The gateway: who is calling, which service answers, and the live websocket.

Collaborators are injected as ports, so the same app runs with real adapters in production and with
in-process fakes in the conformance harness.

Public surface:
  - ``create_app(authorizer, downstream, redis, ...)`` — the FastAPI gateway (REST proxy,
    fail-closed auth and a deny-by-default scope 403, the body passed through as it came; the ``/ws``
    multiplex; ``/health``). Raises if any route it registers declares no scope.
  - ``ROUTE_SCOPES`` / ``UNSCOPED_ROUTES`` / ``undeclared_routes(app)`` — the scope model and
    the executable form of the deny-by-default rule.
  - ``run_multiplex(ws, authorizer, redis)`` — the ``/ws`` control loop and fan-in, exported so the
    conformance harness drives the multiplex the gateway serves.
  - ``ports`` — the Protocols: ``Authorizer``, ``DownstreamClient``, ``RedisBus`` (and helpers).
  - ``adapters.build_production_app(...)`` — wire ``create_app`` with real httpx and redis.
  - ``logs`` — the gateway's ``logevent.v1`` trace emitter (``TraceMiddleware``, ``log_event``).

Imports go one way: the conformance harness imports this package; this package imports nothing
from conformance.
"""
from __future__ import annotations

from vexa_gateway.app import create_app
from vexa_gateway.forward.multiplex import run_multiplex
from vexa_gateway.ports import Authorizer, DownstreamClient, PubSub, RedisBus
from vexa_gateway.route_table import ROUTE_SCOPES, UNSCOPED_ROUTES, undeclared_routes

__all__ = [
    "create_app",
    "run_multiplex",
    "ROUTE_SCOPES",
    "UNSCOPED_ROUTES",
    "undeclared_routes",
    "Authorizer",
    "DownstreamClient",
    "RedisBus",
    "PubSub",
]
