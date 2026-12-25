"""Production adapters — the real implementations of the ``ports.py`` Protocols.

These are the wiring used when the gateway runs for real: an ``httpx.AsyncClient`` for the
admin-api token-validation hop, the meeting-api forward, and the ``/ws`` subscribe-authorization
hop; a ``redis.asyncio`` client for the ``/ws`` fan-in.

v0.12 folded the transcription-collector INTO meeting-api (one modular monolith), so both the
proxy forward AND the ``/ws/authorize-subscribe`` hop target meeting-api — there is no longer a
separate collector URL.

They are deliberately thin — the behaviour lives in the parts ``app.py`` wires; these only translate
the port calls to the concrete clients, exactly as ``services/api-gateway/main.py`` does
(``_resolve_token`` → admin-api ``/internal/validate``; the ``/ws/authorize-subscribe`` POST;
``client.request`` for the proxy; ``redis.pubsub()`` for fan-in). They carry NO test logic.

Importing this module requires ``httpx`` and ``redis`` (both pinned in ``pyproject.toml``);
the conformance harness never imports it — it injects its own in-process fakes.
"""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from typing import Optional

from vexa_gateway.admission import identity_token
from vexa_gateway.logs import TRACE_HEADER, get_trace_id
from vexa_gateway.ports import AuthUnavailable

#: The header this edge sets, to ``ACCEPTS_DELEGATION_VALUE``, on its ``/internal/validate`` hop to say
#: it reads a delegation answer (identity.v1 ``AcceptsDelegationHeader``). Identity answers a worker's
#: ``vxd_`` token only to a caller that sends it, so an edge that does not read ``delegation`` fails
#: closed instead of forwarding the worker as its person.
ACCEPTS_DELEGATION_HEADER = "x-vexa-internal-accepts-delegation"
ACCEPTS_DELEGATION_VALUE = "1"


class HttpxDownstreamClient:
    """``DownstreamClient`` over ``httpx.AsyncClient``\\ s — forwards to meeting-api /
    admin-api / mcp and returns the response (status + content + headers) verbatim.

    TWO clients, because the two legs have opposite notions of "healthy":

      * ``client``        — the BUFFERED request/response leg. A bounded read timeout is correct
        here: a control-plane call that stops speaking is a fault.
      * ``stream_client`` — the STREAMING leg (SSE). ``read=None``: a stream that is silent is a
        stream with nothing to push, not a fault. Forcing the buffered client's bounded read
        timeout onto a relayed stream is what manufactured #795's gateway-side 503s, and it also
        parked each held-open stream in the buffered pool for the whole timeout.
    """

    def __init__(self, client, stream_client=None):
        self._client = client
        self._stream_client = stream_client if stream_client is not None else client

    async def request(self, method, url, *, headers=None, params=None, content=None, timeout=None):
        import httpx

        return await self._client.request(
            method, url, headers=headers, params=params or None, content=content,
            timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
        )

    @asynccontextmanager
    async def open_stream(self, method, url, *, headers=None, params=None, content=None,
                          timeout=None):
        """Open a streaming downstream request and yield the response HEAD (status + headers)
        while the body is still arriving. The httpx stream is a context manager; it stays open
        for the life of this block so the gateway can relay each chunk as it arrives.

        ``content`` may be an async iterator (a request body relayed as it arrives). ``timeout``,
        when given, replaces the streaming leg's own for this one request (the bundle hop's)."""
        extra = {"timeout": timeout} if timeout is not None else {}
        async with self._stream_client.stream(
            method, url, headers=headers, params=params or None, content=content, **extra
        ) as resp:
            yield resp

    async def stream(self, method, url, *, headers=None, params=None, content=None):
        """The byte relay over ``open_stream`` — the caller mints its own envelope (server-sent events)."""
        async with self.open_stream(
            method, url, headers=headers, params=params, content=content
        ) as resp:
            async for chunk in resp.aiter_bytes():
                yield chunk


#: Waits before each retry of a ``/internal/validate`` hop that could not CONNECT (seconds). Bounded:
#: two retries, ~2 s added, which covers admin-api restarting behind its Service.
VALIDATE_CONNECT_RETRY_BACKOFF = (0.5, 1.5)


