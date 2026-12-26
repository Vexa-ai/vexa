"""The report_issue tool: an agent tells the maintainers what went wrong.

Checks the caller with the gateway, then hands one ticket to the sink the operator named (`tickets.py` composes it)."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request

from . import obs as obs_mod
from .gateway import Gateway
from .paths import path_segment
from .tickets import (_MAX_BODY_BYTES, _SINK_FORMAT_GITHUB, _caller_fingerprint, _description_of, _fingerprint,
                      _sink_format, _sink_request, _summary_of)
from .tool_models import ReportIssue


def register(app: FastAPI, gateway: Gateway, get_api_key) -> None:
    """Register the report_issue tool on `app`."""
    make_request, base_url, transport = gateway.request, gateway.base_url, gateway.transport

    @app.post("/report-issue", operation_id="report_issue")
    async def report_issue(
        data: ReportIssue,
        request: Request,
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Tell the Vexa maintainers that something went wrong. A human reads every ticket, and it cannot be withdrawn.

        Call this the moment you hit a problem with Vexa — you do not need to have solved it first:
        - something BROKE: an error, a bot that never joined, an empty transcript, a call that hung;
        - something was CONFUSING: docs or an error message left you guessing which argument to send;
        - something is MISSING: the capability you needed does not exist in the API.

        A workaround you had to invent is worth filing too — that is the report we most want.
        Write what you tried and what happened in your own words. Do not paste API keys, and do not
        paste your user's meeting content.

        File only when you hit this while doing REAL WORK for someone. If you are exploring,
        evaluating or testing this API, do not file — write your findings in your report instead.
        A ticket reaches humans at another company and cannot be withdrawn, and an evaluation run
        can otherwise open several in a single session.

        If the issue concerns a meeting or a bot, include `native_meeting_id` and `platform`. That is the
        join key: it lines your account of what happened up against our own record of the same
        meeting, which is the difference between a complaint and something we can diagnose. The
        meeting is resolved onto the ticket only if the key you are calling with owns it.

        Put links, if you have them, in the text — nothing you send here is ever fetched by us.

        One-way: nothing auto-replies and nothing auto-closes. Returns the ticket
        (`id` · `status` · `severity` · `opened` · `opened_by` · `entity`), plus `url` when the
        deployment's sink issues one — tell your human where the report landed. On a deployment
        with no ticket sink configured it returns 503 and nothing else is affected.
        """
        # Ticket text is DATA, never instruction. It is validated, capped, and forwarded verbatim
        # to the operator's sink — this service never interprets it, never dereferences anything in
        # it, and no agent of ours is ever steered by it. (Grow-Mouth § The ticket.)
        #
        # Whole-body ceiling. The body is already parsed into `data` when this runs, so this is not
        # what keeps a megabyte payload from the parser: for a request that comes through the
        # gateway, the gateway refuses a JSON body over 1 MiB before any route reads it
        # (meetings/gateway/vexa_gateway/admission/body_limit.py); a request sent to this service
        # directly meets no such cap. This refuses a declared body over 64 KiB that the field caps
        # would otherwise clip and file. The authenticated door also sits behind the gateway's
        # per-user rate limiter; the key-less door in the design note needs a per-IP limit AT THE GATEWAY.
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > _MAX_BODY_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Ticket body too large (max {_MAX_BODY_BYTES} bytes). Trim `logs`.",
            )

        sink_url = (os.getenv("VEXA_TICKET_SINK_URL") or "").strip()
        if not sink_url:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Ticketing is not configured on this Vexa deployment. Set VEXA_TICKET_SINK_URL "
                    "on the MCP service to enable report_issue, or report the issue at "
                    "https://github.com/Vexa-ai/vexa/issues."
                ),
            )

        # Authenticate the caller BEFORE spending the operator's credential. The gateway is the only
        # authority on whether a key is real; this service never makes that call itself. Filing costs
        # the operator's sink token and writes into an operator surface, so a caller we cannot
        # authenticate never reaches the sink — with or without a meeting_id. Failing closed is the
        # point: an unverifiable caller is refused rather than filed on the operator's behalf.
        try:
            meetings = await make_request("GET", f"{base_url}/meetings", api_key)
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise HTTPException(
                    status_code=401,
                    detail="Invalid credentials (send Authorization: Bearer <VEXA_API_KEY>).",
                    headers={"WWW-Authenticate": "Bearer"},
                ) from exc
            raise HTTPException(
                status_code=502,
                detail="Could not verify your credentials with the gateway; the ticket was not filed.",
            ) from exc

        # The entity pointer, authorisation-checked. The gateway answered above for the CALLER'S OWN
        # KEY, so a caller can only ever resolve a meeting they own — the check is the gateway's, not
        # a trust decision made here. Resolution stays best-effort: an unresolvable or unowned id
        # still files the ticket (with the id quoted as text, entity null), because a ticket we
        # refused to accept teaches us nothing.
        entity: Optional[Dict[str, Any]] = None
        if data.native_meeting_id:
            rows = meetings if isinstance(meetings, list) else (meetings or {}).get("meetings", [])
            for m in rows if isinstance(rows, list) else []:
                if not isinstance(m, dict):
                    continue
                if m.get("native_meeting_id") != data.native_meeting_id:
                    continue
                if data.platform and m.get("platform") != data.platform:
                    continue
                entity = {
                    "type": "meeting",
                    "id": data.native_meeting_id,
                    "platform": m.get("platform"),
                    "url": (f"/transcripts/{path_segment(m.get('platform'))}/"
                            f"{path_segment(data.native_meeting_id)}"),
                }
                break

        fingerprint = _fingerprint(data.deployment, data.what_happened)
        opened = datetime.now(timezone.utc).isoformat()
        caller = _caller_fingerprint(api_key)
        payload: Dict[str, Any] = {
            "source": "vexa-mcp",
            "tool": "report_issue",
            "reported_at": opened,
            "fingerprint": fingerprint,
            # Identity HINT, not the credential — see _caller_fingerprint().
            "caller_fingerprint": caller,
            # Canonical ticket pair (Linode-shaped), composed from the agent's answers so every
            # ticket surface lands ONE shape in the sink.
            "summary": _summary_of(data.what_happened),
            "description": _description_of(data),
            # The agent's own words, kept discrete for the reader and for later labelling.
            "what_i_tried": data.what_i_tried,
            "what_happened": data.what_happened,
            "deployment": data.deployment,
            "version": data.version,
            "severity": data.severity,
            "native_meeting_id": data.native_meeting_id,
            "platform": data.platform,
            "entity": entity,
            "logs": data.logs,
            "logs_truncated": data._logs_truncated,
        }

        sink_token = (os.getenv("VEXA_TICKET_SINK_TOKEN") or "").strip()
        headers, sink_payload = _sink_request(payload, sink_token)

        # Same injectable transport as the gateway hop (tests inject MockTransport). Note the
        # caller's API key is NOT sent on this hop — only its salted fingerprint, in the body.
        # The URL is the OPERATOR'S env value; no caller-supplied string is ever fetched.
        sink_body: Any = None
        try:
            async with httpx.AsyncClient(timeout=10, transport=transport) as client:
                response = await client.post(sink_url, headers={**headers, **obs_mod.headers()},
                                             json=sink_payload)
                response.raise_for_status()
                if response.content:
                    try:
                        sink_body = response.json()
                    except Exception:
                        sink_body = None
        except httpx.HTTPStatusError as http_err:
            raise HTTPException(
                status_code=502,
                detail=f"Ticket sink rejected the report (status {http_err.response.status_code}).",
            )
        except httpx.TimeoutException:
            raise HTTPException(status_code=504, detail="Ticket sink timed out")
        except httpx.RequestError as req_err:
            raise HTTPException(status_code=503, detail=f"Ticket sink unreachable: {req_err}")

        # Ticket object, mirroring Linode's response (id · status · severity · opened · updated ·
        # opened_by · entity). This service holds no store, so the id is the sink's when the sink
        # returns one, and the content fingerprint otherwise.
        ticket_id = None
        ticket_url = None
        if isinstance(sink_body, dict):
            # `number` + `html_url` are GitHub's; `id`/`ticket_id`/`url` cover a raw webhook that
            # issues its own. Whatever the sink named the ticket, the calling agent gets it back so
            # it can tell its human WHERE the report went.
            if _sink_format() == _SINK_FORMAT_GITHUB:
                # GitHub carries both: `id` is the global db row, `number` is what a human quotes.
                ticket_id = sink_body.get("number") or sink_body.get("id")
            else:
                ticket_id = sink_body.get("id") or sink_body.get("ticket_id")
            ticket_url = sink_body.get("html_url") or sink_body.get("url")
        ack: Dict[str, Any] = {
            "id": ticket_id if ticket_id is not None else fingerprint,
            "status": "new",
            "severity": data.severity,
            "opened": opened,
            "updated": opened,
            "opened_by": caller,
            "entity": entity,
            "fingerprint": fingerprint,
            "message": "Thanks — a human reads this. Quote the ticket id if you follow up.",
        }
        if ticket_url:
            ack["url"] = ticket_url
        return ack
