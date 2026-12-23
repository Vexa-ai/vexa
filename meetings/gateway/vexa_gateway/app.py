"""``create_app(authorizer, downstream, redis, ...) -> FastAPI`` — the PRODUCTION gateway.

This is the single source of the proxy + multiplex logic for the v0.12 gateway. Its
behavior is the v0.12 carve of the deployed ``services/api-gateway/main.py``:

  * the ``forward_request`` auth middleware — ``x-api-key`` resolved via the ``Authorizer``
    port (admin-api ``/internal/validate``); fail-closed 401 when missing/invalid; scope 403
    via ``ROUTE_SCOPES`` (main.py:287-369, 59-65), now DENY-BY-DEFAULT: the table is keyed by
    (method, route template) and is exhaustive over the router, so an undeclared route is
    refused at request time and refuses to build at all,
  * the CORE proxy routes — each forwards its method to the matching downstream URL and returns
    the downstream body + status VERBATIM (main.py:450-831, 367),
  * the ``/ws`` multiplex control loop + redis pub/sub fan-in (``forward/multiplex.py``) — subscribe → Subscribed ack;
    unsubscribe → Unsubscribed ack AND stop the fan-in; ping → pong; the invalid_json /
    unknown_action / invalid_subscribe_payload / invalid_unsubscribe_payload / missing_api_key
    error vocabulary; raw redis payloads forwarded over ``tc:…:mutable`` / ``bm:…:status`` /
    ``va:…:chat`` (main.py:2165-2340),
  * ``/health`` — liveness ``{status:"ok", service:"gateway"}`` (gate:health discovers it).

The collaborators (admin-api, downstream services, redis) are injected as PORTS (``ports.py``)
so the same app runs with real adapters in prod (``adapters.py``) and in-process fakes in the
conformance harness — the conformance assertions therefore drive SHIPPED code.

The edge threads ``logevent.v1`` trace_id: ``TraceMiddleware`` mints/reads ``X-Trace-Id`` and
forwards it to the downstream hop; user/system ``log_event``s are emitted on the auth + proxy
spans (preserved from the carve so gate:tracing stays green).
"""
from __future__ import annotations
from urllib.parse import quote

import json
import os
import re
from contextlib import AsyncExitStack
from typing import Dict, FrozenSet, List, Literal, Optional, Tuple

import httpx  # the downstream adapter's transport errors are mapped to 502/504 (not leaked as a 500)

from fastapi import FastAPI, Path, Request, Response, WebSocket

from vexa_gateway.admission import identity_token
from vexa_gateway.route_table import manifest as routes_manifest
from vexa_gateway.admission.body_limit import BodyLimitMiddleware
from vexa_gateway.admission.agent_admission import AgentAllow, refused_response as _agent_tier_refused
from vexa_gateway.admission import taint as taint_mod
from vexa_gateway.admission.delegation import (McpReentry, delegated_route_response, is_delegated, reentry_unlisted_response,
                         shared_delegation, shared_route_response,
                         reported_admin,
                         reported_admin_account)
from vexa_gateway.forward.multiplex import run_multiplex
from vexa_gateway.forward.vnc_relay import run_vnc_relay
from vexa_gateway.routing.paths import (forwarded_param, forwarded_target_error, invalid_path_param_response,
                    path_segment, tail_path)
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from vexa_gateway.routing.maintenance import MaintenanceCache, status_body
from vexa_gateway.logs import (TRACE_HEADER, TraceMiddleware, get_trace_id, log_event, session_of_validation,
                  set_session, set_user_id)
from vexa_gateway.ports import Authorizer, AuthUnavailable, DownstreamClient, MaintenanceStore, RedisBus

# #495: the honest answer when the auth path itself is unreachable — a retryable 503, never a
# 401 that blames the caller's (valid) key. Shared by /auth/me and the proxy authorizer. Also
# emits a TYPED, non-empty auth-infra log line (FM02: the old path swallowed the failure in a
# silent `except`, erasing the one signal that would have named this incident for what it was).
#: WHOSE SERVICE FAILED, said in the body (2026-10-13). A deploy restarted admin-api; a Gmail read
#: answered this 503 and the agent told the person Google was having a problem. The words were ours.
#: `detail` stays as it was (clients and docs read it); the typed fields say it is Vexa's own sign-in
#: service, and a tool result renders `reason: message` first (vexa_mcp.tool_errors).
AUTH_UNAVAILABLE_BODY = {
    "detail": "Authentication temporarily unavailable, retry",
    "code": "auth_unavailable",
    "reason": "vexa_sign_in_unavailable",
    "source": "vexa",
    "retry_after": 1,
    "message": ("Vexa's own sign-in service is briefly unavailable (for example during an update). "
                "This is not your account and not Google or Microsoft: no provider was asked. "
                "Retry in a few seconds."),
}


def _auth_unavailable_response(exc: Exception, *, span: str) -> Response:
    log_event(
        "auth_infra_unavailable",
        audience="system",
        level="error",
        span=span,
        fields={"reason": type(exc).__name__, "detail": str(exc)},
    )
    return Response(
        content=json.dumps(AUTH_UNAVAILABLE_BODY),
        status_code=503,
        media_type="application/json",
        headers={"Retry-After": "1"},
    )

# --- the scope model -------------------------------------------------------------------------
# ONE KEY DOES EVERYTHING ITS OWNER MAY DO (#1922, one_key_scope). Every
# scoped row in every domain manifest declares exactly ["bot","tx"] (test_route_manifests.py guards
# it), so `bot` and `tx` are the same capability: any key holding either one sends bots and reads,
# streams and deletes the meetings, transcripts and recordings its user owns or sees through a
# workspace. Ownership and workspace checks downstream are the boundary, not the scope.
#   browser   grants NO gateway route. This edge serves no browser-tool surface, so a browser-only
#             key can authenticate (GET /auth/me) and do nothing else — the one key the scope gate
#             still refuses.
# ── THE TABLE IS ASSEMBLED, NOT WRITTEN HERE ─────────────────────
#
# This used to be a 92-line literal holding all 69 rows, seven of them the agent domain's. That
# made the EDGE the place a domain's route list was written down, which the composition rule forbids in as many
# words — *"the gateway still owns nothing: it composes, strips authority, re-stamps, forwards"* —
# and which optional domains make concretely wrong rather than untidy: agents are OPTIONAL, and a table that
# names `/agent/*` unconditionally cannot describe a deployment that has none.
#
# Each domain now declares its own routes and their scopes in a `routes.v1.json` beside its
# service, the same shape as the `mcp.tools.v1` manifests and for the same reason. The rules the
# assembly refuses to boot on — duplicate ownership, an unknown scope, a manifest for a domain
# that is not deployed — are in `route_table/manifest.py`.
#
# THE MODULE-LEVEL PAIR IS THE FULL PROFILE, kept because it is this package's published surface
# (`gateway/__init__.py`) and because every existing reader means "what does a complete deployment
# serve". An app built without a domain carries its OWN narrower table; see `create_app`.
# CANDIDATES, not an assertion that all five manifests are on disk. `load_carried` assembles over
# the ones THIS CUT ships: the open-core cut is generated by dropping the agent surface, and the
# strict `load` here made `import vexa_gateway` raise ManifestError there — killing every test module in
# this package at collection, an import-time hard requirement on optional substrate. `create_app`
# below still uses the strict `load`: a domain a running deployment NAMES and cannot describe is a
# real fault, and that is where the refusal belongs.
_FULL_PROFILE: FrozenSet[str] = frozenset({"gateway", "meetings", "identity", "mcp", "agent"})
_ASSEMBLED = routes_manifest.load_carried(_FULL_PROFILE)
#: The domains THIS BUILD carries a manifest for. `_FULL_PROFILE` is the candidate list; this is
#: what is on disk. An unspecified door defaults to it (see `create_app`), and the package's own
#: tests read it to know which profile they are asserting against.
CARRIED_DOMAINS: FrozenSet[str] = frozenset(_ASSEMBLED.domains)

ROUTE_SCOPES: Dict[Tuple[str, str], FrozenSet[str]] = dict(_ASSEMBLED.scopes)

# The routes that carry NO scope requirement, declared explicitly so "no entry" can mean "denied"
# everywhere else. The EDGE's own three are identity-only and forward nothing downstream: /health is
# the LB probe (unauthenticated by design), /auth/me is "who is this key" — a browser-only key must be
# able to learn that it is a browser-only key — and /internal/mcp/taint; they are the only ones it
# declares for itself (`meetings/gateway/vexa_gateway/routes.v1.json`). The one row another domain
# declares with no scope is identity's `POST /connect`, the one route forwarded with NO key: its body's
# raw ID token is the credential, and identity verifies it (`_forward_no_key` below).
UNSCOPED_ROUTES: FrozenSet[Tuple[str, str]] = frozenset(_ASSEMBLED.unscoped)


def undeclared_routes(app: FastAPI, table=None, unscoped=None) -> List[Tuple[str, str]]:
    """Every (method, route-template) on ``app`` with no entry in ROUTE_SCOPES or UNSCOPED_ROUTES.

    The executable form of the deny-by-default invariant, used by ``create_app``'s build-time
    assertion and by the guard test. WebSocket routes are out of frame: ``/ws`` is not an
    ``APIRoute``, it does not pass through ``_authorize``, and its subscribe leg authorizes each
    meeting against the caller's ownership downstream.
    """
    missing: List[Tuple[str, str]] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue  # FastAPI's own /openapi.json + /docs + /redoc, and the /ws socket
        for method in sorted(route.methods or ()):
            if method == "HEAD":
                continue  # never registered by FastAPI itself; mirrors its GET sibling if it is
            key = (method, route.path)
            if key not in (ROUTE_SCOPES if table is None else table) and \
                    key not in (UNSCOPED_ROUTES if unscoped is None else unscoped):
                missing.append(key)
    return missing

#: The meeting platforms a `{platform}` path segment may name: api.v1 `components/schemas/Platform`,
#: held equal to it by tests/test_meeting_paths.py. A handler types its `platform` with it, so any
#: other value is refused with the 422 api.v1 declares for these routes, before the caller is
#: authorized and before anything is forwarded.
#: A bot account's or sign-in session's id: 32 lowercase hex, else the 422 before any forward.
_HEX32 = r"^[a-f0-9]{32}$"

MeetingPlatform = Literal["google_meet", "zoom", "teams", "jitsi", "browser_session", "voice_note", "vexa_call", "upload",
                          "discord", "nextcloud_talk", "telemost"]

# Default sentinel base URL. The DownstreamClient (real httpx or the fake ASGI transport) resolves
# it; what matters is the PATH the gateway forwards to (verbatim from the route). v0.12 folded
# the transcription-collector INTO meeting-api (one modular monolith), so /transcripts + /meetings
# now forward to the SAME target as /bots — the standalone collector URL is gone.
# A SERVICE BEING REPLACED IS NOT A FAILED REQUEST (Vexa-ai/vexa#1783).
# A deploy recreates a service's container; for those seconds no connection opens and the buffered
# forward used to answer 502 at once — a person's `workspace_remove` failed twice while agent-api
# was swapped. A connect that never opened SENT NOTHING, so trying again is safe for every method:
# retried with backoff for at most this long, then the same 502 as before. A failure after the
# request may have left (a read or protocol error) is never repeated.
CONNECT_RETRY_WINDOW_S = 20.0
_CONNECT_BACKOFF_S = (0.25, 0.5, 1.0, 2.0)