class AdminApiAuthorizer:
    """``Authorizer`` over the admin-api + meeting-api hops.

    ``resolve`` POSTs ``/internal/validate`` to admin-api (carrying ``X-Internal-Secret`` when
    configured, the delegation declaration, and the request trace_id); ``authorize_subscribe`` POSTs
    ``/ws/authorize-subscribe`` to meeting-api (which now hosts the folded-in collector) with
    the resolved user identity.
    """

    def __init__(self, client, admin_api_url: str, meeting_api_url: str, *, identity_key=None,
                 sleep=asyncio.sleep):
        self._client = client
        self._sleep = sleep
        self._admin_api_url = admin_api_url.rstrip("/")
        self._meeting_api_url = meeting_api_url.rstrip("/")
        # gateway-identity.v1: the gateway's Ed25519 signing key, the same one every forward is signed with.
        self._identity_key = identity_key

    async def resolve(self, api_key: str) -> Optional[dict]:
        import httpx

        # This edge reads `delegation` (admission/delegation.py), so it declares it; identity answers a
        # worker's token to no caller that does not.
        headers = {TRACE_HEADER: get_trace_id() or "",
                   ACCEPTS_DELEGATION_HEADER: ACCEPTS_DELEGATION_VALUE}
        internal_secret = os.getenv("INTERNAL_API_SECRET", "")
        if internal_secret:
            headers["X-Internal-Secret"] = internal_secret
        try:
            resp = await self._post_validate(httpx, api_key, headers)
        except httpx.HTTPError as e:
            # Transport-layer failure or timeout: we did NOT reach a verdict on the key. Surfacing
            # this as an invalid key is the #495/#483 bug — raise so the app answers 503 (retry),
            # never 401. (httpx.HTTPError covers TimeoutException, ConnectError, PoolTimeout, …)
            raise AuthUnavailable(f"admin-api validate unreachable: {e!r}") from e
        if resp.status_code == 200:
            try:
                return resp.json()
            except ValueError as e:
                # A 200 with an unparseable body is not a verdict on the key either — no-verdict → 503.
                raise AuthUnavailable(f"admin-api validate returned unparseable 200 body: {e!r}") from e
        # Only a definitive CLIENT-error answer (400–499: 401/403/404/422 …) means the key is
        # genuinely invalid → None → 401. Everything else — 5xx faults, and non-answers like a 3xx
        # redirect — is NO verdict on the key → unavailable → 503, never a 401 that blames the key.
        if 400 <= resp.status_code < 500:
            return None
        raise AuthUnavailable(f"admin-api validate returned {resp.status_code}")

    async def _post_validate(self, httpx, api_key: str, headers: dict):
        """POST ``/internal/validate``, retrying ONLY a hop that never connected.

        A ``ConnectError`` / ``ConnectTimeout`` means the request never reached admin-api (it is
        restarting, or its endpoint is not ready yet), so it is safe to send again and likely to
        succeed a moment later: two retries, after ``VALIDATE_CONNECT_RETRY_BACKOFF``. Every other
        failure is raised at once — a read timeout means admin-api has the request and is slow, and
        repeating it would add load exactly when it is overloaded; a pool timeout is this edge's own
        saturation (#495)."""
        for wait in (*VALIDATE_CONNECT_RETRY_BACKOFF, None):
            try:
                return await self._client.post(
                    f"{self._admin_api_url}/internal/validate",
                    json={"token": api_key},
                    headers=headers,
                    timeout=5.0,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if wait is None:
                    raise
                await self._sleep(wait)

    async def authorize_subscribe(self, api_key: str, meetings: list) -> dict:
        auth_headers = {"X-API-Key": api_key, TRACE_HEADER: get_trace_id() or ""}
        try:
            user_data = await self.resolve(api_key)
        except AuthUnavailable as e:
            # #495: resolve now raises on infra failure (rather than returning None). Keep the WS
            # subscribe path fail-safe — surface it as an authorization error, not an unhandled 500.
            return {"authorized": [], "errors": [f"authorization_unavailable:{e}"]}
        if user_data:
            # The same signed identity every proxied forward carries (gateway-identity.v1) — meeting-api
            # refuses an x-user-* header without it.
            if self._identity_key is not None:
                auth_headers.update(identity_token.signed_headers(self._identity_key, user_data))
            else:
                auth_headers.update(identity_token.headers_from_claims(
                    identity_token.claims_from_validation(user_data)))
        try:
            resp = await self._client.post(
                f"{self._meeting_api_url}/ws/authorize-subscribe",
                headers=auth_headers,
                json={"meetings": meetings},
            )
            if resp.status_code != 200:
                return {"authorized": [], "errors": [f"authorization_service_error:{resp.status_code}"]}
            return resp.json()
        except Exception as e:
            return {"authorized": [], "errors": [f"authorization_call_failed:{e}"]}


def load_signing_key(path: str):
    """gateway-identity.v1 — the gateway's Ed25519 signing key, or a refused boot.

    This process is the ONE holder of the private key: meeting-api and the credential
    broker hold only its public half, so they verify and cannot sign. The boot preflight refuses an
    unset path; a file that is unreadable or is not an Ed25519 private key refuses the boot here,
    naming the fault and never the key."""
    from vexa_gateway.declared_settings import ConfigError

    try:
        return identity_token.read_signing_key(path)
    except identity_token.KeyUnavailable as e:
        raise ConfigError(f"gateway refuses to boot: VEXA_GATEWAY_IDENTITY_SIGNING_KEY_FILE — {e}") from None



#: The buffered forward's deadline. THE HOPS ARE ORDERED (Vexa-ai/vexa#1783): each inner hop gives
#: up before the one that called it, so the hop that was slow is the one that says so — the MCP
#: tool call waits 35 s (vexa_mcp.register.TOOL_TIMEOUT_S), this forward 30 s, the credential
#: broker's call to a connected service 12 s.
FORWARD_TIMEOUT_S = 30.0

#: Seconds an unused connection to a service is kept. The services close one after 5 s (uvicorn's default). Kept as long
#: here, a request could go out on a connection that was just being closed, and its caller got a 502.
IDLE_CONNECTION_S = 2.0

def build_auth_and_downstream(admin_api_url: str, meeting_api_url: str, *, identity_key=None):
    """#495: build the authorizer + downstream over TWO httpx clients with SEPARATE connection
    pools, and return ``(authorizer, downstream)``. This is the load-bearing decision the whole fix
    turns on — extracted here so it is unit-testable WITHOUT redis (build_production_app needs redis;
    this does not). Reverting to a single shared client (the pre-#495 bug) means editing this one
    function, which turns ``test_build_wires_separate_pools`` RED — the genuine negative control.

    The single shared pool was the root cause: long forwards to a slow meeting-api (timeout up to
    30s) saturated the pool's 10 connections, so the ~5ms admin-api validation POST queued, timed
    out, and mass-401'd valid keys.
      • forward_client — the proxy hop; long-lived, generous timeout, larger pool.
      • auth_client    — the admin-api /internal/validate hop ONLY; short timeout, its own pool,
        so validation latency is decoupled from downstream load and can never be starved by it.
      • stream_client  — the SSE relay leg (#795); connect/write/pool stay bounded, ``read=None``
        because a silent stream is a healthy stream. Its own pool, so streams held open for hours
        never consume a buffered-forward slot.

    An idle connection is dropped after ``IDLE_CONNECTION_S``, before the service behind it closes it.
    """
    import httpx

    forward_client = httpx.AsyncClient(
        timeout=FORWARD_TIMEOUT_S,
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=IDLE_CONNECTION_S),
    )
    auth_client = httpx.AsyncClient(
        timeout=5.0,
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=20, keepalive_expiry=IDLE_CONNECTION_S),
    )
    stream_client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=None, write=10.0, pool=10.0),
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=IDLE_CONNECTION_S),
    )
    authorizer = AdminApiAuthorizer(auth_client, admin_api_url, meeting_api_url, identity_key=identity_key)
    downstream = HttpxDownstreamClient(forward_client, stream_client=stream_client)
    return authorizer, downstream


