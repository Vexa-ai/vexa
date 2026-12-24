"""``create_app(gateway_url, ...) -> FastAPI`` — the Vexa MCP service.

Port of 0.10.6 ``services/mcp/main.py`` reduced to the tools whose REST routes EXIST on
the v0.12 public API (the gateway — ``meetings/gateway/src/gateway/app.py``).
Every tool is a thin FastAPI route; ``FastApiMCP`` derives the MCP tool surface from them
and mounts the streamable-HTTP MCP transport at ``/mcp``. The mount uses an ASGI
passthrough so a sessioned ``GET /mcp`` can start its SSE response immediately
(#921) — fastapi-mcp's buffered adapter never completes for an open EventSource.

Auth: the caller's credential (``Authorization: Bearer <key>`` / raw ``Authorization`` /
``X-API-Key``) is treated as the Vexa API key and forwarded to the gateway as ``X-API-Key``
— the gateway (not this service) resolves it to a user and enforces scopes. Stateless:
no DB, no redis, never reaches past the gateway.

The gateway transport is injectable (``transport=httpx.MockTransport`` in the tests) so the
conformance tests drive the SHIPPED app in-process with a fake gateway — the repo's test idiom.
"""
from __future__ import annotations

import os
import re
from typing import Dict, Optional

import httpx
import mcp.types as mcp_types
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi_mcp import FastApiMCP

from . import bind as bind_mod
from . import builtin_tools
from . import discover as discover_mod
from . import features as features_mod
from . import notices as notices_mod
from . import obs as obs_mod
from . import reentry as reentry_mod
from . import register as register_mod
from . import report_issue
from .gateway import Gateway
from .prompts import PROMPTS, get_prompt_result
from .streamable_http import install_streaming_http_transport
from .tool_errors import install_structured_tool_errors

_DEFAULT_GATEWAY_URL = "http://gateway:8000"

# Standard bearer-token auth parsing. We treat the token value as the Vexa API key.
bearer_scheme = HTTPBearer(auto_error=False)


