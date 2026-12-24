"""The bot's callback as an app of its own: the record in memory, and no database, Redis or delivery behind it.

For trying the state machine over HTTP. It keeps no meeting, so nothing here is persisted or closed.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.bots.lifecycle.callbacks.apply import accepted, illegal, log_advanced, schema_violation
from vexa_meeting_api.bots.lifecycle.callbacks.ports import RecentEnvelopes
from vexa_meeting_api.bots.lifecycle.record import MeetingStore
from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink
from vexa_meeting_api.bots.lifecycle.status import IllegalTransition, TransitionSource
from vexa_meeting_api.bots.lifecycle.status_webhook import build_status_change_envelope, build_typed_envelope
from vexa_meeting_api.machinery.infra.logs import TraceMiddleware
from vexa_meeting_api.meeting.record.retained_context import with_sanitized_context
from vexa_meeting_api.release_version import VERSION


def create_app(store: Optional[MeetingStore] = None, *, on_status_change: Optional[Any] = None) -> FastAPI:
    """Make the app. `store` lets a caller read the records after posting events; `on_status_change(envelope)`,
    plain or async, receives every webhook envelope an event makes, a repeat's too."""
    app = FastAPI(title="meeting-api · lifecycle receiver", version=VERSION)
    sink = LifecycleSink(store=store)
    recent = RecentEnvelopes()
    app.state.sink = sink
    app.state.store = sink.store
    app.state.status_change_webhooks = recent.status_change
    app.state.typed_webhooks = recent.typed
    app.add_middleware(TraceMiddleware)

    @app.get("/health")
    async def health() -> Dict[str, str]:
        return {"status": "ok", "records": str(len(sink.store))}

    @app.post("/bots/internal/callback/lifecycle")
    async def lifecycle_callback(request: Request) -> JSONResponse:
        body = with_sanitized_context(await request.json())
        violation = schema_violation(body)
        if violation is not None:
            return JSONResponse(status_code=422, content=violation)
        try:
            change = sink.apply_change(body, transition_source=TransitionSource.BOT_CALLBACK)
        except IllegalTransition as refused:
            return JSONResponse(status_code=409, content=illegal(refused))

        status_change, typed = build_status_change_envelope(change), build_typed_envelope(change)
        recent.status_change.append(status_change)
        if typed is not None:
            recent.typed.append(typed)
        for envelope in (status_change, typed):
            if envelope is not None and on_status_change is not None:
                sent = on_status_change(envelope)
                if hasattr(sent, "__await__"):
                    await sent
        log_advanced(change)
        return JSONResponse(status_code=200, content=accepted(change))

    return app
