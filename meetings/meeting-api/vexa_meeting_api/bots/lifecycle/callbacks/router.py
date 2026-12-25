"""The doors a meeting's status arrives on: the bot's, the runtime's, and a starting bot's question.

Routes only. What each door does with a body is in `bot_events.py`, `runtime_events.py` and `hot_launch.py`;
who may come in is in `admit.py`.
"""
from __future__ import annotations

from functools import partial
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.bots.lifecycle.callbacks.admit import BotDoor, RuntimeDoor
from vexa_meeting_api.bots.lifecycle.callbacks.apply import apply_lifecycle_event
from vexa_meeting_api.bots.lifecycle.callbacks.bot_events import handle_bot_event
from vexa_meeting_api.bots.lifecycle.callbacks.hot_launch import answer_hot_launch
from vexa_meeting_api.bots.lifecycle.callbacks.ports import (
    BotAccountTerminal,
    BotRedisUsers,
    CallbackParts,
    CallEnded,
    CustomerWebhooks,
    DeliveryLedger,
    LifecycleMeetings,
    LiveBus,
    MeetingEnded,
    OperatorWebhooks,
    SourceEnded,
    TapeEnded,
    TranscriptFinalizer,
    VoiceNoteDrop,
)
from vexa_meeting_api.bots.lifecycle.callbacks.runtime_events import handle_runtime_event
from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink
from vexa_meeting_api.bots.lifecycle.stop.ports import Workloads


def mount_lifecycle(
    app: FastAPI,
    sink: LifecycleSink,
    meeting_repo: Optional[LifecycleMeetings],
    webhook_sink: Optional[CustomerWebhooks] = None,
    system_webhook_sink: Optional[OperatorWebhooks] = None,
    redis: Optional[LiveBus] = None,
    transcript_finalizer: Optional[TranscriptFinalizer] = None,
    delivery_ledger: Optional[DeliveryLedger] = None,
    *,
    callback_secret: Optional[str] = None,
    internal_secret: Optional[str] = None,
    bot_redis: Optional[BotRedisUsers] = None,
    runtime_callback_token: Optional[str] = None,
    open_callbacks: bool = False,
    voice_note_drop: Optional[VoiceNoteDrop] = None,
    bot_account_terminal: Optional[BotAccountTerminal] = None,
    meeting_ended: Optional[MeetingEnded] = None,
    call_ended: Optional[CallEnded] = None,
    source_ended: Optional[SourceEnded] = None,
    tape_ended: Optional[TapeEnded] = None,
    runtime: Optional[Workloads] = None,
) -> None:
    """Register the three routes on `app`, and put the entry they share on `app.state.apply_lifecycle_event`.

    A door whose key is not given refuses every caller with 401 unless `open_callbacks` is set. The service
    gives both keys and never sets it.
    """
    parts = CallbackParts(
        sink=sink,
        meetings=meeting_repo,
        webhooks=webhook_sink,
        operator_webhooks=system_webhook_sink,
        live=redis,
        transcript_finalizer=transcript_finalizer,
        delivery_ledger=delivery_ledger,
        bot_redis=bot_redis,
        voice_note_drop=voice_note_drop,
        bot_account_terminal=bot_account_terminal,
        meeting_ended=meeting_ended,
        call_ended=call_ended,
        source_ended=source_ended,
        tape_ended=tape_ended,
        runtime=runtime,
    )
    bot_door = BotDoor(callback_secret, internal_secret, open=open_callbacks)
    runtime_door = RuntimeDoor(runtime_callback_token, open=open_callbacks)

    # The sweeps that end a meeting call this in process; they never post to the app.
    app.state.apply_lifecycle_event = partial(apply_lifecycle_event, parts)
    app.state.status_change_webhooks = parts.recent.status_change
    app.state.typed_webhooks = parts.recent.typed
    app.state.system_started_sends = parts.sends_in_flight

    @app.post("/bots/internal/callback/lifecycle")
    async def lifecycle_callback(request: Request) -> JSONResponse:
        body = await request.json()
        refusal = bot_door.refusal(request, body, event="lifecycle_event_rejected", span="lifecycle.callback")
        if refusal is not None:
            return refusal
        status_code, content = await handle_bot_event(parts, body)
        return JSONResponse(status_code=status_code, content=content)

    @app.post("/bots/internal/hot/launch")
    async def hot_launch(request: Request) -> JSONResponse:
        body = await _json_or(request, None)
        refusal = bot_door.refusal(request, body, event="bot_hot_confirm_rejected", span="bots.hot")
        if refusal is not None:
            return refusal
        return JSONResponse(status_code=200, content=await answer_hot_launch(parts.meetings, body))

    @app.post("/runtime/callback")
    async def runtime_callback(request: Request) -> JSONResponse:
        body = await _json_or(request, {})
        refusal = await runtime_door.refusal(request, body)
        if refusal is not None:
            return refusal
        await handle_runtime_event(parts, body)
        # Always accepted: the runtime sends anything else again, and there is nothing to send again for.
        return JSONResponse(status_code=200, content={"status": "accepted"})


async def _json_or(request: Request, otherwise: Any) -> Any:
    """The request's body, or `otherwise` when it is not JSON."""
    try:
        return await request.json()
    except Exception:  # noqa: BLE001
        return otherwise
