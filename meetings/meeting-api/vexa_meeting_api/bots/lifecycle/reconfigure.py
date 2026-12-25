"""`PUT /bots/{platform}/{native_meeting_id}/config` (api.v1): change the language of a running bot.

The body replaces the running setting (transcription-language.v1 `ConfigUpdate`, answered with `ConfigAccepted`).
The stored setting is what the bot runs with, never what somebody asked for: it is written only for the bots that
received the command. A bot that received it runs it even when its row could not be written: that row keeps the
setting before, and the change is logged with the rows not written.
"""
from __future__ import annotations

import json
from typing import Any, Optional, Protocol, runtime_checkable

from fastapi import APIRouter, Body, Depends, Header, HTTPException

from vexa_meeting_api.bots import transcription_language as tlang
from vexa_meeting_api.bots.commands import (
    CommandPublisher,
    UnsupportedPlatform,
    bot_command_channel,
    require_platform,
)
from vexa_meeting_api.bots.spawn.ports import is_leaving
from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import live_bot_guard
from vexa_meeting_api.doors.outbound.workspace_roles import EDITOR_ROLES, RoleUnavailable, WorkspaceRoles
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES

CONFIG_PATH = "/bots/{platform}/{native_meeting_id}/config"

#: Platforms whose bot can change language while it runs.
RECONFIGURABLE_PLATFORMS = frozenset({"google_meet", "zoom", "teams", "jitsi", "browser_session", "discord",
                                      "nextcloud_talk"})

#: Rows with a bot that may be listening. A `stopping` bot is leaving; a planned row has no bot.
#: A row of another of these statuses whose bot was asked to leave (`is_leaving`) is left out too.
RECONFIGURABLE_STATUSES = tuple(sorted(BOT_RUNNING_STATUSES - {"stopping"}))


@runtime_checkable
class ReconfigureRows(Protocol):
    """The meeting rows, as this route reads and writes them."""

    async def find_active_rows(self, user_id: int, platform: str, native_meeting_id: str) -> list[dict]: ...

    async def find_active_rows_bound(self, platform: str, native_meeting_id: str,
                                     workspace_ids: list[str]) -> list[dict]:
        """Running rows for the room that are bound to one of the workspaces, whoever owns them."""
        ...

    async def merge_meeting_data(self, meeting_id: int, data: dict) -> Any: ...


def build_reconfigure_router(repo: ReconfigureRows, publisher: CommandPublisher,
                             roles: WorkspaceRoles) -> APIRouter:
    router = APIRouter()

    @router.put(CONFIG_PATH, status_code=202, dependencies=[Depends(live_bot_guard("PUT", CONFIG_PATH))])
    async def update_bot_config(
        platform: str,
        native_meeting_id: str,
        body: Any = Body(default=None),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        setting, task = _read_request(platform, body)                                       # 422
        rows = (await _own_rows(repo, user_id, platform, native_meeting_id)
                or await _editable_member_rows(repo, roles, user_id, platform, native_meeting_id,
                                               x_user_workspaces))                          # 403, 503
        if not rows:
            # The same answer for "no such meeting" and "not yours": the route does not confirm that somebody
            # else's meeting exists.
            raise HTTPException(status_code=404, detail="No active bot for this meeting")
        delivered = await _tell_bots(publisher, rows, tlang.reconfigure_act(setting, task))  # 503, 409
        effective = {**setting.as_dict(), "source": "meeting"}
        not_stored = [row["id"] for row in delivered
                      if not await _store_language(repo, row["id"], effective, user_id)]
        log_event("bot_language_changed", audience="user", span="bots.config",
                  user_id=user_id, meeting_id=str(delivered[0]["id"]),
                  fields={"language": setting.language, "allowed_languages": list(setting.allowed_languages),
                          "bots": len(delivered), "not_stored": len(not_stored)})
        return {
            "meeting_id": delivered[0]["id"],
            "platform": platform,
            "native_meeting_id": native_meeting_id,
            "transcription_language": effective,
        }

    return router


def _read_request(platform: str, body: Any) -> tuple:
    """The setting and the task asked for. An omitted or null field clears that part of the setting. 422 names
    the platforms accepted, or the field and the fix."""
    try:
        require_platform(platform, RECONFIGURABLE_PLATFORMS)
        return tlang.config_update(body)
    except (UnsupportedPlatform, tlang.LanguageRefused) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


async def _own_rows(repo: ReconfigureRows, user_id: int, platform: str, native_meeting_id: str) -> list[dict]:
    """The caller's own rows for the room whose bot may be listening."""
    return [r for r in await repo.find_active_rows(user_id, platform, native_meeting_id) if _listening(r)]


def _listening(row: dict) -> bool:
    """The row has a bot that may be listening and was not asked to leave."""
    status = row.get("status")
    return status in RECONFIGURABLE_STATUSES and not is_leaving(status, (row.get("data") or {}).get("stop_requested"))


async def _editable_member_rows(repo: ReconfigureRows, roles: WorkspaceRoles, user_id: int, platform: str,
                                native_meeting_id: str, x_user_workspaces: Optional[str]) -> list[dict]:
    """The running rows bound to a workspace the caller edits; [] when there are none to see.

    403 when the caller is a member of the bound workspaces and an editor of none; 503 when identity cannot say.
    """
    member_of = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
    if not member_of:
        return []
    editable: list[dict] = []
    refused_role: Optional[str] = None
    for row in await repo.find_active_rows_bound(platform, native_meeting_id, sorted(member_of)):
        if not _listening(row):
            continue
        try:
            role = await roles.role_of(user_id, str((row.get("data") or {}).get("workspace_id") or ""))
        except RoleUnavailable as e:
            raise HTTPException(status_code=503, detail=(
                "your role in this meeting's workspace could not be confirmed; nothing was changed "
                "— retry")) from e
        if role in EDITOR_ROLES:
            editable.append(row)
        else:
            refused_role = role or "none"
    if refused_role and not editable:
        raise HTTPException(status_code=403, detail=(
            "only the meeting's owner or an owner or contributor of its workspace can change the "
            f"transcription language (your role: {refused_role})"))
    return editable


async def _store_language(repo: ReconfigureRows, meeting_id: int, effective: dict, user_id: int) -> bool:
    """Write the setting a bot now runs with to its row; whether it was written. The bot already has it, so a
    failed write is logged and the other rows are still written."""
    try:
        await repo.merge_meeting_data(meeting_id, {"transcription_language": effective})
    except Exception as e:  # noqa: BLE001
        log_event("bot_language_store_failed", audience="system", level="warning", span="bots.config",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"error_type": type(e).__name__})
        return False
    return True


async def _tell_bots(publisher: CommandPublisher, rows: list[dict], act: dict) -> list[dict]:
    """Publish the acts.v1 `reconfigure` on each row's channel; the rows whose bot received it.

    503 when the command bus is down, 409 when no bot was listening: nothing is stored in either case.
    """
    delivered: list[dict] = []
    try:
        for row in rows:
            receivers = await publisher.publish(bot_command_channel(row["id"]), json.dumps(act))
            if isinstance(receivers, int) and receivers > 0:
                delivered.append(row)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=(
            "bot command bus (redis) unavailable; nothing was changed — retry")) from e
    if not delivered:
        raise HTTPException(status_code=409, detail=(
            "the bot is not listening yet (still starting) or has left; nothing was changed — "
            "retry once it is in the meeting"))
    return delivered
