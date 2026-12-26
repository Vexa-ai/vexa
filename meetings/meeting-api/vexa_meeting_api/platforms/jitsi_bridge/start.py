"""Start a meeting because its room began, for a server whose owner switched that on."""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.bots.spawn.auto_join.block_list import blocked_reason, deployment_block, parse_block
from vexa_meeting_api.bots.spawn.env_flags import resolve_spawn_flag
from vexa_meeting_api.bots.spawn.errors import MaxBotsExceeded, StartsBusy
from vexa_meeting_api.bots.spawn.request_bot import request_bot
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.platforms.jitsi_bridge.door import StartRoom
from vexa_meeting_api.platforms.jitsi_bridge.servers import JitsiServer

BotContext = Callable[[int], Awaitable[Optional[dict]]]


def room_starter(repo: Any, runtime: Any, *, authority: Any, bot_context: Optional[BotContext],
                 **spawn: Any) -> StartRoom:
    """``spawn`` is the service's own wiring that every start takes. The owner's limits come from identity: without
    them nothing starts, as in the calendar's sweep."""

    async def start(server: JitsiServer, room: str) -> bool:
        owner, link = server.owner_id, f"https://{server.host}/{room}"
        try:
            context = await bot_context(owner) if bot_context is not None else None
            if context is None:
                _not_started(owner, "limits_unknown")
                return False
            # As in the calendar's sweep: a host the operator or the owner blocked gets nothing by itself.
            if blocked_reason({"meeting_url": link}, deployment_block(),
                              parse_block(context.get("auto_join_block") or [], what="auto_join_block")):
                _not_started(owner, "blocked")
                return True     # refused for good: the conference does not ask again
            await request_bot(
                repo, runtime, authority=authority, user_id=owner, platform="jitsi",
                native_meeting_id=f"{room}@{server.host}", meeting_url=link,
                bot_name=context.get("bot_name"), source={"kind": "jitsi_bridge"},
                transcribe_enabled=resolve_spawn_flag("TRANSCRIBE_ENABLED"),
                max_concurrent=context.get("max_concurrent"),
                webhook_url=context.get("webhook_url"), webhook_secret=context.get("webhook_secret"),
                webhook_events=context.get("webhook_events"), **spawn)
        except (MaxBotsExceeded, StartsBusy) as e:   # refused before any meeting was written
            _not_started(owner, type(e).__name__)
            return False
        except Exception as e:  # noqa: BLE001 - the room goes on without a transcript; the text may hold an address
            # A meeting may be written and failed, or stopped while it started: either is final.
            _not_started(owner, type(e).__name__)
            return True
        return True

    return start


def _not_started(owner: int, reason: str) -> None:
    log_event("jitsi_bridge_not_started", audience="user", level="warning", span="jitsi_bridge",
              user_id=owner, fields={"reason": reason})