def build_production_app(
    *,
    admin_api_url: Optional[str] = None,
    meeting_api_url: Optional[str] = None,
    redis_url: Optional[str] = None,
):
    """Construct the gateway with real httpx + redis adapters from env (the prod entrypoint).

    Lazy-imports ``httpx`` and ``redis`` so the package can be imported (and unit-tested with
    fakes) without those runtime deps installed in the test venv.

    Since v0.12 there is ONE downstream control plane — meeting-api (it hosts the folded-in
    collector). Both the proxy forward and the ``/ws/authorize-subscribe`` hop target it.
    """
    import redis.asyncio as aioredis

    from vexa_gateway.app import create_app
    from vexa_gateway.declared_settings import preflight

    # #526: refuse to boot a misconfigured deploy — a missing INTERNAL_API_SECRET makes admin-api
    # reject every /internal/validate hop (503 on every API-key check), the 2026-04-23 shape. Fail
    # loud at boot with one message naming the missing key, instead of coming up green and 503ing.
    preflight()
    from vexa_gateway.admission.removed_forms import warn_removed_keys_at_boot

    warn_removed_keys_at_boot()  # a configuration key this release does not read is named at boot

    admin_api_url = admin_api_url or os.getenv("ADMIN_API_URL", "http://admin-api:8001")
    meeting_api_url = meeting_api_url or os.getenv("MEETING_API_URL", "http://meeting-api:8080")
    # The optional hosted account door: fronted under /account/* only where the webapp is named.
    account_api_url = os.getenv("ACCOUNT_API_URL", "")
    # #795: the MCP service, fronted at the gateway edge under /mcp (streamable-HTTP transport).
    mcp_url = os.getenv("MCP_URL", "http://mcp:8010")
    redis_url = redis_url or os.getenv("REDIS_URL", "redis://redis:6379/0")

    # gateway-identity.v1: this process is the ONE holder of the Ed25519 signing key (see load_signing_key).
    identity_key = load_signing_key(os.getenv("VEXA_GATEWAY_IDENTITY_SIGNING_KEY_FILE", ""))

    # #495: authorizer + downstream over SEPARATE httpx pools (see build_auth_and_downstream).
    authorizer, downstream = build_auth_and_downstream(admin_api_url, meeting_api_url,
                                                       identity_key=identity_key)
    redis_client = aioredis.from_url(
        redis_url, encoding="utf-8", decode_responses=True,
        socket_timeout=10, socket_connect_timeout=5, socket_keepalive=True,
        health_check_interval=30, retry_on_timeout=True,
    )

    from vexa_gateway.routing.maintenance import RedisMaintenanceStore, apply_maintenance_header
    from vexa_gateway.admission.ratelimit import rate_limiter_from_env

    app = create_app(
        authorizer,
        downstream,
        redis_client,
        meeting_api_url=meeting_api_url,
        account_api_url=account_api_url,  # the hosted account door (meetings/gateway/account/routes.v1.json)
        admin_api_url=admin_api_url,  # /user/webhook self-serve proxies to identity (admin-api)
        mcp_url=mcp_url,              # #795: the MCP streamable-HTTP front door under /mcp
        # gateway-identity.v1: the resolved identity is signed onto every forward with the key loaded
        # above, so this is never None in production.
        identity_key=identity_key,
        rate_limiter=rate_limiter_from_env(),  # per-user DoS guard (generous defaults; env-tunable)
        # #1964: /status reads the operator's maintenance record through the same redis.
        maintenance_store=RedisMaintenanceStore(redis_client),
    )

    # --- fastapi-guard: per-IP rate limiting, IP allow/deny + auto-ban (admission/address_guard.py) ---
    # Prod-only wiring; create_app stays pure so the conformance harness drives it directly
    # and observes zero change. Complementary to the per-user limiter above (per-key catches
    # one-token-many-IPs; guard's per-IP catches many-tokens-from-one-IP + auto-bans).
    from vexa_gateway.admission.address_guard import apply_guard

    apply_guard(app)
    # #1964: X-Vexa-Maintenance on EVERY reply while a record is active — installed after the
    # guard so it is the outermost layer and the guard's own 429/403 carry it too.
    apply_maintenance_header(app)
    return app