async def _retry_sleep(seconds: float) -> None:
    import asyncio
    await asyncio.sleep(seconds)


#: WHICH HOP FAILED, said in the body (Vexa-ai/vexa#1783). A connection test
#: answered a bare `upstream timeout` and nobody could tell whether Vexa, the credential broker or
#: the connected service was slow. `detail` stays as it was (clients and docs read it); beside it the
#: hop, that the service is Vexa's own, and a sentence a tool result renders first.
def _upstream_fault(url: str, exc: Optional[Exception]) -> Response:
    try:
        service = httpx.URL(url).host or "the service"
    except Exception:  # noqa: BLE001 — naming the hop must never be the thing that fails
        service = "the service"
    hop = f"gateway → {service}"
    if exc is None:
        body = {"detail": "upstream timeout", "reason": "upstream_timeout", "source": "vexa", "hop": hop,
                "message": (f"Vexa's {service} did not answer the gateway in time. This is Vexa's own "
                            "service, not the connected service or your account. Retry in a moment.")}
        return Response(content=json.dumps(body, ensure_ascii=False), status_code=504, media_type="application/json")
    body = {"detail": f"upstream unreachable: {type(exc).__name__}", "reason": "upstream_unreachable",
            "source": "vexa", "hop": hop,
            "message": (f"Vexa's {service} could not be reached by the gateway. This is Vexa's own "
                        "service, not the connected service or your account. Retry in a moment.")}
    return Response(content=json.dumps(body, ensure_ascii=False), status_code=502, media_type="application/json")


_DEFAULT_MEETING_API_URL = "http://meeting-api"
# The AGENT control plane (agent-api): chat · sessions · routines · workspace · models · history.
# The gateway fronts it under /api/* so the SAME edge resolves the key → user and injects X-User-Id;
# agent-api derives its `subject` from that header (never from the client). Sentinel base —
# the DownstreamClient resolves it; what matters is the /api/<path> the gateway forwards verbatim.
_DEFAULT_AGENT_API_URL = "http://agent-api"
# The identity control plane (admin-api): the self-serve /user/webhook config lives there
# (writes to user.data JSONB — the same blob /internal/validate reads the webhook config from).
_DEFAULT_ADMIN_API_URL = "http://admin-api"

# POST /connect, the one route forwarded with no key (`_forward_no_key`): its body is one ID token
# (signin.v1 ConnectRequest caps the token at 16384 characters), and calls from one address are capped.
CONNECT_MAX_BODY_BYTES = 32 * 1024
CONNECT_BURST = 10
CONNECT_REFILL_PER_SEC = 10 / 60
#: The most caller addresses the cap remembers at once; past it the least recently seen is forgotten
#: (an address that comes back starts a fresh bucket), so rotating addresses cannot grow memory.
CONNECT_MAX_ADDRESSES = 10000


class AddressCap:
    """A token bucket for each caller address, with a bounded memory: at most ``max_addresses``
    buckets, least recently used evicted first. ``allow(address)`` takes one token."""

    def __init__(self, *, capacity: float = CONNECT_BURST, refill_per_sec: float = CONNECT_REFILL_PER_SEC,
                 max_addresses: int = CONNECT_MAX_ADDRESSES, clock=None):
        import time as _time
        from collections import OrderedDict

        if capacity <= 0 or refill_per_sec < 0 or max_addresses < 1:
            raise ValueError("capacity > 0, refill_per_sec >= 0 and max_addresses >= 1")
        self._capacity = float(capacity)
        self._refill = float(refill_per_sec)
        self._max = int(max_addresses)
        self._clock = clock or _time.monotonic
        self._buckets: "OrderedDict[str, list]" = OrderedDict()   # address -> [tokens, last]

    def __len__(self) -> int:
        return len(self._buckets)

    def allow(self, address: str) -> bool:
        now = self._clock()
        b = self._buckets.pop(address, None)
        if b is None:
            b = [self._capacity, now]
        b[0] = min(self._capacity, b[0] + (now - b[1]) * self._refill)
        b[1] = now
        ok = b[0] >= 1.0
        if ok:
            b[0] -= 1.0
        self._buckets[address] = b
        while len(self._buckets) > self._max:
            self._buckets.popitem(last=False)
        return ok
# The MCP service (streamable-HTTP transport at ``/mcp``). Fronted at the gateway edge so an MCP
# client points at the SAME authenticated front door as every other Vexa client.
_DEFAULT_MCP_URL = "http://mcp:8010"

# Response headers the MCP streamable-HTTP transport is CARRIED BY — not hop-by-hop, not optional.
# ``mcp-session-id`` is minted by the server on initialize and echoed by the client on every later
# request; drop it at the edge and the session can never be bound. Passed through on BOTH legs.
_MCP_HEADERS = ("mcp-session-id", "mcp-protocol-version")

#: The meeting-bundle hop's own deadline (`_forward_meeting_bundle`): a bundle is one file of up to
#: hundreds of MB, so the buffered leg's 30 s total would cap it at whatever a link moves in 30 s.
#: Connecting and getting a pool slot stay as tight as anywhere; reading and writing may pause for
#: up to ten minutes between chunks (a slow uplink, a recording master being assembled).
BUNDLE_TIMEOUT = httpx.Timeout(connect=10.0, read=600.0, write=600.0, pool=10.0)

#: The headers of a bundle's answer that are passed on.
_BUNDLE_HEADERS = ("content-length", "content-disposition", "x-content-type-options", "cache-control",
                   "retry-after")

#: The recording byte hop's deadline (`_forward_meeting_media`). Its answer is relayed as it arrives
#: instead of buffered, on the streaming client, whose own read timeout is unbounded (SSE). A media
#: answer that stops speaking IS a fault, so the read is bounded here: long enough for meeting-api
#: to assemble a master before the first byte, and per piece after it, never the whole transfer.
MEDIA_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=60.0, pool=10.0)

#: The end-to-end headers a relayed recording answer keeps: what a 200/206/416 media answer is made
#: of (length, range, type, disposition). Hop-by-hop and transfer headers are never relayed.
_MEDIA_HEADERS = ("content-length", "content-range", "accept-ranges", "content-disposition",
                  "cache-control", "x-content-type-options")


# Every hop's path is built from what the request MATCHED, never interpolated raw: a meetings row's
# target is its manifest row's (`_meeting_target`), a forwarded domain's literal row and catch-all
# are filled by `_register_forwarded`, and identity's calendar id by `path_segment`. Each parameter
# is one opaque segment, or a 400 (`routing/paths.py`).


def _route_key(request: Request) -> Optional[Tuple[str, str]]:
    """(method, route TEMPLATE) of the route this request matched — the key every manifest row uses.

    The matched template (``request.scope["route"].path``), not the request path, so
    ``/user/calendars/{id}`` is one declaration instead of a prefix that also swallows whatever
    route is added beside it next."""
    path = getattr(request.scope.get("route"), "path", None)
    return (request.method.upper(), path) if path else None


def _required_scopes(request: Request, table=None) -> Optional[FrozenSet[str]]:
    """The scopes declared for the route this request MATCHED, or ``None`` when it declares none.

    ``None`` means DENY: the caller of this function fails closed, so a route that reaches
    ``_authorize`` without a declaration answers 403 instead of forwarding.
    """
    key = _route_key(request)
    return (ROUTE_SCOPES if table is None else table).get(key) if key else None


# ── the authority-header strip ─────────────────────────────────────────────
# Downstream services trust a small vocabulary of headers as AUTHORITY: ``x-user-*`` is the identity
# the gateway resolved from the api-key, ``x-vexa-identity`` is the signature that makes it believable
# (gateway-identity.v1 — agent-api and meeting-api refuse an ``x-user-*`` header without it),
# ``x-internal-secret`` is the internal service tier (agent-api ``_internal_caller``, admin-api
# ``_check_internal`` — the gate the meeting room calls its own trust boundary), and
# ``x-admin-api-key`` is admin-api's privileged surface.
#
# NONE of them may arrive from a client. The strip used to be an eight-name list of ``x-user-*``
# spellings, so ``x-internal-secret`` from the public edge reached agent-api and was believed — and
# with the shipped compose default (a literal in a public repo) that was the internal tier, open to
# any api-key holder. A LIST rots the moment a new authority header is added; a PREFIX rule does not,
# which is why this matches by family and why every new internal header must be spelled into one.
_AUTHORITY_HEADER_PREFIXES = ("x-user-", "x-internal-", "x-vexa-internal-")
_AUTHORITY_HEADER_EXACT = frozenset({"x-admin-api-key", identity_token.HEADER, taint_mod.STATE_HEADER})


def _is_authority_header(name: str) -> bool:
    """True for any header a downstream service reads as AUTHORITY — never forwarded from a client."""
    name = name.lower()
    return name in _AUTHORITY_HEADER_EXACT or name.startswith(_AUTHORITY_HEADER_PREFIXES)


def _insufficient_scope_response(required=(), granted=None) -> Response:
    """The scope refusal. For a declared route it also names the scopes the route takes and the ones
    the key has, so a caller can tell which key to use without reading the gateway's log."""
    body = {"detail": "Insufficient scope for this endpoint"}
    if required:
        body.update(required=sorted(required), granted=sorted(granted or ()))
    return Response(
        content=json.dumps(body),
        status_code=403,
        media_type="application/json",
    )


# A worker's delegation token is an MCP credential: where it is admitted is `admission/delegation.py`.