async def get_api_key(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> str:
    """Extract the API key from standard HTTP auth (0.10.6-compatible).

    Preferred: ``Authorization: Bearer <token>``. Back-compat: raw ``Authorization``
    or ``X-API-Key``. The token is forwarded to the gateway as ``X-API-Key``.
    """
    token: Optional[str] = None

    if creds and (creds.credentials or "").strip():
        token = creds.credentials.strip()
    elif authorization and authorization.strip():
        if authorization.lower().startswith("bearer "):
            token = authorization.split(" ", 1)[1].strip()
        else:
            token = authorization.strip()
    elif x_api_key and x_api_key.strip():
        token = x_api_key.strip()

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Missing credentials (send Authorization: Bearer <VEXA_API_KEY>).",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


async def reject_unknown_arguments(request: Request) -> None:
    """Refuse query parameters the route does not declare.

    FastAPI ignores extras, so `get_meeting_transcript(limit=2)` — before `limit` existed — returned
    200 with the argument silently dropped. For an agent that is the worst failure mode available:
    a typo'd or hallucinated parameter looks like it worked, and the wrong answer is indistinguishable
    from the right one. Named near-misses are called out, because the commonest cause is a caller
    reaching for another tool's parameter name.
    """
    route = request.scope.get("route")
    if route is None or not getattr(route, "dependant", None):
        return
    known = {p.alias or p.name for p in route.dependant.query_params}
    unknown = sorted(set(request.query_params.keys()) - known)
    if not unknown:
        return
    # Substring matching alone misses the commonest real case — a caller reaching for another
    # tool's parameter name and getting the word order wrong (`meeting_id_native`). difflib
    # catches transpositions and typos that `in` does not.
    import difflib

    hints = []
    for got in unknown:
        near = difflib.get_close_matches(got, sorted(known), n=1, cutoff=0.5)
        if not near:
            near = [k for k in sorted(known) if k != got and (got in k or k in got)][:1]
        if near:
            hints.append(f"`{got}` — did you mean `{near[0]}`?")
    tool = getattr(route, "operation_id", None) or getattr(route, "name", "this tool")
    detail = {
        "tool": tool,
        "message": f"{tool}: unknown argument(s) {unknown}. This tool accepts {sorted(known)}.",
        "unknown": unknown,
        "accepted": sorted(known),
    }
    if hints:
        detail["hint"] = "; ".join(hints)
        detail["message"] = f"{tool}: unknown argument(s) — {detail['hint']}"
    raise HTTPException(status_code=422, detail=detail)


# What a client is told the moment it connects. Per-tool descriptions cannot carry orientation —
# this is the map: what Vexa is, and the one sequence that matters.
VEXA_INSTRUCTIONS = """\
Start every session with whats_waiting: it is the queue of what your person's Vexa needs right now, \
and for a new person it holds their first step. Follow what it says before anything else.

Vexa puts a transcription bot into a live meeting (Google Meet, Microsoft Teams, Zoom, Jitsi, Nextcloud Talk, Yandex Telemost) and \
gives you the transcript while the meeting is still running.

The canonical flow:
  1. parse_meeting_link(meeting_url)  → platform + native_meeting_id (pure; no side effects)
  2. request_meeting_bot(meeting_url) → sends the bot. A human in the meeting must ADMIT it, so
     expect a delay between `requested` and `active`.
  3. get_meeting_transcript(platform, native_meeting_id) → segments, WHILE the meeting runs.
     Poll it to follow a live meeting; pass `since_index` to get only what is new since your last
     call instead of re-reading the whole transcript. Answers come in pages (`limit`, default 200;
     `until_index` caps the range): while `has_more` is true, call again with since_index=next_index.
  4. stop_bot(platform, native_meeting_id) when you are done.

Identity: every tool returns `platform` + `native_meeting_id`, and every tool accepts those same \
two names. Feed one tool's output straight into the next.

Signed-in bots: a meeting that admits only signed-in users needs a bot account. \
bot_accounts_list shows the saved ones; pass a usable `id` as request_meeting_bot's `bot_account`. \
To add or repair one, the PERSON signs in themselves in a live browser: on the dashboard's "Bot accounts" \
page, or through browser_session_open where your client shows that browser; never ask for or type a password.

Make the data yours: annotate_meeting attaches a title and arbitrary metadata — a CRM id, a \
ticket, tags, your own summary — to a meeting, DURING it or after it ended. Anything you put \
there you can find again with list_meetings(metadata_filter={...}), searched in the database \
rather than on one page. If you learn something durable about a meeting, write it back; that is \
what lets the next agent (or the next you) pick it up.

The bot is a PARTICIPANT, not just a recorder: get_meeting_chat reads the in-call chat, and \
speak_in_meeting says something out loud to everyone present. Speaking is irreversible and \
visible to real people — do it only when the person you work for asked you to say that thing, \
never to test and never on your own initiative.

A bot that is `requested` or `active` means the person is in that meeting now: say so first, and call \
again before you rely on what you read earlier. If no tool does what they ask, Vexa cannot do it yet: \
say that plainly, offer the nearest thing a tool does, and file the gap with report_issue.

A meeting with status `active` and zero segments usually means the bot has not been admitted yet, \
or nobody has spoken — it does not mean transcription is broken.
"""


def create_app(
    gateway_url: Optional[str] = None,
    *,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    assembly_env: Optional[dict] = None,
    assembly_transport: Optional[httpx.BaseTransport] = None,
    features_env: Optional[dict] = None,
    visibility_env: Optional[dict] = None,
) -> FastAPI:
    """Build the MCP service app.

    ``gateway_url`` — the PUBLIC API base (env ``GATEWAY_URL``, compose ``http://gateway:8000``).
    ``transport``   — optional httpx transport override; the tests inject ``httpx.MockTransport``
                      so the shipped forwarding path runs with no network.
    ``assembly_env`` / ``assembly_transport`` — the same seam for the DISCOVERY hop: which domains
                      this deployment carries, and how their manifests are fetched. `VEXA_MCP_ASSEMBLY_OFF`
                      skips assembly entirely, which is what the built-in surface tests want.
    ``features_env`` — where ``VEXA_FEATURES`` is read (default: the process environment). It decides
                      which unproven features' tools this edge registers (``features.py``).
    ``visibility_env`` — where ``VEXA_MCP_TOOLS_*`` are read (default: the process environment): which
                      tools each caller is shown and may call (``visibility.py``).
    """
    # REFUSE TO BOOT MISCONFIGURED (ADR-0026), the same first move every other adopted service
    # makes. This service shipped with eleven env keys, no declaration and no preflight — the one
    # service whose whole job is to be the product's front door was the one nothing checked.
    from .config_preflight import preflight
    preflight()

    base_url = (gateway_url or os.getenv("GATEWAY_URL") or _DEFAULT_GATEWAY_URL).rstrip("/")

    _vexa_env = os.getenv("VEXA_ENV", "development")
    _public_docs = _vexa_env != "production"
    app = FastAPI(
        title="Vexa MCP Service",
        # Applied to every route at once rather than injected per-signature: a tool that silently
        # ignores an argument it does not know is the worst reply available to an agent, so this
        # must hold for ALL of them, including any added later. The /mcp transport is an ASGI
        # mount rather than a route, so it is unaffected.
        dependencies=[Depends(reject_unknown_arguments)],
        docs_url="/docs" if _public_docs else None,
        redoc_url="/redoc" if _public_docs else None,
        openapi_url="/openapi.json" if _public_docs else None,
    )

    # Every hop here goes to the GATEWAY, so it carries the identity the gateway signed onto the
    # request being served (`reentry.py`) — what lets the gateway admit a worker's tool call.
    app.add_middleware(reentry_mod.ReentryMiddleware)
    # And the trace the gateway put on it (`obs.py`, logevent.v1): bound, echoed, handed back on
    # every hop. Pure ASGI, like the one above — `/mcp` streams, and nothing here may buffer it.
    app.add_middleware(obs_mod.TraceMiddleware)

    # --- liveness probe (compose healthcheck) — no auth, no downstream call.
    @app.get("/health", include_in_schema=False)
    async def health():
        """Liveness, plus the CONFIGURED/NOT_CONFIGURED state of each named capability (ADR-0026).

        A green health check on a service whose ticket sink is unset, or whose assembly reached no
        domain, is a green light on a product that quietly does less than the operator thinks. The
        tri-state is computed from the declaration, so it cannot drift from what the keys mean."""
        body = {"status": "ok", "service": "mcp"}
        try:
            from .config_preflight import capability_states
            body["capabilities"] = capability_states()
        except Exception:  # noqa: BLE001 — health must answer even if the declaration is unreadable
            pass
        return body

    # --- validation errors an agent can act on.
    # The stock message is "Input validation error: 'meeting_id' is a required property": it names
    # neither the tool nor what was actually sent, so a caller that guessed a near-miss parameter
    # name has no way to self-correct except by re-reading the schema. Name the tool, echo the
    # parameters received, and point at the near-miss.
    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        tool = "unknown_tool"
        route = request.scope.get("route")
        if route is not None:
            tool = getattr(route, "operation_id", None) or getattr(route, "name", None) or tool

        received = sorted(set(request.query_params.keys()))
        missing = [
            str(err["loc"][-1]) for err in exc.errors()
            if err.get("type") == "missing" and err.get("loc")
        ]
        hints = []
        for want in missing:
            near = [
                got for got in received
                if got != want and (got in want or want in got or got.endswith(want) or want.endswith(got))
            ]
            if near:
                hints.append(f"you sent `{near[0]}` — this tool expects `{want}`")
        detail = {
            "tool": tool,
            "message": f"{tool}: invalid arguments.",
            "missing": missing,
            "received": received or ["(none)"],
            "errors": exc.errors(),
        }
        if hints:
            detail["hint"] = "; ".join(hints)
            detail["message"] = f"{tool}: invalid arguments — {detail['hint']}."
        return JSONResponse(status_code=422, content=jsonable_encoder({"detail": detail}))

    gateway = Gateway(base_url, transport)
    builtin_tools.register(app, gateway, get_api_key)
    report_issue.register(app, gateway, get_api_key)

    # ---------------------------
    # ASSEMBLY — the tools the DEPLOYED domains declare
    # ---------------------------
    # The built-in tools are this edge's own. Everything else it serves belongs to a domain:
    # meetings owns the bots and transcripts, identity owns the person, flows owns the reaction
    # engine, agent owns the desks. Each publishes a manifest at `/.well-known/mcp-tools.json`, this
    # asks the ones the deployment names, and every tool becomes a route here with
    # `operation_id=<name>` — the SAME mechanism the built-in ones use, so an assembled tool and a
    # built-in one are indistinguishable to a client.
    #
    # BEFORE `FastApiMCP(app, ...)`, necessarily: the MCP surface is derived from this app's
    # OpenAPI, so a route added afterwards would be a tool nobody can see.
    #
    # AND IT FAILS THE BOOT. Every rule in `manifest.py` is a failure that is otherwise silent — a
    # domain's tools quietly missing, one name claimed twice, a manifest naming a route its service
    # does not serve. A server that started anyway would answer `tools/list` with a lie.
    #
    # A CONFIGURED DOMAIN THAT NEVER ANSWERS IS ONE OF THOSE, and it did NOT fail the boot until
    # now: `discover` swallowed every exception, so a refusing port cost a whole domain its tools
    # permanently and quietly. It refuses by name instead — after waiting the domain out, because a
    # cold `compose up` starts everything at once and the first refused connection is a race, not a
    # fault. That wait is why this call can take a few seconds on a cold start; see `discover`.
    # SWITCHED-OFF FEATURES (`features.py`, VEXA_FEATURES): their tools are not registered, so
    # `tools/list` does not name them. Before assembly and before `FastApiMCP`, like everything
    # that decides the surface. A release install leaves both off.
    _features_env = features_env if features_env is not None else os.environ
    _bot_accounts_on = features_mod.switched_on(features_mod.BROWSER_BOTS, _features_env)
    if not _bot_accounts_on:
        app.router.routes[:] = [r for r in app.router.routes
                                if getattr(r, "operation_id", None) not in features_mod.BOT_ACCOUNT_TOOLS]

    app.state.assembly = None
    app.state.late_domains = None
    _pending: Dict[str, str] = {}
    _bases: Dict[str, str] = {}
    _assembly_env = assembly_env if assembly_env is not None else os.environ
    if not _assembly_env.get("VEXA_MCP_ASSEMBLY_OFF"):
        with httpx.Client(transport=assembly_transport) as _boot:
            # An OPTIONAL domain (flows, agent, crm) that is down now is PENDING, not fatal: the
            # meeting tools are served and its tools join when it answers (`late.py`).
            _assembly, _openapi, _bases = discover_mod.discover(_boot, env=_assembly_env,
                                                                pending=_pending)
        features_mod.drop_switched_off_domains(_assembly, _features_env)
        _bound = bind_mod.verify(_assembly, _openapi)
        register_mod.register(app, _bound, _bases, transport=transport, env=_assembly_env, gateway_url=base_url)
        app.state.assembly = _assembly

    # ---------------------------
    # MCP mount + prompts
    # ---------------------------
    # `x-vexa-identity` rides into each tool call so the call back into the gateway can carry it
    # (`reentry.py`); it is not an argument and no tool reads it.
    mcp = FastApiMCP(app, headers=["authorization", "x-api-key", reentry_mod.INBOUND_HEADER,
                                   obs_mod.TRACE_HEADER])
    # Orientation at connect time. FastApiMCP has no `instructions` kwarg, but the lowlevel
    # Server it wraps carries the field the spec defines — a client that connects should not have
    # to infer what Vexa is from nine tool descriptions.
    mcp.server.instructions = VEXA_INSTRUCTIONS if _bot_accounts_on else re.sub(
        r"Signed-in bots:.*?\n\n", "", VEXA_INSTRUCTIONS, count=1, flags=re.S)

    @mcp.server.list_prompts()
    async def _list_prompts() -> mcp_types.ListPromptsResult:
        return mcp_types.ListPromptsResult(prompts=list(PROMPTS.values()))

    @mcp.server.get_prompt()
    async def _get_prompt(name: str, arguments: Optional[Dict[str, str]] = None) -> mcp_types.GetPromptResult:
        return get_prompt_result(name, arguments)

    # Close every tool's argument schema. Without `additionalProperties: false` an unknown
    # argument is not rejected — fastapi-mcp silently DROPS it before the HTTP call, so the
    # server-side guard never sees it and the tool answers 200 as if the argument had been
    # honoured. A hallucinated or typo'd parameter then looks like it worked, and the wrong
    # answer is indistinguishable from the right one. Closing the schema moves the refusal to
    # where the argument actually is: the MCP validation layer.
    for _tool in mcp.tools:
        schema = getattr(_tool, "inputSchema", None)
        if isinstance(schema, dict) and schema.get("type") == "object":
            schema.setdefault("additionalProperties", False)

    from .annotations import annotate
    annotate(mcp.tools)

    # WHICH TOOLS EACH CALLER IS SHOWN AND MAY CALL (`visibility.py`, VEXA_MCP_TOOLS_*). Innermost on
    # the call path, so a refused call is answered, and then rendered by every wrapper below, exactly
    # as a call to a tool that does not exist. Unset: nothing is filtered.
    from . import visibility as visibility_mod
    # D3: a shared caller (a room's or a shared chat's delegation) is shown only the tools whose
    # domain manifest says `shared: allow`; read off the live assembly, so a late domain's join too.
    def _shared_tools():
        asm = getattr(app.state, "assembly", None)
        return [t.name for t in (getattr(asm, "tools", None) or []) if getattr(t, "shared", "") == "allow"]
    visibility_mod.install(mcp, visibility_env, shared_source=_shared_tools)

    # A stringified array/object argument is read as the value it spells, BEFORE the library's
    # schema check refuses it with a message the agent cannot act on (`arguments.py`).
    from .arguments import install as install_argument_decoding
    install_argument_decoding(mcp)
    mcp.mount_http()
    # fastapi-mcp 0.4 buffers the ASGI response; a sessioned GET is an open SSE
    # stream and never completes that buffer — install a passthrough (#921).
    install_streaming_http_transport(mcp)
    # An upstream refusal reaches the agent as ONE string; fastapi-mcp writes it as prose with a JSON
    # document inside. Render it structurally instead — the actionable words first, the body once.
    install_structured_tool_errors(mcp)
    # STANDING NOTICES ride out on the meeting tools' results (`notices.py`) — the ones that
    # answered and the ones that were REFUSED (#1549). An agent reads what it asked for; a fact that
    # stays true between calls has to travel on that, or it travels on a tool somebody has to
    # remember to call — and a refusal is the result it most has to act on. Never an error, never a
    # new tool: when the deployment names no flows domain, or it does not answer inside two seconds,
    # the result is the result and the refusal is the refusal.
    notices_mod.install(mcp, transport=transport, env=_assembly_env)
    # AN OPTIONAL DOMAIN THAT WAS DOWN AT BOOT is asked again in the background (`late.py`).
    if _pending:
        from . import late as late_mod

        app.state.late_domains = late_mod.LateDomains(
            app, mcp, pending=_pending, bases=_bases, env=_assembly_env, features_env=_features_env,
            client=lambda: httpx.Client(transport=assembly_transport), transport=transport,
            gateway_url=base_url)
        app.state.late_domains.start()
    # OUTERMOST: one `tool_called` line per call, under the trace id the call carries — and the
    # notices hop above then runs under it too (`obs.install`).
    obs_mod.install(mcp)
    app.state.mcp = mcp
    return app