class UpstreamHandshakeFailed(ConnectionError):
    """The upstream did not complete the socket upgrade; ``status`` is the HTTP status it answered, if any."""

    def __init__(self, reason: str, status: Optional[int]) -> None:
        super().__init__(reason if status is None else f"{reason} {status}")
        self.status = status


class WebsocketsDialer:
    """The voice-note relay's upstream dial (voice_relay.SocketDialer) over the ``websockets``
    client. Imported lazily: only the image carries it (production dependency group)."""

    def __init__(self, *, open_timeout: float = 10.0, max_size: int = 256 * 1024) -> None:
        self._open_timeout = open_timeout
        self._max_size = max_size

    def connect(self, url, headers):
        import contextlib

        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed, InvalidHandshake

        from vexa_gateway.forward.voice_relay import UpstreamClosed

        open_timeout, max_size = self._open_timeout, self._max_size

        class _Socket:
            def __init__(self, conn) -> None:
                self._c = conn

            async def send(self, data) -> None:
                try:
                    await self._c.send(data)
                except ConnectionClosed as e:
                    raise UpstreamClosed(e.rcvd.code if e.rcvd else None) from e

            async def recv(self):
                try:
                    return await self._c.recv()
                except ConnectionClosed as e:
                    raise UpstreamClosed(e.rcvd.code if e.rcvd else None) from e

            async def close(self, code: int = 1000) -> None:
                await self._c.close(code=code)

        @contextlib.asynccontextmanager
        async def _cm():
            try:
                conn = await connect(url, additional_headers=dict(headers), open_timeout=open_timeout,
                                     max_size=max_size, ping_interval=20)
            except InvalidHandshake as e:
                # The upstream answered the upgrade with an HTTP status, or with no readable handshake: to the
                # relays that is an upstream they cannot reach, the same as a refused connection. The status
                # goes with it, so the log tells a refusal from an upstream that is down.
                status = getattr(getattr(e, "response", None), "status_code", None)
                raise UpstreamHandshakeFailed(type(e).__name__, status) from None
            try:
                yield _Socket(conn)
            finally:
                await conn.close()

        return _cm()


# ── ASGI entrypoint ─────────────────────────────────────────────────────────────────────
# ``uvicorn vexa_gateway.adapters:app`` (the compose CMD) resolves this. Exposed LAZILY via PEP 562 so
# merely importing this module never constructs the production app (which needs httpx + redis — the
# latter is NOT in the offline gate venv). uvicorn touches ``adapters.app`` at startup → the app is
# built then, with the real adapters, from env (ADMIN_API_URL / MEETING_API_URL / REDIS_URL).
def __getattr__(name: str):
    if name == "app":
        return build_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