def create_app(
    authorizer: Authorizer,
    downstream: DownstreamClient,
    redis: RedisBus,
    *,
    meeting_api_url: str = _DEFAULT_MEETING_API_URL,
    agent_api_url: Optional[str] = None,
    crm_api_url: Optional[str] = None,
    account_api_url: Optional[str] = None,
    admin_api_url: str = _DEFAULT_ADMIN_API_URL,
    mcp_url: str = _DEFAULT_MCP_URL,
    identity_key=None,
    rate_limiter=None,
    voice_note_dialer=None,
    vnc_connect=None,
    vnc_ticket_origins: Optional[str] = None,
    agent_allow: Optional[str] = None,
    taint_marker=None,
    connect_limiter=None,
    maintenance_store: Optional[MaintenanceStore] = None,
) -> FastAPI:
    """Build the gateway FastAPI app over the injected ports.

    ``authorizer``  — resolves ``x-api-key`` → user/scopes (admin-api ``/internal/validate``).
    ``downstream``  — forwards proxied HTTP requests to meeting-api (the unified control plane:
                      /bots + /transcripts + /meetings + /recordings all live there now).
    ``redis``       — pub/sub bus for the ``/ws`` fan-in.
    ``identity_key`` — the Ed25519 PRIVATE key that signs the resolved identity onto every forward
                      (gateway-identity.v1, ``X-Vexa-Identity``). The gateway is its only holder. The
                      production builder loads it from ``VEXA_GATEWAY_IDENTITY_SIGNING_KEY_FILE``,
                      which the boot requires; a harness that injects fakes downstream may leave it
                      ``None`` and forward plain headers.
    ``agent_allow`` — the people the agent tier is enabled for (`admission/agent_admission.py`); ``None`` reads
                      ``VEXA_AGENT_ALLOW`` from the environment.
    ``connect_limiter`` — the cap for each caller address on ``POST /connect`` (anything with
                      ``allow(address)``); ``None`` is an :class:`AddressCap` of CONNECT_BURST calls refilled
                      at CONNECT_REFILL_PER_SEC, remembering at most CONNECT_MAX_ADDRESSES addresses.
    ``vnc_connect`` — opens the upstream websocket of a bot-account sign-in session's live view
                      (``forward/vnc_relay.py``); ``None`` is the ``websockets`` client, a test injects a fake.
    ``vnc_ticket_origins`` — the page origins a view ticket is admitted from (comma-separated, exact);
                      ``None`` reads ``VEXA_VNC_TICKET_ORIGINS``; empty admits no ticket.
    ``maintenance_store`` — where ``/status`` reads the maintenance record (#1964). ``None`` is a
                      null store that never holds a record, so the harness and tests see no change.
    """
    # a credential in a query string (`/ws?api_key=…`, refused) never reaches a log line.
    from vexa_gateway.logs import scrub as _log_scrub  # noqa: PLC0415
    _log_scrub.install()
    # ── WHICH DOMAINS THIS DEPLOYMENT FRONTS ─────────────────────
    #
    # Presence is a CONFIGURATION FACT — whether the deployment named the door — never a probe. A
    # probe makes "agent-api is restarting" and "there is no agent-api" the same answer, and the
    # second is a shipped product: `no-agents` is gateway + meetings + flows + identity.
    #
    # An absent domain's routes are not registered AND not in the table, and that pairing is the
    # whole point. Declared-but-unregistered would be a dead row; registered-but-undeclared would
    # 403 — "you may not", which is false. Absent on both sides answers **404**: this deployment
    # does not serve it, which is the truth and the only answer a client can act on.
    #
    # UNSPECIFIED IS NOT THE SAME AS "ALL FIVE". `agent_api_url=None` means the caller said
    # nothing, and what a build fronts when nobody says otherwise is what it CARRIES: a build
    # generated without the agent surface must not name a door it cannot describe. Production
    # never reaches this default — `adapters.build_production_app` reads AGENT_API_URL and passes
    # "" when it is unset, which has always meant no agent. An EXPLICIT url still names the
    # domain, and a named domain with no manifest behind it still refuses to boot, below.
    _present = {"gateway", "meetings", "identity", "mcp"}
    if agent_api_url is None:
        agent_api_url = _DEFAULT_AGENT_API_URL if "agent" in CARRIED_DOMAINS else ""
    _agent_present = bool((agent_api_url or "").strip())
    if _agent_present:
        _present.add("agent")
    # The optional CRM on the same terms: named means fronted under /crm/*, unnamed is a
    # deployment without it and /crm/* is a 404. There is no default — a build never assumes a CRM.
    _crm_present = bool((crm_api_url or "").strip())
    if _crm_present:
        _present.add("crm")
    # The optional hosted ACCOUNT door (core/account/routes.v1.json) on the same terms: named means the
    # hosted webapp is fronted under /account/* for the caller's own account; unnamed (every self-hosted
    # deployment) means /account/* is a 404. There is no default.
    _account_present = bool((account_api_url or "").strip())
    if _account_present:
        _present.add("account")
    _assembly = routes_manifest.load(_present)
    # Which people the agent tier is enabled for: read once, applied in `_authorize` to the agent
    # domain's rows only, so a meetings, identity or MCP row is unchanged for everyone.
    _agent_allow = AgentAllow(agent_allow) if agent_allow is not None else AgentAllow.from_env()
    _route_scopes = _assembly.scopes
    _unscoped = _assembly.unscoped

    app = FastAPI(title="Vexa API Gateway")
    # The edge: mint/read X-Trace-Id and bind it for the request (logevent.v1 trace_id).
    app.add_middleware(TraceMiddleware)
    # Refuse an over-size body (413) before any route reads it (`admission/body_limit.py`).
    app.add_middleware(BodyLimitMiddleware)

    # --- liveness probe (gate:health): the edge is up. No auth (mirrors a real LB health
    # check), no downstream call. 200 + {status:"ok", service:"gateway"} = process is up.
    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "gateway"}

    # --- /status (#1964): the public maintenance/incident read. No auth, no downstream call;
    # built from the in-process snapshot (one bounded Redis read per TTL). Public like /health
    # and excluded from the edge guard the same way. ``apply_maintenance_header`` (adapters)
    # finds the cache on ``app.state`` to stamp X-Vexa-Maintenance on every reply.
    maintenance_cache = MaintenanceCache(maintenance_store)
    app.state.maintenance_cache = maintenance_cache

    @app.get("/status")
    async def status():
        state, record = await maintenance_cache.snapshot()
        return JSONResponse(status_body(state, record, maintenance_cache.updated_at),
                            headers={"Cache-Control": "max-age=15"})

    # --- /version (#1136): the release this deployment runs, so a UI can ask instead of naming the
    # one its own build knew. Public like /health, no downstream call, read on every request. The
    # deployment names the release; one that does not is answered "unknown", never a constant.
    @app.get("/version")
    async def version():
        release = os.getenv("VEXA_VERSION", "").strip()
        return JSONResponse(
            {"service": "gateway",
             "version": re.sub(r"^v(?=\d)", "", release) or "unknown",
             "revision": os.getenv("VEXA_REVISION", "").strip() or "unknown"},
            headers={"Cache-Control": "no-store"})

    # --- /auth/me — caller identity from the API key (GET /auth/me with x-api-key →
    # user_id/email/scopes); the dashboard's login + session-validation resolve the user via this.
    # Uses the SAME authorizer (admin-api /internal/validate) as the proxy — no new dependency.
    @app.get("/auth/me")
    async def auth_me(request: Request):
        api_key = request.headers.get("x-api-key")
        if not api_key:
            return Response(content=json.dumps({"detail": "Missing API key"}),
                            status_code=401, media_type="application/json")
        try:
            user_data = await authorizer.resolve(api_key)
        except AuthUnavailable as e:
            return _auth_unavailable_response(e, span="auth")  # #495: infra down → 503, not 401
        if not user_data:
            return Response(content=json.dumps({"detail": "Invalid API key"}),
                            status_code=401, media_type="application/json")
        # A worker's delegation token is answered here only on the MCP's own re-entry, and only
        # because the edge's manifest declares this an MCP callback route (`"mcp_reentry"`).
        delegated = is_delegated(api_key, user_data)
        if delegated and not _admits_mcp_reentry(request, user_data):
            return delegated_route_response()
        if delegated and shared_delegation(user_data) and _route_key(request) not in _assembly.shared_allow:
            return shared_route_response()
        is_admin = reported_admin(user_data, delegated=delegated)
        admin_account = reported_admin_account(user_data, delegated=delegated)
        set_user_id(user_data["user_id"])
        set_session(session_of_validation(user_data))
        return {
            "user_id": user_data["user_id"],
            "email": user_data.get("email", ""),
            "scopes": user_data.get("scopes", []),
            "max_concurrent": user_data.get("max_concurrent"),
            "is_admin": is_admin,
            "admin_account": admin_account,
        }

    # --- /internal/mcp/taint — the MCP reports the label of a read it made DIRECTLY (crm, flows), on
    # its signed re-entry with the worker's own token; the unit comes from the identity this edge
    # resolved, never from the MCP. With no `sources` it only answers the session's current mark
    # (the MCP forwards it to the service as `X-Vexa-Taint`). Marking only: no decision here.
    @app.post("/internal/mcp/taint")
    async def mcp_taint(request: Request):
        api_key = request.headers.get("x-api-key")
        if not api_key:
            return Response(content=json.dumps({"detail": "Missing API key"}),
                            status_code=401, media_type="application/json")
        try:
            user_data = await authorizer.resolve(api_key)
        except AuthUnavailable as e:
            return _auth_unavailable_response(e, span="auth")
        if not user_data:
            return Response(content=json.dumps({"detail": "Invalid API key"}),
                            status_code=401, media_type="application/json")
        delegated = is_delegated(api_key, user_data)
        if not delegated:
            return {"marked": False, "state": "none"}         # a person's own key has no session
        if not _admits_mcp_reentry(request, user_data):
            return delegated_route_response()
        unit = session_of_validation(user_data)
        if not unit:
            return {"marked": False, "state": taint_mod.UNVERIFIABLE}
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        sources = [str(x) for x in (body.get("sources") or [])] if isinstance(body, dict) else []
        if sources:
            if taint_marker is None:
                return _mark_refused()
            try:
                await taint_marker.mark(unit, sources)
            except taint_mod.MarkUnavailable:
                return _mark_refused()
        return {"marked": bool(sources), "state": await taint_mod.state_for(taint_marker, unit)}

    # --- auth + identity prep, shared by the buffered REST proxy (_forward) and the streaming proxy
    # (agent chat SSE). Returns (downstream_headers, None) on success, or (None, error_Response) when
    # the caller is rejected (fail-closed). This is the ONE place the key → user resolution and the
    # anti-spoof identity injection live, so REST and SSE scope a request identically.
    reentry = McpReentry(identity_key)

    def _admits_mcp_reentry(request: Request, user_data) -> bool:
        """Is this a worker's call the MCP makes back into a route its tools call?

        Both halves, always: the re-entry identity proves the MCP is acting on an `/mcp` request
        this edge admitted, and the row's `"mcp_reentry": true` says this is a route the MCP's
        tools call. Either alone is not enough — a valid re-entry on any other route is refused."""
        return _route_key(request) in _assembly.mcp_reentry and reentry.admits(request, user_data)

    async def _authorize(method: str, request: Request, *, api_key: Optional[str] = None):
        # ``api_key`` overrides the header lookup for a route whose CLIENT protocol carries the key
        # somewhere else (the MCP transport uses ``Authorization: Bearer``). The resolution, the
        # scope check and the identity injection below are the same for every route.
        # A worker's delegation token (`vxd_…`) is resolved like any other bearer: identity verifies
        # it (signature, audience, expiry, the account still existing) and answers with the person it
        # acts for plus the dispatch's ceiling, which rides the signed identity below as
        # `delegation`. It is ADMITTED only on a row whose manifest says `"delegation": true`, or on
        # a row that says `"mcp_reentry": true` when the request is the MCP's own re-entry — see
        # `admission/delegation.py`.
        client_key = api_key if api_key is not None else request.headers.get("x-api-key")
        # Fail-closed: a client route with no key is rejected before any downstream call.
        if not client_key:
            return None, Response(
                content=json.dumps({"detail": "Missing API key"}),
                status_code=401,
                media_type="application/json",
            )

        try:
            user_data = await authorizer.resolve(client_key)
        except AuthUnavailable as e:
            # #495: the validation hop is unreachable/faulted — tell the caller the truth (503,
            # retry), never 401. A valid key must not be reported as invalid because we are slow.
            return None, _auth_unavailable_response(e, span="auth")
        if not user_data:
            return None, Response(
                content=json.dumps({"detail": "Invalid API key"}),
                status_code=401,
                media_type="application/json",
            )

        # Bind the resolved user to the trace context so every later line carries user_id.
        user_id = user_data["user_id"]
        set_user_id(user_id)
        # …and the agent session, when the bearer is a worker's delegation token (Vexa-ai/vexa#1783).
        set_session(session_of_validation(user_data))

        # Per-user request rate limit — a valid key could otherwise fire unlimited requests at
        # the control plane (the max_concurrent_bots cap bounds active bots, not request rate). 429 when
        # the per-user token bucket is empty; the bucket refills continuously (Retry-After: 1s).
        if rate_limiter is not None and not rate_limiter.allow(str(user_id)):
            return None, Response(
                content=json.dumps({"detail": "Rate limit exceeded"}),
                status_code=429,
                media_type="application/json",
                headers={"Retry-After": "1"},
            )

        if (is_delegated(client_key, user_data)
                and _route_key(request) not in _assembly.delegation
                and not _admits_mcp_reentry(request, user_data)):
            # a valid re-entry here means a tool calls a route this edge does not list for tools
            unlisted = reentry.admits(request, user_data)
            log_event(
                "request_denied_reentry_unlisted" if unlisted else "request_denied_delegated_route",
                audience="user",
                level="warning",
                span="auth",
                user_id=user_id,
                fields={"method": method, "path": request.url.path},
            )
            if unlisted:
                return None, reentry_unlisted_response(method, request.url.path)
            return None, delegated_route_response()

        # DEFAULT-DENY FOR SHARED TOKENS, AT THE EDGE. A delegation whose turn other people read
        # (a room's or a shared chat's, `delegation.shared`; or a workspace principal) reaches only
        # the rows its domain's routes.v1 declares `"shared": "allow"`. This is the boundary: the MCP
        # manifest filter is a narrowing of what the model is offered, and a worker can present its
        # bearer to this edge directly. Each service keeps its own check too.
        if is_delegated(client_key, user_data) and shared_delegation(user_data) \
                and _route_key(request) not in _assembly.shared_allow:
            log_event("request_denied_shared_route", audience="user", level="warning", span="auth",
                      user_id=user_id, fields={"method": method, "path": request.url.path})
            return None, shared_route_response()

        # Scope enforcement — DENY BY DEFAULT. Every proxied route declares its scopes in
        # ROUTE_SCOPES; an undeclared route is refused here rather than forwarded, so the failure
        # mode of forgetting a declaration is a 403 the author trips over, not an open door. (The
        # build-time check in create_app means an undeclared route cannot normally reach this at
        # all — this is the second wall, for a route registered onto the app after construction.)
        #
        # Per-RESOURCE authorization is separate: this decides WHICH KEYS reach a route, not which
        # objects they may touch. agent-api authorizes the object each agent row names, the
        # meeting on GET /agent/meeting/stream included; this edge forwards the caller's
        # identity and the request unchanged.
        required = _required_scopes(request, _route_scopes)
        if required is None:
            log_event(
                "request_denied_undeclared_route",
                audience="system",
                level="error",
                span="auth",
                user_id=user_id,
                fields={"method": method, "path": request.url.path},
            )
            return None, _insufficient_scope_response()
        user_scopes = set(user_data.get("scopes", []))
        if not user_scopes & required:
            log_event(
                "request_denied_scope",
                audience="user",
                level="warning",
                span="auth",
                user_id=user_id,
                fields={"method": method, "path": request.url.path, "required": sorted(required)},
            )
            return None, _insufficient_scope_response(required, user_scopes)

        # THE AGENT TIER, PER PERSON (`VEXA_AGENT_ALLOW`). Asked of every agent-domain row — literal,
        # streamed or catch-all, a person's key or the MCP's re-entry with a worker's token, which
        # identity resolved to the person it acts for — after the scope check, before any forward.
        if (_assembly.owner_of.get(_route_key(request)) == "agent"
                and not _agent_allow.admits(user_data)):
            log_event(
                "request_denied_agent_tier",
                audience="user",
                level="warning",
                span="auth",
                user_id=user_id,
                fields={"method": method, "path": request.url.path},
            )
            return None, _agent_tier_refused()

        # USER-facing event: the request was accepted on behalf of this user.
        log_event(
            "request_accepted",
            audience="user",
            span="auth",
            user_id=user_id,
            fields={"method": method, "path": request.url.path},
        )

        # Inject identity headers + forward the SAME trace_id downstream (main.py:322-326, 365).
        # Strip any client-supplied identity/authority headers first (anti-spoofing, main.py:294-296).
        excluded = {"host", "content-length", "transfer-encoding"}
        headers = {k.lower(): v for k, v in request.headers.items() if k.lower() not in excluded}
        for h in list(headers):
            if _is_authority_header(h):
                headers.pop(h, None)
        headers["x-api-key"] = client_key
        # THE RESOLVED IDENTITY, RE-STAMPED (gateway-identity.v1). Every value comes from /internal/validate,
        # never from the client: the user id; the verified email agent-api's membership redeem checks
        # for RESTRICTED invites; the scopes and the bot limit `POST /bots` enforces; the
        # shared-workspace memberships meeting-api authorizes a member's transcript subscribe against;
        # the per-user webhook bot_spawn persists into meeting.data (identity owns it); and,
        # for a worker's delegation token, the dispatch's ceiling. The services behind this edge
        # believe these headers only with the signature beside them — `X-Vexa-Identity`, an Ed25519
        # signature over the same claims with a short expiry, made with a private key only this edge
        # holds — so a process that reaches them past this edge cannot name a user.
        _for_account = _assembly.owner_of.get(_route_key(request)) == "account"
        if _for_account:
            # The hosted account door reads the person only from the signed identity: the caller's raw key
            # and cookie never travel to the webapp, and the token names this door alone (aud).
            headers.pop("x-api-key", None)
            headers.pop("cookie", None)
        if identity_key is not None:
            headers.update(identity_token.signed_headers(
                identity_key, user_data, aud="account" if _for_account else None))
        else:
            headers.update(identity_token.headers_from_claims(
                identity_token.claims_from_validation(user_data)))
        headers[TRACE_HEADER] = get_trace_id() or ""
        # THE PRIVACY MARK (`taint.py`): a worker's request carries its session's current mark to
        # the service (a service with no Redis holds from it), and its answer marks the session.
        unit = session_of_validation(user_data) if is_delegated(client_key, user_data) else None
        if unit:
            request.state.vexa_taint_unit = unit
            headers[taint_mod.STATE_HEADER] = await taint_mod.state_for(taint_marker, unit)
        elif is_delegated(client_key, user_data):
            headers[taint_mod.STATE_HEADER] = taint_mod.UNVERIFIABLE
        return headers, None

    async def _mark_answer(request: Request, status: int, label: Optional[str]) -> bool:
        """Mark the worker's session from a forwarded answer's label. False = refuse the answer."""
        unit = getattr(request.state, "vexa_taint_unit", None)
        if not unit or _assembly.owner_of.get(_route_key(request)) not in taint_mod.MARKED_DOMAINS:
            return True
        ok = await taint_mod.mark_from_response(taint_marker, unit, status, label)
        if not ok:
            log_event("privacy_mark_unavailable", audience="system", level="error", span="proxy",
                      fields={"method": request.method, "path": request.url.path})
        return ok

    def _mark_refused() -> Response:
        return Response(content=json.dumps({"detail": taint_mod.mark_unavailable_body()}),
                        status_code=503, media_type="application/json")

    # --- the REST proxy: faithful carve of main.forward_request for client (non-admin) routes.
    async def _forward(method: str, url: str, request: Request, *, api_key: Optional[str] = None,
                       timeout: Optional[float] = None) -> Response:
        headers, error = await _authorize(method, request, api_key=api_key)
        if error is not None:
            return error

        content = await request.body()
        # A public gateway must not LEAK its own 500 for an UPSTREAM fault: map a slow upstream → 504 and
        # an unreachable/transport-failed upstream → 502, so a client can tell "backend down" from
        # "gateway broke" (and get a retryable signal). Timeout is a subclass of RequestError → catch it first.
        try:
            waited, attempt = 0.0, 0
            while True:
                try:
                    resp = await downstream.request(
                        method,
                        url,
                        headers=headers,
                        params=dict(request.query_params) or None,
                        content=content,
                        **({} if timeout is None else {"timeout": timeout}),
                    )
                    break
                except httpx.ConnectError:
                    # NOTHING WAS SENT (see CONNECT_RETRY_WINDOW_S): the upstream is between
                    # containers. Wait it out, briefly, then answer as before.
                    pause = _CONNECT_BACKOFF_S[min(attempt, len(_CONNECT_BACKOFF_S) - 1)]
                    if waited + pause > CONNECT_RETRY_WINDOW_S:
                        raise
                    await _retry_sleep(pause)
                    waited += pause
                    attempt += 1
        except httpx.InvalidURL:
            # Not a RequestError: without this arm an unparseable hop URL surfaces as a gateway 500
            # even though the fault is in what the CALLER put in the path.
            return invalid_path_param_response()
        except httpx.TimeoutException:
            return _upstream_fault(url, None)
        except httpx.RequestError as e:
            return _upstream_fault(url, e)

        # SYSTEM/debug event: the proxy hop completed.
        log_event(
            "downstream_forwarded",
            audience="system",
            level="debug",
            span="proxy",
            fields={"method": method, "path": url, "downstream_status": resp.status_code},
        )

        if not await _mark_answer(request, resp.status_code, resp.headers.get(taint_mod.LABEL_HEADER)):
            return _mark_refused()

        # Return downstream body + status VERBATIM (drop hop-by-hop headers; main.py:367).
        resp_headers = resp.headers
        media_type = "application/json"
        try:
            media_type = resp_headers.get("content-type", "application/json")
        except Exception:
            pass
        # Preserve the END-TO-END headers a media/range response needs. The buffered proxy
        # otherwise returns a 206 with no Content-Range, which browsers treat as a protocol
        # violation and abort — breaking recording playback (<audio>/<video> Range streaming).
        # Length/encoding headers are intentionally NOT copied: Starlette recomputes
        # Content-Length from the (already httpx-decoded) body; a stale one would corrupt it.
        # ``mcp-session-id``/``mcp-protocol-version`` join them for the same reason: they are the
        # MCP transport's session binding, and a forward that eats them breaks the handshake.
        # ``retry-after`` is how a downstream 429 (speak, chat) says when to try again.
        passthrough = {
            k: resp_headers[k]
            for k in ("content-range", "accept-ranges", "content-disposition", "retry-after") + _MCP_HEADERS
            if k in resp_headers
        }
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=media_type,
            headers=passthrough,
        )

    def _meeting(path: str) -> str:
        return f"{meeting_api_url}{path}"

    # A MEETINGS ROW'S HOP IS ITS MANIFEST ROW'S, FILLED ONE OPAQUE SEGMENT AT A TIME. The target is
    # the row's own path, or the `upstream` it declares (`/user/webhook/deliveries` is meeting-api's
    # `/webhooks/deliveries`) — the same field meeting-api reads to check, on each of its routes, the
    # scopes this edge checked (`meeting_api/route_scopes.py`), so the two cannot disagree about
    # which row reaches which route. Every `{name}` is filled from what the request matched under the
    # forwarded-row rule (`paths.forwarded_param`): a `.`/`..` value, or an encoded `/` or `\`
    # anywhere in the target, is a 400 before the caller is authorized; anything else, `?` and `#`
    # included, is percent-encoded into the one segment it arrived in. Starlette hands a handler its
    # parameters DECODED, so a raw interpolation would let `%2E%2E` or `%23` reshape the hop and land
    # it on a meeting-api route other than the one whose scope was checked here.
    def _meeting_target(request: Request) -> Tuple[Optional[str], Optional[Response]]:
        key = _route_key(request)
        if key is None or _assembly.owner_of.get(key) != "meetings":
            return None, _insufficient_scope_response()  # not a meetings row: nothing to forward
        error = forwarded_target_error(request)
        if error is not None:
            return None, error
        target = _assembly.upstream.get(key, key[1])
        for name in routes_manifest.params_of(target):
            segment, error = forwarded_param(str(request.path_params.get(name, "")), request)
            if error is not None:
                return None, error
            target = target.replace("{" + name + "}", segment, 1)
        # A catch-all row (the sign-in session's live-view files) forwards its tail verbatim under
        # the catch-all rule (`paths.tail_path`): each segment re-encoded, a dot segment refused.
        if target.endswith(routes_manifest.CATCH_ALL):
            tail, error = tail_path(str(request.path_params.get("path", "")), request)
            if error is not None:
                return None, error
            target = target[:-len(routes_manifest.CATCH_ALL)] + tail
        return _meeting(target), None

    async def _forward_meeting(request: Request, *, timeout: Optional[float] = None) -> Response:
        url, error = _meeting_target(request)
        if error is not None:
            return error
        return await _forward(request.method, url, request, timeout=timeout)

    # A MEETINGS ROW WHOSE ANSWER IS RELAYED, NOT BUFFERED: opened as a stream under the row's own
    # `timeout`, each piece passed on as it arrives, with the `relay` headers. Authorization, the target
    # and the identity it carries are the buffered forward's, unchanged. `retry_connect` waits out a
    # refused connect as that forward does (safe only where no body was sent); `mark` puts the answer
    # under the privacy mark.
    async def _relay_meeting(request: Request, *, timeout: httpx.Timeout, relay: Tuple[str, ...],
                             default_type: str, content=None, retry_connect: bool = False,
                             mark: bool = False) -> Response:
        url, error = _meeting_target(request)
        if error is not None:
            return error
        headers, error = await _authorize(request.method, request)
        if error is not None:
            return error
        stack = AsyncExitStack()
        waited, attempt = 0.0, 0
        try:
            while True:
                try:
                    upstream = await stack.enter_async_context(downstream.open_stream(
                        request.method, url, headers=headers, params=dict(request.query_params) or None,
                        content=content, timeout=timeout))
                    break
                except httpx.ConnectError:
                    pause = _CONNECT_BACKOFF_S[min(attempt, len(_CONNECT_BACKOFF_S) - 1)]
                    if not retry_connect or waited + pause > CONNECT_RETRY_WINDOW_S:
                        raise
                    await _retry_sleep(pause)
                    waited += pause
                    attempt += 1
        except httpx.InvalidURL:
            await stack.aclose()
            return invalid_path_param_response()
        except httpx.TimeoutException:
            await stack.aclose()
            return _upstream_fault(url, None)
        except httpx.RequestError as e:
            await stack.aclose()
            return _upstream_fault(url, e)
        log_event("downstream_stream_opened", audience="system", level="debug", span="proxy",
                  fields={"method": request.method, "path": url, "downstream_status": upstream.status_code})

        up = upstream.headers
        if mark and not await _mark_answer(request, upstream.status_code, up.get(taint_mod.LABEL_HEADER)):
            await stack.aclose()
            return _mark_refused()

        async def body():
            async with stack:  # closes the downstream stream when the client goes away
                async for chunk in upstream.aiter_bytes():
                    yield chunk

        return StreamingResponse(body(), status_code=upstream.status_code,
                                 media_type=up.get("content-type") or default_type,
                                 headers={k: up[k] for k in relay if k in up})

    # A MEETING BUNDLE IS ONE FILE OF UP TO HUNDREDS OF MB. The request body is relayed as it arrives
    # too (never read into this process), so a connect is not tried again. Its deadline,
    # `BUNDLE_TIMEOUT`, is scoped to these rows, so no other route's fault detection loosens.
    async def _forward_meeting_bundle(request: Request) -> Response:
        return await _relay_meeting(
            request, timeout=BUNDLE_TIMEOUT, relay=_BUNDLE_HEADERS, default_type="application/json",
            content=request.stream() if request.method == "POST" else None)

    # A RECORDING'S BYTES. The raw media row (and its `download` alias) answers a whole master — up to
    # tens of MB per request, and the browser's first `Range: bytes=0-` IS the whole file — with the
    # media headers a 200/206/416 needs. A GET with no body, so a refused connect is tried again.
    async def _forward_meeting_media(request: Request) -> Response:
        return await _relay_meeting(
            request, timeout=MEDIA_TIMEOUT, relay=_MEDIA_HEADERS, default_type="application/octet-stream",
            retry_connect=True, mark=True)

    # ---- CORE routes (each forwards to the matching downstream path, per main's route table) ----
    # Bot accounts: saved signed-in browser profiles a meeting bot can join as, and the
    # short-lived sign-in sessions a person makes one through. meeting-api owns them; a session is
    # readable only by the person who opened it, which meeting-api decides. Ids are 32 hex.
    @app.get("/bot-accounts")
    async def list_bot_accounts(request: Request):
        return await _forward_meeting(request)

    @app.post("/bot-accounts/sessions", status_code=201)
    async def open_bot_account_session(request: Request):
        return await _forward_meeting(request)

    # A fresh one-use view ticket for the owner's own open session (forward/vnc_relay.py: the ticket path).
    @app.post("/bot-accounts/sessions/{session_id}/ticket", status_code=201)
    async def bot_account_session_ticket(request: Request,
                                         session_id: str = Path(pattern=_HEX32)):
        return await _forward_meeting(request)

    @app.get("/bot-accounts/sessions/{session_id}")
    async def get_bot_account_session(request: Request,
                                      session_id: str = Path(pattern=_HEX32)):
        return await _forward_meeting(request)

    @app.delete("/bot-accounts/sessions/{session_id}")
    async def close_bot_account_session(request: Request,
                                        session_id: str = Path(pattern=_HEX32)):
        return await _forward_meeting(request)

    # The live view's web client (noVNC's files, served by the session's workload): the bytes and
    # their content-type come back as meeting-api answered them.
    @app.get("/bot-accounts/sessions/{session_id}/view/{path:path}")
    async def view_bot_account_session(path: str, request: Request,
                                       session_id: str = Path(pattern=_HEX32)):
        return await _forward_meeting(request)

    @app.delete("/bot-accounts/{account_id}")
    async def delete_bot_account(request: Request, account_id: str = Path(pattern=_HEX32)):
        return await _forward_meeting(request)

    # The person's Default bot account (served by meeting-api): {"on": true|false}.
    @app.put("/bot-accounts/{account_id}/default")
    async def default_bot_account(request: Request, account_id: str = Path(pattern=_HEX32)):
        return await _forward_meeting(request)

    @app.post("/bot-accounts/{account_id}/verify", status_code=202)
    async def verify_bot_account(request: Request, account_id: str = Path(pattern=_HEX32)):
        return await _forward_meeting(request)

    @app.get("/bots")
    async def list_bots(request: Request):
        return await _forward_meeting(request)

    @app.post("/bots", status_code=201)
    async def create_bot(request: Request):
        return await _forward_meeting(request)

    @app.get("/bots/status")
    async def bots_status(request: Request):
        return await _forward_meeting(request)

    @app.delete("/bots/{platform}/{native_meeting_id}")
    async def stop_bot(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    @app.put("/bots/{platform}/{native_meeting_id}/config", status_code=202)
    async def update_config(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    @app.post("/bots/{platform}/{native_meeting_id}/speak")
    async def speak(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # Stop speaking (acts.v1 `speak_stop`): meeting-api resolves the bots and publishes it (#1866).
    @app.delete("/bots/{platform}/{native_meeting_id}/speak")
    async def stop_speaking(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # Cross-tenant leak fix: the by-ROW-id transcript read the terminal uses to fetch EXACTLY the
    # row it displays (owner-scoped downstream). Registered BEFORE the native route so `by-id` is not
    # matched as a {platform}. Forwarded verbatim; the auth/identity prep (X-User-Id) is shared.
    @app.get("/transcripts/by-id/{meeting_id}")
    async def transcript_by_id(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    # Redeem an INDEPENDENT transcript share token. Declared BEFORE the {platform}/{native}
    # GET so `share/accept` is not matched as a 2-segment transcript path.
    @app.post("/transcripts/share/accept")
    async def accept_transcript_share(request: Request):
        return await _forward_meeting(request)

    # native-keyed share MINT alias (#579): the 0.10 api.v1 share path. The mint MOVED to
    # POST /meetings/{platform}/{native}/share in 0.12; alias the old transcripts path to it so a
    # 0.10 client no longer 404s. NOTE (signed): the 0.12 mint returns the capability-token share
    # shape ({id, token, mode, expires_at}), NOT the sealed TranscriptShareResponse public-URL shape
    # ({share_id, url, expires_at, expires_in_seconds}) — the public-URL-share backend is gone; only
    # the capability-token share exists. See the PR's "signed gaps" section.
    # by-ROW-id share alias, mirroring the `transcripts/by-id` read above so a client that knows a
    # meeting only as a row id has one path shape for both. Declared BEFORE the {platform}/{native}
    # form so `by-id` is not captured as a platform name.
    @app.post("/transcripts/by-id/{meeting_id}/share")
    async def mint_transcript_share_by_id_alias(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    @app.post("/transcripts/{platform}/{native_meeting_id}/share")
    async def mint_transcript_share_alias(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # Declared BEFORE /transcripts/{platform}/... so `search` is matched as a literal, not
    # captured as a platform name.
    @app.get("/transcripts/search")
    async def search_transcripts(request: Request):
        return await _forward_meeting(request)

    # These two wait at meeting-api until there is something to answer, at most 25 s: under this
    # forward's own 30 s deadline.
    @app.get("/link/events")
    async def link_events(request: Request):
        return await _forward_meeting(request)

    @app.get("/transcripts/{platform}/{native_meeting_id}/signal")
    async def wait_for_signal(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    @app.get("/transcripts/{platform}/{native_meeting_id}")
    async def transcript(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # The languages a caller's bots can transcribe (transcription-language.v1 LanguageCatalog).
    @app.get("/transcription/languages")
    async def transcription_languages(request: Request):
        return await _forward_meeting(request)

    @app.get("/recordings")
    async def list_recordings(request: Request):
        return await _forward_meeting(request)

    @app.get("/recordings/{recording_id}")
    async def get_recording(recording_id: int, request: Request):
        return await _forward_meeting(request)

    @app.delete("/recordings/{recording_id}")
    async def delete_recording(recording_id: int, request: Request):
        return await _forward_meeting(request)

    # finalize-on-read master metadata (audio|video); the recording player fetches this, then the
    # raw_url it returns. ?type= is preserved by _forward.
    @app.get("/recordings/{recording_id}/master")
    async def get_recording_master(recording_id: int, request: Request):
        return await _forward_meeting(request)

    # A screen recording as HLS: the playlist and the parts it names, one file per request.
    @app.get("/recordings/{recording_id}/hls/{name}")
    async def get_recording_hls(recording_id: int, name: str, request: Request):
        return await _forward_meeting(request)

    # The master byte stream the recording player loads (the master metadata's raw_url points here).
    # Relayed as a stream (`_forward_meeting_media`), Range and the media headers preserved.
    @app.get("/recordings/{recording_id}/media/{media_file_id}/raw")
    async def get_recording_media_raw(recording_id: int, media_file_id: int, request: Request):
        return await _forward_meeting_media(request)

    # native download alias (#579): the sealed api.v1 media-download path a 0.10 client calls.
    # 0.12 renamed the media byte route to .../raw (finalize-on-read master stream); alias .../download
    # to it so recording playback no longer 404s. Forwarded verbatim (Range headers preserved).
    @app.get("/recordings/{recording_id}/media/{media_file_id}/download")
    async def get_recording_media_download(recording_id: int, media_file_id: int, request: Request):
        return await _forward_meeting_media(request)

    @app.get("/meetings")
    async def meetings(request: Request):
        return await _forward_meeting(request)

    # Create a PLANNED meeting (intent status, no bot) — the Meetings surface's "Plan a meeting".
    @app.post("/meetings", status_code=201)
    async def create_planned_meeting(request: Request):
        return await _forward_meeting(request)

    # Import a meeting-bundle.v1 archive as a new meeting the caller owns (`?dry_run=true` previews
    # it and writes nothing). A literal segment, so it is never matched as a row id.
    @app.post("/meetings/import")
    async def import_meeting_bundle(request: Request):
        return await _forward_meeting_bundle(request)

    # Counts of how the caller's meetings ended. A literal segment, so it is declared before the row id.
    @app.get("/meetings/completion-summary")
    async def meetings_completion_summary(request: Request):
        return await _forward_meeting(request)

    # Upload a recording (the body is the audio file) as a new meeting the caller owns, streamed like
    # an import. A literal segment, so it is never matched as a row id.
    @app.post("/meetings/upload")
    async def upload_meeting_recording(request: Request):
        return await _forward_meeting_bundle(request)

    # Single meeting — forwards to meeting-api's GET /meetings/{id} (the meeting-detail page reads it).
    @app.get("/meetings/{meeting_id}")
    async def meeting(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    # The meeting as one portable meeting-bundle.v1 file, for its owner. The zip and its
    # Content-Disposition pass through verbatim.
    @app.get("/meetings/{meeting_id}/export")
    async def export_meeting_bundle(meeting_id: int, request: Request):
        return await _forward_meeting_bundle(request)

    # The same export with a parts archive as the body: the meeting's workspace tree and notes page,
    # which the owner's client fetched from the agent domain, placed into the bundle by meeting-api.
    @app.post("/meetings/{meeting_id}/export")
    async def export_meeting_bundle_with_parts(meeting_id: int, request: Request):
        return await _forward_meeting_bundle(request)

    # A room's planned call as an iCalendar file, for its creator to send from their own calendar
    # (rooms). The text/calendar body and its Content-Disposition pass through verbatim.
    @app.get("/meetings/{meeting_id}/ics")
    async def planned_meeting_ics(meeting_id: int, request: Request):
        return await _forward_meeting_bundle(request)

    # Edit / delete a PLANNED meeting by ROW id (owner-scoped; meeting-api refuses FSM rows with 409).
    @app.patch("/meetings/{meeting_id}")
    async def patch_planned_meeting(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    # Deferred transcription from the recording (#525): the sealed api.v1 route, forwarded to
    # meeting-api's transcribe module.
    # Synchronous by design (the client waits for its transcript), so the forward outlives the
    # default 30s hop: master upload + STT + the deferred tier's bounded 503 backoff.
    @app.post("/meetings/{meeting_id}/transcribe")
    async def transcribe_meeting(meeting_id: int, request: Request):
        return await _forward_meeting(request, timeout=660.0)

    @app.delete("/meetings/{meeting_id}", status_code=204)
    async def delete_planned_meeting(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    # User-owned scheduling intent (schedule/cancel) — the Meetings surface's Schedule/Cancel action
    # PUTs here; forwards to meeting-api's PUT /meetings/{platform}/{native}/intent (owner-scoped).
    # Mint an INDEPENDENT transcript share link for a meeting (owner).
    # The caller's own description of a meeting — title + arbitrary metadata — writable in ANY
    # status (meeting-api refuses nothing here; nothing in the dispatch pipeline reads it).
    @app.post("/meetings/{platform}/{native_meeting_id}/annotate")
    async def annotate_meeting(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # Annotate by ROW id — the identity a meeting always has. The (platform, native) pair is not
    # one: a Google Meet room code is reused across sessions and downstream resolves it to the
    # caller's NEWEST row, so an older meeting on a recurring link could be READ (that is what
    # /transcripts/by-id above is for) but never written back to. Three segments against the pair
    # route's four, so neither shadows the other on segment count — the same property
    # POST /meetings/{meeting_id}/share below already relies on.
    @app.post("/meetings/{meeting_id}/annotate")
    async def annotate_meeting_by_id(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    # Mint by ROW id — the identity a meeting always has. The (platform, native) pair is not one: a
    # row planned from an invite whose url matched no platform is platform='unknown' with an empty
    # native, so the pair route below 404s on it and the caller (the attendee-mail fan-out) shipped
    # links with no capability. Three segments against the pair route's four, so on segment count
    # alone neither shadows the other — the same property the by-ROW-id notes above rely on. Same
    # _forward, so the same auth/identity header prep (X-User-Id, X-User-Email, X-User-Workspaces).
    @app.post("/meetings/{meeting_id}/share")
    async def mint_transcript_share_by_id(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    # The OWNER's side of a share: who can read this meeting, the recording setting, and taking
    # access back — a grant (an invite or a link) or one reader. Row-id addressed like the mint above;
    # meeting-api owner-scopes every one (404 for a meeting that is not the caller's). The `int`
    # meeting id keeps `PATCH /meetings/42/access` off the pair route, whose first segment is a
    # platform name.
    @app.get("/meetings/{meeting_id}/access")
    async def get_meeting_access(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    @app.patch("/meetings/{meeting_id}/access")
    async def set_meeting_access(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    @app.delete("/meetings/{meeting_id}/share/{grant_id}")
    async def revoke_meeting_share(meeting_id: int, grant_id: str, request: Request):
        return await _forward_meeting(request)

    @app.delete("/meetings/{meeting_id}/viewers/{viewer_id}")
    async def remove_meeting_viewer(meeting_id: int, viewer_id: int, request: Request):
        return await _forward_meeting(request)

    # Import a transcript into a meeting the caller owns — "this already happened, here are its
    # words" — and complete it. Row-id addressed like the mint above; same _forward, so the same
    # key→identity resolution (X-User-Id) the meeting-api route scopes on.
    @app.post("/meetings/{meeting_id}/transcript-import")
    async def import_meeting_transcript(meeting_id: int, request: Request):
        return await _forward_meeting(request)

    @app.post("/meetings/{platform}/{native_meeting_id}/share")
    async def mint_transcript_share(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # Bind a meeting to a shared workspace (owner) — an optional convenience.
    @app.post("/meetings/{platform}/{native_meeting_id}/workspace")
    async def bind_meeting_workspace(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # Who was in this meeting, as far as the core actually knows — invitation attendees + heard
    # speakers, each row labelled with its source (Vexa-ai/vexa#451). Owner-scoped downstream.
    @app.get("/meetings/{platform}/{native_meeting_id}/participants")
    async def get_meeting_participants(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    @app.put("/meetings/{platform}/{native_meeting_id}/intent")
    async def set_meeting_intent(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # native-keyed mutate (#579): the sealed api.v1 PATCH/DELETE a 0.10 client (incl. the shipped
    # dashboard) calls by (platform, native_meeting_id). Thin passthrough — meeting-api resolves
    # (platform, native) → the caller's newest OWNED row and forwards to the same row-id handler
    # (unknown/unowned native → 404, FSM-owned row → 409). Additive: the by-ROW-id int routes above
    # are unchanged; these 2-segment paths never shadow them (FastAPI matches on segment count).
    @app.patch("/meetings/{platform}/{native_meeting_id}")
    async def patch_native_meeting(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    @app.delete("/meetings/{platform}/{native_meeting_id}")
    async def delete_native_meeting(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    # native-keyed in-meeting chat (sealed api.v1). GET reads the meeting's captured chat (the
    # `source:'chat'` transcript segments); POST sends a line into the meeting — meeting-api publishes
    # it to the bot as an acts.v1 `chat_send` and answers a `request_id`; GET …/chat/{request_id}
    # reads whether that line posted. Thin passthroughs: owner resolution, the active-meeting check,
    # the command publish and the delivery record all live in meeting-api.
    @app.get("/bots/{platform}/{native_meeting_id}/chat")
    async def read_meeting_chat(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    @app.post("/bots/{platform}/{native_meeting_id}/chat")
    async def send_meeting_chat(platform: MeetingPlatform, native_meeting_id: str, request: Request):
        return await _forward_meeting(request)

    @app.get("/bots/{platform}/{native_meeting_id}/chat/{request_id}")
    async def read_meeting_chat_send(platform: MeetingPlatform, native_meeting_id: str, request_id: str,
                                     request: Request):
        return await _forward_meeting(request)

    # ---- user self-serve webhook config (main.py:1080 set_user_webhook_proxy) ----
    # Identity OWNS the config (user.data JSONB via admin-api); the gateway is the public edge for
    # it, exactly like the meeting routes: _forward resolves the key via /internal/validate (the
    # Authorizer), injects identity headers, and returns the downstream body + status verbatim.
    # Scoped BOT_OR_TX: the webhook is account config for the two service domains, so a key that
    # owns either may manage it — but a key that owns NEITHER may not. Until rc.18 this route had
    # no entry at all, and "no entry" meant "no check".
    def _admin(path: str) -> str:
        return f"{admin_api_url}{path}"

    # ---- POST /connect — the ONE route forwarded with no key (identity's `app/connect.py`). A verified
    # sign-in elsewhere gets its Vexa user and that user's own key. There is no key to resolve: the raw
    # ID token in the body is the only credential, and identity verifies it. So this never goes through
    # `_forward`, whose `_authorize` refuses a call with no key. The edge caps the body and the calls
    # from each address, strips every header a client may not set (and any key: this route takes none),
    # adds NO identity header, and passes the answer on unchanged.
    _connect_limiter = connect_limiter if connect_limiter is not None else AddressCap()
    _connect_guard: list = []

    def _connect_address(request: Request) -> str:
        """The caller's address, through the trusted proxies the operator names (GUARD_TRUSTED_PROXIES),
        exactly as the edge guard resolves it — a spoofed X-Forwarded-For from anyone else is ignored."""
        from vexa_gateway.admission.address_guard import build_guard_config, resolve_ws_client_ip  # noqa: PLC0415
        if not _connect_guard:
            _connect_guard.append(build_guard_config())
        return resolve_ws_client_ip(request, _connect_guard[0])

    def _connect_refused(status_code: int, detail: str, headers: Optional[dict] = None) -> Response:
        return Response(content=json.dumps({"detail": detail}), status_code=status_code,
                        media_type="application/json", headers=headers)

    async def _forward_no_key(method: str, url: str, request: Request) -> Response:
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > CONNECT_MAX_BODY_BYTES:
            return _connect_refused(413, f"request body is larger than {CONNECT_MAX_BODY_BYTES} bytes")
        if not _connect_limiter.allow(_connect_address(request)):
            return _connect_refused(429, "Rate limit exceeded", {"Retry-After": "6"})
        # The cap holds WHILE the body streams, whatever its Content-Type or length header: past it,
        # reading stops and nothing is forwarded.
        chunks: List[bytes] = []
        seen = 0
        async for chunk in request.stream():
            seen += len(chunk)
            if seen > CONNECT_MAX_BODY_BYTES:
                return _connect_refused(413, f"request body is larger than {CONNECT_MAX_BODY_BYTES} bytes")
            chunks.append(chunk)
        content = b"".join(chunks)
        if not content.strip():
            return _connect_refused(400, "a body is required")
        excluded = {"host", "content-length", "transfer-encoding", "x-api-key", "authorization", "cookie"}
        headers = {k.lower(): v for k, v in request.headers.items()
                   if k.lower() not in excluded and not _is_authority_header(k)}
        headers[TRACE_HEADER] = get_trace_id() or ""
        try:
            resp = await downstream.request(method, url, headers=headers, content=content)
        except httpx.InvalidURL:
            return invalid_path_param_response()
        except httpx.TimeoutException:
            return _upstream_fault(url, None)
        except httpx.RequestError as e:
            return _upstream_fault(url, e)
        log_event("downstream_forwarded", audience="system", level="debug", span="proxy",
                  fields={"method": method, "path": url, "downstream_status": resp.status_code})
        return Response(content=resp.content, status_code=resp.status_code,
                        media_type=resp.headers.get("content-type", "application/json"))

    @app.post("/connect")
    async def connect(request: Request):
        return await _forward_no_key("POST", _admin("/connect"), request)

    @app.put("/user/webhook")
    async def set_user_webhook(request: Request):
        return await _forward("PUT", _admin("/user/webhook"), request)

    # Read-back for the self-serve config (admin-api masks the secret before it ships).
    @app.get("/user/webhook")
    async def get_user_webhook(request: Request):
        return await _forward("GET", _admin("/user/webhook"), request)

    # ---- the person's own settings and workspace regime (identity owns both, user.data via
    # admin-api; Vexa-ai/vexa#1783). The one MCP's `settings*` and `workspace_regime*` tools call
    # back through these, so the rows admit the MCP's re-entry. ----
    @app.get("/user/settings")
    async def get_user_settings(request: Request):
        return await _forward("GET", _admin("/user/settings"), request)

    @app.put("/user/settings")
    async def set_user_setting(request: Request):
        return await _forward("PUT", _admin("/user/settings"), request)

    @app.get("/user/workspace-regime")
    async def get_user_workspace_regime(request: Request):
        return await _forward("GET", _admin("/user/workspace-regime"), request)

    @app.put("/user/workspace-regime")
    async def set_user_workspace_regime(request: Request):
        return await _forward("PUT", _admin("/user/workspace-regime"), request)

    # ---- the person's own photo (identity keeps it). The person's own key only: these rows
    # admit neither a delegation nor the MCP's re-entry — an agent may suggest a photo, never set one.
    @app.get("/user/photo")
    async def get_user_photo(request: Request):
        return await _forward("GET", _admin("/user/photo"), request)

    @app.put("/user/photo")
    async def set_user_photo(request: Request):
        return await _forward("PUT", _admin("/user/photo"), request)

    @app.delete("/user/photo")
    async def delete_user_photo(request: Request):
        return await _forward("DELETE", _admin("/user/photo"), request)
    # ---- the person's notification policy (identity; Settings → Notifications). The
    # person's own key only: no delegation, no MCP re-entry — how a person is interrupted is theirs.
    @app.get("/user/notifications")
    async def get_user_notifications(request: Request):
        return await _forward("GET", _admin("/user/notifications"), request)

    @app.put("/user/notifications")
    async def set_user_notifications(request: Request):
        return await _forward("PUT", _admin("/user/notifications"), request)

    # ---- the person's PUBLIC PROFILE, company verification and the directory (identity is the
    # one writer, admin-api refuses all of it unless `public_profiles` is switched on by name). ----
    @app.get("/user/profile")
    async def get_user_profile(request: Request):
        return await _forward("GET", _admin("/user/profile"), request)

    @app.put("/user/profile")
    async def set_user_profile(request: Request):
        return await _forward("PUT", _admin("/user/profile"), request)

    @app.post("/user/profile/withdraw")
    async def withdraw_user_profile(request: Request):
        return await _forward("POST", _admin("/user/profile/withdraw"), request)

    @app.post("/user/company-verification")
    async def start_company_verification(request: Request):
        return await _forward("POST", _admin("/user/company-verification"), request)

    @app.post("/user/company-verification/check")
    async def check_company_verification(request: Request):
        return await _forward("POST", _admin("/user/company-verification/check"), request)

    @app.get("/user/directory/profiles")
    async def search_directory_profiles(request: Request):
        return await _forward("GET", _admin("/user/directory/profiles"), request)

    @app.get("/user/directory/profiles/{handle}")
    async def read_directory_profile(handle: str, request: Request):
        return await _forward("GET", _admin(f"/user/directory/profiles/{quote(handle, safe='')}"), request)

    # #841: the per-user webhook DELIVERY HISTORY — the queryable record of real delivery outcomes
    # (the user-facing completion of #815→#817). Unlike the config above (identity-owned, admin-api),
    # the deliveries live in meeting-api (the dispatcher that records each outcome), so this forwards
    # THERE. Scoped BOT_OR_TX like the config above; the shared auth prep injects X-User-Id so
    # meeting-api scopes the read to the owner.
    @app.get("/user/webhook/deliveries")
    async def get_user_webhook_deliveries(request: Request):
        return await _forward_meeting(request)

    # ---- user self-serve calendar-sync config (identity owns it, same shape as /user/webhook).
    # The ICS URL is a secret — admin-api masks it on every read-back. Scoped ["bot","tx"] like every
    # row (#1922): auto-join spawns bots, and any key that is not browser-only may send bots. ----
    # calendar-sync feedback edges live in MEETING-api (they run the sync), unlike the config
    # (identity). Registered before the config routes only for reading clarity - paths are exact.
    @app.get("/user/calendar/sync")
    async def get_user_calendar_sync(request: Request):
        return await _forward_meeting(request)

    @app.post("/user/calendar/sync")
    async def run_user_calendar_sync(request: Request):
        return await _forward_meeting(request)

    @app.put("/user/calendar")
    async def set_user_calendar(request: Request):
        return await _forward("PUT", _admin("/user/calendar"), request)

    @app.get("/user/calendar")
    async def get_user_calendar(request: Request):
        return await _forward("GET", _admin("/user/calendar"), request)

    @app.get("/user/calendars")
    async def list_user_calendars(request: Request):
        return await _forward("GET", _admin("/user/calendars"), request)

    @app.post("/user/calendars")
    async def create_user_calendar(request: Request):
        return await _forward("POST", _admin("/user/calendars"), request)

    @app.patch("/user/calendars/{calendar_id}")
    async def update_user_calendar(calendar_id: str, request: Request):
        segment, error = path_segment(calendar_id)
        if error is not None:
            return error
        return await _forward("PATCH", _admin(f"/user/calendars/{segment}"), request)

    @app.delete("/user/calendars/{calendar_id}")
    async def delete_user_calendar(calendar_id: str, request: Request):
        segment, error = path_segment(calendar_id)
        if error is not None:
            return error
        return await _forward("DELETE", _admin(f"/user/calendars/{segment}"), request)

    @app.get("/user/calendars/{calendar_id}/sync")
    async def get_calendar_connection_sync(calendar_id: str, request: Request):
        return await _forward_meeting(request)

    @app.post("/user/calendars/{calendar_id}/sync")
    async def run_calendar_connection_sync(calendar_id: str, request: Request):
        return await _forward_meeting(request)

    # ---- user self-serve model + transcription prefs (identity owns them, same shape as
    # /user/webhook: secrets masked by admin-api on every read-back, scoped BOT_OR_TX). ----
    @app.put("/user/models")
    async def set_user_models(request: Request):
        return await _forward("PUT", _admin("/user/models"), request)

    @app.get("/user/models")
    async def get_user_models(request: Request):
        return await _forward("GET", _admin("/user/models"), request)

    @app.put("/user/transcription")
    async def set_user_transcription(request: Request):
        return await _forward("PUT", _admin("/user/transcription"), request)

    @app.get("/user/transcription")
    async def get_user_transcription(request: Request):
        return await _forward("GET", _admin("/user/transcription"), request)

    # ---- the AGENT domain: fronted wholesale under the prefix its manifest declares
    # (`forward`), so the SAME edge resolves key → user and injects X-User-Id; agent-api derives
    # `subject` from it (never the client). The terminal therefore talks ONLY to the gateway.
    # The agent SSE routes (chat turn · live meeting feed) must be STREAMED, not buffered like the JSON
    # routes — so they get their own forward, declared BEFORE the catch-all so they win. Identity is
    # injected by the SAME _authorize the buffered proxy uses (so the streamed turn is scoped identically).
    SSE_HEADERS = {"Content-Type": "text/event-stream", "Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

    async def _forward_stream(method: str, url: str, request: Request) -> Response:
        headers, error = await _authorize(method, request)
        if error is not None:
            return error
        content = await request.body()
        params = dict(request.query_params) or None

        # THE HEAD DECIDES, NOT THE ROUTE. Only an upstream that answered a 2xx event stream is
        # relayed as SSE; a refusal (403 from a person-only verb, 501, 404) or any other non-stream
        # answer reaches the caller with the upstream's own status and body, instead of a 200 SSE
        # envelope wrapped around an error. Transport failures map to 504/502 as the buffered
        # forward maps them.
        stack = AsyncExitStack()
        try:
            upstream = await stack.enter_async_context(
                downstream.open_stream(method, url, headers=headers, params=params, content=content))
        except httpx.TimeoutException:
            await stack.aclose()
            return _upstream_fault(url, None)
        except httpx.RequestError as e:
            await stack.aclose()
            return _upstream_fault(url, e)

        if not await _mark_answer(request, upstream.status_code,
                                  upstream.headers.get(taint_mod.LABEL_HEADER)):
            await stack.aclose()
            return _mark_refused()
        media_type = upstream.headers.get("content-type") or "application/json"
        if not (200 <= upstream.status_code < 300 and media_type.startswith("text/event-stream")):
            try:
                answer = b"".join([chunk async for chunk in upstream.aiter_bytes()])
            finally:
                await stack.aclose()
            return Response(content=answer, status_code=upstream.status_code, media_type=media_type)

        async def body():
            async with stack:  # closes the downstream stream when the client goes away
                async for chunk in upstream.aiter_bytes():
                    yield chunk

        return StreamingResponse(body(), media_type="text/event-stream", headers=SSE_HEADERS)

    # The RELAY forward: like _forward_stream, the body is streamed and never buffered — but the
    # UPSTREAM's own head is carried through (status + content-type + the transport headers named
    # in _MCP_HEADERS) instead of the gateway minting an SSE envelope of its own. A route uses this
    # when the upstream, not the gateway, decides what the answer is: the MCP streamable-HTTP leg
    # answers an SSE stream, a JSON error, or a session-handshake refusal over the SAME GET, and
    # the gateway must not decide which by rewriting it (#698 fail-loud: no laundered statuses).
    #
    # The open is awaited BEFORE the response is returned so a transport failure is typed exactly
    # as the buffered forward types it (504 slow / 502 unreachable) — never a blanket 503. Only
    # after a head is in hand does the body iterator take over; the exit stack keeps the downstream
    # stream open for its life and closes it when the client goes away.
    async def _forward_stream_verbatim(
        method: str, url: str, request: Request, *, api_key: Optional[str] = None,
    ) -> Response:
        headers, error = await _authorize(method, request, api_key=api_key)
        if error is not None:
            return error
        content = await request.body()
        params = dict(request.query_params) or None

        stack = AsyncExitStack()
        try:
            upstream = await stack.enter_async_context(
                downstream.open_stream(method, url, headers=headers, params=params, content=content)
            )
        except httpx.TimeoutException:
            await stack.aclose()
            return _upstream_fault(url, None)
        except httpx.RequestError as e:
            await stack.aclose()
            return _upstream_fault(url, e)

        log_event(
            "downstream_stream_opened",
            audience="system",
            level="debug",
            span="proxy",
            fields={"method": method, "path": url, "downstream_status": upstream.status_code},
        )

        async def body():
            async with stack:  # closes the downstream stream when the client disconnects
                async for chunk in upstream.aiter_bytes():
                    yield chunk

        up_headers = upstream.headers
        media_type = up_headers.get("content-type") or "application/json"
        relayed = {k: up_headers[k] for k in _MCP_HEADERS if k in up_headers}
        # Never let an intermediary buffer a relayed stream into uselessness.
        relayed.setdefault("Cache-Control", "no-cache")
        relayed.setdefault("X-Accel-Buffering", "no")
        return StreamingResponse(
            body(), status_code=upstream.status_code, media_type=media_type, headers=relayed
        )

    # A FORWARDED DOMAIN IS REGISTERED FROM ITS MANIFEST, and this code names none of its routes.
    # `forward` maps `<edge_prefix><path>` onto `<upstream_prefix><path>` at the domain's door; a
    # row that is not the catch-all is a route of its own — its `{name}` segments re-encoded
    # (`routing/paths.py`), relayed as server-sent events when it says `stream` — registered BEFORE the
    # prefix's `{path:path}` catch-all so it wins; the catch-all carries the path/method/query/body
    # verbatim, its tail re-encoded too. What a row admits (its scopes, a worker's delegation token,
    # the MCP's re-entry) is read from the same row by `_authorize`.
    #
    # REGISTERED ONLY WHEN THE AGENT DOMAIN IS DEPLOYED: its manifest is loaded on the same
    # condition, so in a no-agents deployment the routes and their declarations are absent together
    # and `/agent/anything` is a 404.
    def _register_forwarded(domain: str, base_url: str) -> None:
        if domain not in _assembly.forwards:
            raise routes_manifest.ManifestError(
                f"{domain} is fronted wholesale but its routes.v1.json declares no forward")
        edge, upstream = _assembly.forwards[domain]
        rows = sorted(k for k, d in _assembly.owner_of.items() if d == domain)

        def literal(method: str, path: str):
            template = f"{base_url}{upstream}{path[len(edge):]}"
            names = routes_manifest.params_of(path)
            relay = _forward_stream if (method, path) in _assembly.stream else _forward

            async def forward_literal(request: Request):
                # Held to the catch-all's rule (`routing/paths.py`): an encoded separator in the target is a
                # 400, and a `{name}` segment is filled with what the caller sent, re-encoded as ONE
                # opaque segment (a `.`/`..` value refused, as the catch-all refuses it).
                error = forwarded_target_error(request)
                if error is not None:
                    return error
                url = template
                for name in names:
                    segment, error = forwarded_param(str(request.path_params.get(name, "")), request)
                    if error is not None:
                        return error
                    url = url.replace("{" + name + "}", segment, 1)
                return await relay(method, url, request)
            app.add_api_route(path, forward_literal, methods=[method])

        for method, path in rows:
            if not path.endswith(routes_manifest.CATCH_ALL):
                literal(method, path)
        catch_all = sorted(m for m, p in rows if p.endswith(routes_manifest.CATCH_ALL))
        if catch_all:
            async def forward_tail(path: str, request: Request):
                tail, error = tail_path(path, request)
                if error is not None:
                    return error
                return await _forward(request.method, f"{base_url}{upstream}{tail}", request)
            app.add_api_route(edge + routes_manifest.CATCH_ALL, forward_tail, methods=catch_all)

    if _agent_present:
        _register_forwarded("agent", agent_api_url)
    if _crm_present:
        _register_forwarded("crm", crm_api_url)
    if _account_present:
        _register_forwarded("account", account_api_url)

    # ---- the MCP front door (#795): the streamable-HTTP transport, fronted at the edge ----
    # MCP streamable-HTTP is ONE endpoint driven by two methods with opposite lifetimes:
    #   POST /mcp — a message. Short request/response JSON → the buffered forward, verbatim.
    #   GET  /mcp — the server→client SSE stream. It sends its headers and then IDLES until the
    #               server has something to push, so it MUST be relayed, never buffered: a buffered
    #               forward waits on the next body read of a healthy-but-silent stream, hits its
    #               read timeout, and answers a gateway-manufactured 5xx the MCP service never sees
    #               (#795 — 8 × 503 on GET at the edge, 0 at the service, POST 116/116 fine).
    # The two legs are therefore declared separately: GET streams, everything else buffers.
    # ONE MCP server (§2): every bearer — a person's API key, a worker's delegation token —
    # reaches the same assembled surface, authenticated by the same `_authorize`.
    def _mcp(path: str, request: Request) -> str:
        return f"{mcp_url.rstrip('/')}{path}"

    def _mcp_key(request: Request) -> Optional[str]:
        """The caller's Vexa API key, from whichever carrier the MCP transport used.

        MCP clients send the credential as ``Authorization: Bearer <key>`` (mcp-remote, the desktop
        connectors) — that is the transport's contract, and adapting it belongs at the client
        boundary, i.e. here at the edge. ``x-api-key`` (every other Vexa client) wins when both are
        present; a raw ``Authorization: <key>`` with no scheme is the key itself (0.10 parity, and
        the same three carriers the MCP service's own parser accepts). Beyond this point the key is
        the SAME string every other forward resolves, through the SAME authorizer.
        """
        header_key = (request.headers.get("x-api-key") or "").strip()
        if header_key:
            return header_key
        auth = (request.headers.get("authorization") or "").strip()
        if not auth:
            return None
        scheme, _, token = auth.partition(" ")
        if scheme.lower() == "bearer":
            return token.strip() or None
        return auth

    # The MCP manifest declares every row `"delegation": true`: these are the routes a worker's
    # delegation token is FOR.
    @app.get("/mcp")
    async def mcp_stream(request: Request):
        return await _forward_stream_verbatim("GET", _mcp("/mcp", request), request,
                                              api_key=_mcp_key(request))

    @app.get("/mcp/{path:path}")
    async def mcp_stream_path(path: str, request: Request):
        tail, error = tail_path(path, request)
        if error is not None:
            return error
        return await _forward_stream_verbatim(
            "GET", _mcp(f"/mcp/{tail}", request), request, api_key=_mcp_key(request))

    @app.api_route("/mcp", methods=["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    async def mcp_message(request: Request):
        return await _forward(request.method, _mcp("/mcp", request), request,
                              api_key=_mcp_key(request))

    @app.api_route("/mcp/{path:path}", methods=["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    async def mcp_message_path(path: str, request: Request):
        tail, error = tail_path(path, request)
        if error is not None:
            return error
        return await _forward(
            request.method, _mcp(f"/mcp/{tail}", request), request, api_key=_mcp_key(request))

    # ---- the /ws multiplex (carve of main.websocket_multiplex, main.py:2165-2340) ----
    @app.websocket("/ws")
    async def websocket_multiplex(ws: WebSocket):
        await run_multiplex(ws, authorizer, redis, route_scopes=_route_scopes)

    # ---- a voice note's audio socket (#1783): the meetings row is its upgrade GET ----
    # A plain GET is told to upgrade (426); the socket is authorized once, at the upgrade, against
    # the same row, then relayed to meeting-api with the signed identity (forward/voice_relay.py).
    # The recorder request (the MCP tool record_voice_note): meeting-api answers with the ui_action
    # the person's Minutes tab opens the recorder on; a worker with nobody present is refused there.
    @app.post("/voice-notes/recorder")
    async def voice_note_recorder(request: Request):
        return await _forward_meeting(request)

    @app.get("/voice-notes/{native_meeting_id}/stream")
    async def voice_note_stream_without_upgrade(native_meeting_id: str, request: Request):
        return await _forward_meeting(request)   # meeting-api answers a plain GET with 426

    def _sign_voice_headers(user_data: dict) -> dict:
        if identity_key is not None:
            headers = dict(identity_token.signed_headers(identity_key, user_data))
        else:
            headers = dict(identity_token.headers_from_claims(
                identity_token.claims_from_validation(user_data)))
        headers[TRACE_HEADER] = get_trace_id() or ""
        return headers

    @app.websocket("/voice-notes/{native_meeting_id}/stream")
    async def voice_note_stream(ws: WebSocket, native_meeting_id: str):
        from vexa_gateway.forward.voice_relay import run_voice_note_relay

        dialer = voice_note_dialer
        if dialer is None:
            from vexa_gateway.adapters import WebsocketsDialer

            dialer = WebsocketsDialer()
        await run_voice_note_relay(
            ws, native_meeting_id, authorizer=authorizer, route_scopes=_route_scopes,
            sign_headers=_sign_voice_headers, dialer=dialer, upstream_base=meeting_api_url,
            rate_limiter=rate_limiter)

    # ---- the sign-in session's live view: a websocket relayed to meeting-api's (forward/vnc_relay.py) ----
    # Not a manifest row (routes.v1 declares HTTP verbs); held to the scopes of the session's own
    # GET row, authenticated as /ws is, and stamped with the identity an HTTP forward carries.
    _ticket_origins = frozenset(o.strip().rstrip("/") for o in (
        os.environ.get("VEXA_VNC_TICKET_ORIGINS", "") if vnc_ticket_origins is None else vnc_ticket_origins).split(",")
        if re.fullmatch(r"https://[a-z0-9.-]+(:[0-9]{1,5})?|http://localhost(:[0-9]{1,5})?", o.strip().rstrip("/")))

    @app.websocket("/bot-accounts/sessions/{session_id}/vnc")
    async def bot_account_session_vnc(ws: WebSocket, session_id: str):
        await run_vnc_relay(ws, session_id, authorizer=authorizer, route_scopes=_route_scopes,
                            meeting_api_url=meeting_api_url, identity_key=identity_key,
                            connect=vnc_connect, ticket_origins=_ticket_origins)

    # ---- deny by default, at BUILD time ----
    # The route table is now complete, so every route must have declared its scopes. Refusing to
    # BUILD is the point: a 403 at request time only tells whoever hits the route, and only after
    # it ships, whereas this fires in every unit test, every conformance run and the container's
    # own start-up. An under-declared gateway does not boot.
    missing = undeclared_routes(app, _route_scopes, _unscoped)
    if missing:
        raise RuntimeError(
            "gateway routes with no scope declaration: "
            + ", ".join(f"{m} {p}" for m, p in missing)
            + " — declare each in the OWNING DOMAIN's routes.v1.json (an identity-only route that "
            "needs no scope is declared there with an empty `scopes`). The edge composes the table "
            f"from the domains it fronts and owns none of it; this build fronts {sorted(_present)}."
        )

    return app
