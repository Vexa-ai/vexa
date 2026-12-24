"""Tell a starting bot what to run: the run recorded at its spawn, as the rollout in force resolves it now.

Any doubt answers the image: the bot runs what it was made with.
"""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.hot import default_hot_bots
from vexa_meeting_api.bots.lifecycle.callbacks.ports import LifecycleMeetings
from vexa_meeting_api.machinery.infra.logs import log_event


async def answer_hot_launch(meetings: Optional[LifecycleMeetings], body: Any) -> dict:
    """`{"launch": <bot-hot.v1 Launch>, "same": <it is the run recorded>}`, with fresh bundle links.

    A session that is not its meeting's newest, one nobody knows, hot bots that are off and a row that cannot
    be read all answer the image.
    """
    connection_id = body.get("connection_id") if isinstance(body, dict) else None
    hot_bots = default_hot_bots()
    if not connection_id or meetings is None or hot_bots is None:
        return _image()
    state = await _newest_session_state(meetings, connection_id)
    if not state:
        return _image()
    launch, same = await hot_bots.confirm(
        meetings, (state.get("data") or {}).get("bot_hot"), user_id=state.get("user_id"))
    return {"launch": launch, "same": same}


def _image() -> dict:
    return {"launch": {"schema": "bot-hot.v1"}, "same": False}


async def _newest_session_state(meetings: LifecycleMeetings, connection_id: str) -> Optional[dict]:
    """The meeting's stored state while this session is its newest; None otherwise or on a failed read."""
    try:
        if await meetings.is_newest_session(session_uid=connection_id) is False:
            return None
        return await meetings.get_lifecycle_state_by_session(session_uid=connection_id)
    except Exception as e:  # noqa: BLE001
        log_event("bot_hot_confirm_failed", audience="ops", level="error", span="bots.hot",
                  fields={"error": f"{type(e).__name__}: {e}"[:300]})
        return None
