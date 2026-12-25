"""The bot-account routes, as a table. Public ones arrive through the gateway; internal ones from a
browser workload on the bots network, each admitted by that workload's own token."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse, Response

from vexa_meeting_api.bots.bot_accounts.accounts import BotAccounts
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused
from vexa_meeting_api.bots.bot_accounts.live_view import relay_screen, view_file
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.session_profile import (
    MAX_BODY_BYTES,
    InvalidSessionProfile,
    bearer_token,
    files_body,
    parse_profile_upload,
    read_capped,
)

NO_STORE = {"cache-control": "no-store"}


def build_router(ba: BotAccounts, *, meeting_repo: Any = None, token_secret: Optional[str] = None) -> APIRouter:
    """`meeting_repo` and `token_secret` are accepted and unused: a bot's restore is in session_profile."""
    router = APIRouter()
    person = [Depends(require_person)]
    internal = {"include_in_schema": False}

    # ── public: a person and their accounts ──────────────────────────────
    @router.get("/bot-accounts")
    async def list_bot_accounts(x_user_id: Optional[str] = Header(default=None)):
        return await _answer(ba.list_for(_user(x_user_id)))

    @router.post("/bot-accounts/{account_id}/verify", status_code=202)
    async def verify_bot_account(account_id: str, x_user_id: Optional[str] = Header(default=None)):
        return JSONResponse(status_code=202, content=await _answer(ba.verify(_user(x_user_id), account_id)))

    @router.put("/bot-accounts/{account_id}/default", dependencies=person)
    async def default_bot_account(account_id: str, request: Request,
                                  x_user_id: Optional[str] = Header(default=None)):
        """The person's Default bot account for its platform: {"on": true|false}."""
        user_id = _user(x_user_id)
        return await _answer(ba.set_default(user_id, account_id, await _on_or_off(request)))

    @router.delete("/bot-accounts/{account_id}", dependencies=person)
    async def delete_bot_account(account_id: str, x_user_id: Optional[str] = Header(default=None)):
        return await _answer(ba.delete_account(_user(x_user_id), account_id))

    # ── public: the sign-in session ──────────────────────────────────────
    @router.post("/bot-accounts/sessions", status_code=201, dependencies=person)
    async def open_browser_session(request: Request, x_user_id: Optional[str] = Header(default=None)):
        user_id = _user(x_user_id)
        out = await _answer(ba.open_session(user_id, await _json_object(request)))
        return JSONResponse(status_code=201, content=out)

    @router.get("/bot-accounts/sessions/{session_id}")
    async def get_browser_session(session_id: str, x_user_id: Optional[str] = Header(default=None)):
        return ba.session_view(await _answer(ba.owned_session(_user(x_user_id), session_id)))

    @router.delete("/bot-accounts/sessions/{session_id}")
    async def close_browser_session(session_id: str, x_user_id: Optional[str] = Header(default=None)):
        return await _answer(ba.close_session(_user(x_user_id), session_id))

    @router.post("/bot-accounts/sessions/{session_id}/ticket", status_code=201, dependencies=person)
    async def browser_session_ticket(session_id: str, x_user_id: Optional[str] = Header(default=None)):
        out = await _answer(ba.ticket_for(_user(x_user_id), session_id))
        return JSONResponse(status_code=201, content=out, headers=NO_STORE)

    @router.get("/bot-accounts/sessions/{session_id}/view/{path:path}")
    async def view_browser_session(session_id: str, path: str,
                                   x_user_id: Optional[str] = Header(default=None)):
        rec = await _answer(ba.owned_session(_user(x_user_id), session_id, refresh=False))
        ctype, body = await _answer(view_file(ba, rec, path))
        return Response(content=body, media_type=ctype,
                        headers={**NO_STORE, "x-content-type-options": "nosniff"})

    @router.websocket("/bot-accounts/sessions/{session_id}/vnc")
    async def relay_browser_session(websocket: WebSocket, session_id: str):
        await relay_screen(ba, websocket, session_id)

    # ── internal: the sign-in browser saves; the check browser restores and reports ──
    @router.put("/internal/bot-accounts/sessions/{session_id}/profile", **internal)
    async def save_browser_session_profile(session_id: str, request: Request, background: BackgroundTasks,
                                           authorization: Optional[str] = Header(default=None)):
        token = _token(authorization, "a profile save needs the browser session's token")
        files = await _profile_files(request, session_id)
        out, workload_id = await _answer(ba.save_profile(session_id, token, files))
        # After the answer is sent, so the workload reads its 200 before it is stopped.
        background.add_task(ba.stop_workload, workload_id, why="saved")
        return out

    @router.get("/internal/browser-session-check/{check_id}", **internal)
    async def bot_account_check_profile(check_id: str, authorization: Optional[str] = Header(default=None)):
        token = _token(authorization, "a check restore needs the check's token")
        return files_body(await _answer(ba.check_profile(check_id, token)))

    @router.post("/internal/bot-accounts/checks/{check_id}", **internal)
    async def bot_account_check_result(check_id: str, request: Request, background: BackgroundTasks,
                                       authorization: Optional[str] = Header(default=None)):
        token = _token(authorization, "a check result needs the check's token")
        out, workload_id = await _answer(ba.check_result(check_id, token, await _json_or_none(request)))
        background.add_task(ba.stop_workload, workload_id, why="checked")
        return out

    return router


async def _answer(flow):
    """Await a flow; its `BotAccountRefused` becomes that HTTP answer."""
    try:
        return await flow
    except BotAccountRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


def _user(x_user_id: Optional[str]) -> int:
    """The person from the gateway's signed identity; 401 when missing or not a number."""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


def _token(authorization: Optional[str], missing: str) -> str:
    """The workload's bearer; 401 with `missing` when there is none."""
    token = bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail=missing)
    return token


async def _json_object(request: Request) -> dict:
    """422 unless the body is a JSON object."""
    body = await _json_or_none(request)
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="body must be an object")
    return body


async def _json_or_none(request: Request):
    try:
        return await request.json()
    except Exception:  # noqa: BLE001 — a body that cannot be read is no body
        return None


async def _on_or_off(request: Request) -> bool:
    """422 unless the body is exactly `{"on": true|false}`."""
    body = await _json_or_none(request)
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool) or set(body) != {"on"}:
        raise HTTPException(status_code=422, detail="body must be {\"on\": true or false}")
    return body["on"]


async def _profile_files(request: Request, session_id: str) -> list:
    """The uploaded profile, capped at `MAX_BODY_BYTES` (413) and checked (422, logged as
    `bot_account_save_refused` with the reason, never the bytes)."""
    raw = await read_capped(request, MAX_BODY_BYTES, what="profile")
    try:
        return parse_profile_upload(raw)
    except InvalidSessionProfile as e:
        log_event("bot_account_save_refused", audience="system", level="warning", span="bot_accounts",
                  fields={"session_id": session_id, "reason": str(e)})
        raise HTTPException(status_code=422, detail=str(e))
