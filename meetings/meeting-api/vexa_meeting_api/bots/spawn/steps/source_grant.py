"""Prepare an official source for one meeting, and tell it when that meeting is over."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any, Mapping, Optional

from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.source import SourceAsk, SourceGrantFailed, SourceGrants
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.machinery.infra.logs import log_event

#: On the meeting's row while its source is in use: {"kind", "run", "keep"}. Never in an answer.
KEEP_KEY = "source_keep"
GRANT_TIMEOUT_S = 20.0
FORGET_TIMEOUT_S = 10.0


async def grant_source(repo: MeetingRepo, grants: Optional[Mapping[str, SourceGrants]], ask: SpawnRequest, *,
                       meeting_id: int, session_uid: str, meeting_url: Optional[str]) -> SpawnRequest:
    """The request with its source's grant for this meeting. Unchanged without a source, with a grant already
    in hand, or for a source that needs none. When the grant cannot be made, the row fails with a fixed word
    and ``SourceGrantFailed`` is raised: no bot starts."""
    kind = (ask.source or {}).get("kind")
    source = (grants or {}).get(kind) if kind else None
    if source is None or ask.source.get("grant"):
        return ask
    keep: dict = {}
    try:
        made = await asyncio.wait_for(source.make(SourceAsk(
            kind=kind, meeting_id=meeting_id, user_id=ask.user_id, session_uid=session_uid,
            platform=ask.platform, native_meeting_id=ask.native_meeting_id, meeting_url=meeting_url,
            passcode=ask.passcode, bot_name=ask.bot_name)), GRANT_TIMEOUT_S)
        keep = dict(made.keep)
        if keep:
            await repo.merge_meeting_data(meeting_id, {KEEP_KEY: {"kind": kind, "run": session_uid, "keep": keep}})
    except Exception as e:  # noqa: BLE001
        failed = e if isinstance(e, SourceGrantFailed) else SourceGrantFailed()
        if keep:        # made, but not written down: nothing would clean it up later
            await _forget(source, kind, keep)
        try:
            await repo.fail_meeting(meeting_id=meeting_id, reason=str(failed), failure_stage="requested")
        except Exception:  # noqa: BLE001 - the sweep ends the row later
            pass
        log_event("bot_source_grant_failed", audience="system", level="error", span="bots.create",
                  user_id=ask.user_id, meeting_id=str(meeting_id),
                  fields={"source": kind, "code": failed.code, "error": type(e).__name__})
        raise failed from None      # the cause may quote the platform's answer
    return replace(ask, source={"kind": kind, "grant": dict(made.grant)})


async def forget_source(repo: Any, grants: Optional[Mapping[str, SourceGrants]], row: Optional[dict], *,
                        run: str) -> Optional[dict]:
    """Tell the source that ``run`` of the meeting on this row is over, once. The mark is taken off the row first,
    so a second end asks nothing. The mark of another run stays: the meeting may have been continued meanwhile.
    Never raises. Returns the row without the mark."""
    kept = ((row or {}).get("data") or {}).get(KEEP_KEY)
    if not isinstance(kept, dict) or kept.get("run") != run:
        return row
    kind = kept.get("kind")
    try:
        await repo.merge_meeting_data(row["id"], {KEEP_KEY: None}, quiet=True, only_if={KEEP_KEY: kept})
    except Exception as e:  # noqa: BLE001
        log_event("bot_source_mark_not_removed", audience="system", level="warning", span="lifecycle.callback",
                  meeting_id=str(row.get("id")), fields={"error": type(e).__name__})
    source = (grants or {}).get(kind)
    if source is not None:
        await _forget(source, kind, kept.get("keep") or {})
    return {**row, "data": {k: v for k, v in row["data"].items() if k != KEEP_KEY}}


async def forget_source_of(repo: Any, grants: Optional[Mapping[str, SourceGrants]], meeting_id: int, *,
                           run: str) -> None:
    """The same for a launch that failed, whose row is not in hand. Never raises."""
    try:
        row = await repo.get_meeting(meeting_id)
    except Exception as e:  # noqa: BLE001 - the grant ends by itself
        log_event("bot_source_forget_failed", audience="system", level="warning", span="bots.create",
                  meeting_id=str(meeting_id), fields={"error": type(e).__name__})
        return
    await forget_source(repo, grants, row, run=run)


async def _forget(source: SourceGrants, kind: str, keep: Mapping[str, Any]) -> None:
    try:
        await asyncio.wait_for(source.forget(keep), FORGET_TIMEOUT_S)
    except Exception as e:  # noqa: BLE001 - the grant ends by itself
        log_event("bot_source_forget_failed", audience="system", level="warning", span="lifecycle.callback",
                  fields={"source": kind, "error": type(e).__name__})
