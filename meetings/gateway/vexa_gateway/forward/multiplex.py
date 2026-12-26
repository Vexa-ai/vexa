"""forward/multiplex.py — the ``/ws`` control loop and its redis fan-in.

Carved verbatim from ``services/api-gateway/main.py`` ``websocket_multiplex`` and moved out of
``app.py`` unchanged: it shares nothing with the REST proxy but the ``Authorizer`` port and the
delegation rule (a worker's delegation token opens no socket). ``create_app`` mounts it at ``/ws``;
the conformance ws-harness drives it directly through the package front door
(``vexa_gateway.run_multiplex``).
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Dict, List, Optional, Set, Tuple

from fastapi import WebSocket, WebSocketDisconnect

from vexa_gateway import declared_settings
from vexa_gateway.admission.removed_forms import (COMPAT_REMOVED_IN, SCOPE_HOW, SIGNALS_REFUSAL, count_compat_use,
                                                  refusal)
from vexa_gateway.admission.delegation import is_delegated
from vexa_gateway.logs import log_event, set_user_id
from vexa_gateway.admission.ws_auth import accept, ws_credential
from vexa_gateway.ports import Authorizer, AuthUnavailable, RedisBus
from vexa_gateway.route_table import ROUTE_SCOPES


#: THE SOCKET IS HELD TO THE REST ROUTES' SCOPES, read from the same rows (the assembled routes.v1
#: table), so a key reaches nothing here it could not reach over REST. A meeting subscription fans in
#: the live transcript (`tc:meeting:{id}:mutable`), so it takes the transcript read's scopes; the
#: socket itself carries meeting-status frames, so opening it takes the scopes of a route that
#: answers meeting status (`GET /meetings` or `GET /bots/status`). Every one of those rows is
#: ["bot","tx"] (#1922), so any key holding bot or tx opens the socket and subscribes to the meetings
#: its user may see — ownership decides which — and only a browser-only key is refused.
TRANSCRIPT_ROUTE = ("GET", "/transcripts/{platform}/{native_meeting_id}")
STATUS_ROUTES = (("GET", "/meetings"), ("GET", "/bots/status"))


#: How often an open socket re-authorizes what it already streams (see `_reauthorize`). A reader the
#: owner removed stops receiving that meeting within about this long.
#: Zero would re-authorize without a pause, and a very long interval would leave a removed reader
#: connected, so only values up to `WS_REAUTH_INTERVAL_MAX_SEC` are accepted.
WS_REAUTH_INTERVAL_MAX_SEC = 300.0
try:
    WS_REAUTH_INTERVAL_SEC = declared_settings.number("WS_REAUTH_INTERVAL_SEC", 15.0)
except declared_settings.ConfigError as unreadable:
    raise ValueError(str(unreadable)) from None
if not 0 < WS_REAUTH_INTERVAL_SEC <= WS_REAUTH_INTERVAL_MAX_SEC:
    raise ValueError(f"WS_REAUTH_INTERVAL_SEC must be above 0 and at most {WS_REAUTH_INTERVAL_MAX_SEC:g} seconds")
#: Consecutive failed authorize hops after which per-meeting subscriptions are dropped (fail closed).
WS_REAUTH_MAX_FAILURES = 2

#: What a subscribe may name in ``streams``; one that names nothing gets the same.
STREAM_NAMES = ["transcript"]


def streams_refusal(streams: object) -> Optional[dict]:
    """The error frame for a subscribe's ``streams``, or None when it can be served. A client that asks for a stream
    there is not is told so: an ack would let it wait for frames that never come."""
    if streams is None:
        return None
    if isinstance(streams, list) and "signals" in streams:
        return SIGNALS_REFUSAL
    if isinstance(streams, list) and streams and all(name in STREAM_NAMES for name in streams):
        return None
    return {"type": "error", "error": "invalid_subscribe_payload",
            "details": f"'streams' must be a non-empty list of {STREAM_NAMES}"}


def _assembled_scopes() -> dict:
    """The full-profile route table (`route_table.ROUTE_SCOPES`) — for a caller that names none."""
    return ROUTE_SCOPES


#: The largest id a meeting can have: the column is a 32-bit integer.
MAX_MEETING_ID = 2**31 - 1


def named_id(value) -> Optional[int]:
    """A meeting's id as a client writes it, a number or its digits, or None when it is neither."""
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 10:
        value = int(value)
    return value if type(value) is int and 0 < value <= MAX_MEETING_ID else None


def meeting_ref(platform: str, native_id: str, meeting_id: Optional[int]) -> dict:
    """One meeting as `POST /ws/authorize-subscribe` takes it."""
    ref = {"platform": platform, "native_meeting_id": native_id}
    return ref if meeting_id is None else {**ref, "meeting_id": meeting_id}


async def run_multiplex(ws: WebSocket, authorizer: Authorizer, redis: RedisBus, *,
                        route_scopes: "dict | None" = None) -> None:
    """The ``/ws`` control loop + fan-in.

    PUBLIC: the conformance ws-harness drives this directly to exercise the SHIPPED
    multiplex against its fakes — exposed on the front door (``vexa_gateway.run_multiplex``) so the
    harness no longer reaches for a private (a smell).

    guard (PRE-accept, opt-in) → accept → authenticate (missing key → error + close 4401; a key in
      the URL is still taken, deprecated, and logged) →
      loop over client frames:
      subscribe   → authorize, register a redis fan-in per meeting, ack ``subscribed`` (again for the
                    same link: the stream moves to the meeting the authorizer names now; with a
                    ``meeting_id``: that meeting or none, for as long as the stream is open);
      unsubscribe → cancel the fan-in task(s), ack ``unsubscribed`` (stops forwarding);
      ping        → ``pong``;
      otherwise   → an ``error`` frame (invalid_json / unknown_action / invalid_*_payload).
    Each subscription fans in ``tc:meeting:{id}:mutable`` / ``bm:meeting:{id}:status`` /
    ``va:meeting:{id}:chat`` and forwards every raw payload to the socket.
    """
    # --- optional WS guard hook (GUARD_WS_ENABLED, default false) ---
    # HTTP SecurityMiddleware does not intercept /ws (Starlette middleware is HTTP-only).
    # guard_ws runs before ws.accept(), so a refused address gets an HTTP 403 to its upgrade request
    # and never a socket.
    if declared_settings.env_truthy(os.getenv("GUARD_WS_ENABLED")):
        from vexa_gateway.admission.address_guard import guard_ws
        from starlette.exceptions import WebSocketException

        try:
            await guard_ws(ws)
        except WebSocketException as exc:
            log_event(
                "ws_connect_rejected",
                audience="system",
                level="warning",
                span="ws",
                fields={"code": exc.code, "reason": exc.reason},
            )
            await ws.close(code=exc.code, reason=exc.reason)  # pre-accept reject -> HTTP 403
            return

    credential = ws_credential(ws)
    await accept(ws, credential.subprotocol)

    if credential.source == "query":
        # DEPRECATED, still a credential for 0.12 clients (admission/removed_forms.py). Never the key in the line.
        log_event("ws_query_key_deprecated", audience="system", level="warning", span="ws",
                  fields={"path": "/ws", "count": count_compat_use("ws_query_key_deprecated"),
                          "removed_in": COMPAT_REMOVED_IN,
                          "use": "x-api-key header or the vexa.key.<key> subprotocol"})

    api_key = credential.key
    if not api_key:
        try:
            await ws.send_text(json.dumps({"type": "error", "error": "missing_api_key"}))
        finally:
            await ws.close(code=4401)  # Unauthorized
        return

    # Connect-time identity resolve (Track G — meeting-status-ws §C.2). Today connect only checked
    # the key was PRESENT and resolved user_id per-subscribe; now we resolve the key to a user up
    # front (the SAME resolver /auth/me + the proxy use — ``Authorizer.resolve``)
    # so we can auto-subscribe the socket to its USER-SCOPED channel. Fail-closed like the proxy:
    # a present-but-invalid key → invalid_api_key + close 4401, not a silently half-open socket.
    try:
        user_data = await authorizer.resolve(api_key)
    except AuthUnavailable as e:
        # #495: resolve() now RAISES when the validation hop is unreachable/faulted. On the REST
        # surface that becomes a 503; on this already-accepted socket the truthful equivalent is a
        # typed error frame + a distinct retryable close code (4503 ≈ HTTP 503), NOT 4401 (which
        # asserts the key is bad) and NOT an uncaught raise (which drops the socket 1006/1011 with
        # no signal). A valid key must not be told it is invalid because our auth path is down.
        log_event("auth_infra_unavailable", audience="system", level="error", span="ws",
                  fields={"reason": type(e).__name__, "detail": str(e)})
        try:
            await ws.send_text(json.dumps({"type": "error", "error": "auth_unavailable"}))
        finally:
            await ws.close(code=4503)  # retry later — auth infrastructure unavailable
        return
    # A worker's delegation token is an MCP credential (`admission/delegation.py`): it opens no
    # socket here, so it is answered exactly like a key this edge does not accept.
    if not user_data or is_delegated(api_key, user_data):
        try:
            await ws.send_text(json.dumps({"type": "error", "error": "invalid_api_key"}))
        finally:
            await ws.close(code=4401)  # Unauthorized
        return
    user_id = user_data["user_id"]
    set_user_id(user_id)

    # A KEY WITHOUT THE SCOPE IS REFUSED HERE AS OVER REST (`_authorize`): a key that can read no
    # meeting status opens no socket, and one that cannot read transcripts subscribes to none.
    table = route_scopes if route_scopes is not None else _assembled_scopes()
    held = {str(s) for s in (user_data.get("scopes") or [])}
    status_scopes = frozenset().union(*(table.get(r, frozenset()) for r in STATUS_ROUTES))
    transcript_scopes = frozenset(table.get(TRANSCRIPT_ROUTE, frozenset()))
    if not held & status_scopes:
        log_event("request_denied_scope", audience="user", level="warning", span="ws",
                  user_id=user_id, fields={"path": "/ws", "required": sorted(status_scopes)})
        try:
            await ws.send_text(json.dumps({**refusal("insufficient_scope", SCOPE_HOW),
                                           "details": "this key reads no meeting status"}))
        finally:
            await ws.close(code=4403)  # Forbidden
        return

    sub_tasks: Dict[Tuple, asyncio.Task] = {}
    subscribed_meetings: Set[Tuple] = set()
    # The meeting ROW each subscription streams. A native id is not an identity — a recurring code
    # names many rows, across tenants too — so the live re-authorization compares the row it is
    # streaming, never the (platform, native) pair the client typed.
    streamed_row: Dict[Tuple, str] = {}
    # The subscriptions whose client named the meeting itself, by its id.
    named_row: Dict[Tuple, int] = {}

    async def fan_in(channels: List[str]):
        pubsub = redis.pubsub()
        await pubsub.subscribe(*channels)
        try:
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                data = message.get("data")
                try:
                    await ws.send_text(data)  # forward the raw redis payload (main.py:2204)
                except Exception:
                    break
        finally:
            try:
                await pubsub.unsubscribe(*channels)
                await pubsub.close()
            except Exception:
                pass

    async def subscribe_meeting(platform: str, native_id: str, user_id, meeting_id, named: Optional[int] = None):
        key = (platform, native_id, user_id)
        if key in sub_tasks and streamed_row[key] != str(meeting_id):
            # The link names another meeting now: the stream and its row are replaced together.
            await unsubscribe_meeting(*key)
        if named is None:
            named_row.pop(key, None)
        else:
            named_row[key] = named
        if key in sub_tasks:
            return
        subscribed_meetings.add(key)
        streamed_row[key] = str(meeting_id)
        channels = [
            f"tc:meeting:{meeting_id}:mutable",
            f"bm:meeting:{meeting_id}:status",
            f"va:meeting:{meeting_id}:chat",
        ]
        sub_tasks[key] = asyncio.create_task(fan_in(channels))

    async def unsubscribe_meeting(platform: str, native_id: str, user_id):
        key = (platform, native_id, user_id)
        task = sub_tasks.pop(key, None)
        if task:
            task.cancel()
        subscribed_meetings.discard(key)
        streamed_row.pop(key, None)
        named_row.pop(key, None)

    # Auto-subscribe the authed socket to its USER scope (Track G — meeting-status-ws §C.2). The
    # user-scoped redis channel `u:{user_id}:meetings` carries every meeting.status frame for this
    # user (the publisher mirrors each bm:meeting:{id}:status onto it — §C.3). No client `subscribe`
    # frame is needed: the identity is resolved at connect. This reuses the SAME verbatim `fan_in`
    # path as the per-meeting channels — the gateway is a thin raw forwarder for the user channel
    # exactly as it is for tc:/bm:/va:. Per-meeting subscriptions below are unchanged.
    #
    # AND to every workspace this identity is a member of — `w:{workspace_id}:meetings`, carrying the
    # status frames of meetings BOUND to that workspace. A bot requested inside a workspace makes the
    # workspace's meeting, so its transitions belong to every member's list, not only the requester's.
    # The membership list comes from the SAME connect-time identity resolve as `user_id` above
    # (`user_data["workspaces"]`, which identity builds from `users.data.memberships[]`), so a client
    # cannot name a workspace it does not belong to — it sends no subscribe frame at all. Membership
    # is therefore evaluated per CONNECTION: a member added mid-session picks the channel up on their
    # next connect, which is the same freshness the rest of this socket's identity already has.
    user_channel = f"u:{user_id}:meetings"

    def member_channels_of(data: dict) -> List[str]:
        return [f"w:{str(w).strip()}:meetings" for w in (data.get("workspaces") or []) if str(w).strip()]

    member_channels = member_channels_of(user_data)
    user_sub_task = asyncio.create_task(fan_in([user_channel, *member_channels]))

    # LIVE RE-AUTHORIZATION. Authorization used to happen once, at subscribe; a reader the owner
    # removed mid-meeting kept the transcript flowing until they disconnected. Every
    # WS_REAUTH_INTERVAL_SEC this re-asks the SAME authorizer hop the subscribe used (meeting-api's
    # one access union) for everything this socket streams, and stops whatever no longer passes —
    # with a `subscription_revoked` frame, never silently. The identity is re-resolved on the same
    # tick so a workspace membership that ended stops that workspace's status channel too.
    state = {"member_channels": member_channels, "user_sub_task": user_sub_task, "failures": 0,
             "account_status": True}

    async def leave_out_account_status() -> None:
        """Stop the status frames of the account's and its workspaces' meetings, for the life of this socket."""
        state["account_status"] = False
        task = state["user_sub_task"]
        task.cancel()
        await asyncio.wait({task}, timeout=5)   # none of its frames comes after the ack

    async def _reauthorize_once() -> bool:
        """One re-authorization pass. False when the socket was closed (the key is gone)."""
        try:
            fresh = await authorizer.resolve(api_key)
        except AuthUnavailable:
            fresh = user_data  # cannot tell right now; the subscription check below still runs
        if not fresh or is_delegated(api_key, fresh):
            try:
                await ws.send_text(json.dumps({"type": "error", "error": "invalid_api_key"}))
            finally:
                await ws.close(code=4401)
            return False
        channels = member_channels_of(fresh)
        if state["account_status"] and channels != state["member_channels"]:
            state["user_sub_task"].cancel()
            state["member_channels"] = channels
            state["user_sub_task"] = asyncio.create_task(fan_in([user_channel, *channels]))
        keys = list(subscribed_meetings)
        if not keys:
            return True
        asked = dict(streamed_row)
        refs = [meeting_ref(k[0], k[1], named_row.get(k)) for k in keys]
        try:
            result = await authorizer.authorize_subscribe(api_key, refs)
            errors = [str(e) for e in (result.get("errors") or [])]
            hop_failed = any(e.startswith(("authorization_call_failed", "authorization_service_error",
                                           "authorization_unavailable")) for e in errors)
        except Exception:  # noqa: BLE001 — a failed hop is a failed hop, not a crash
            result, hop_failed = {}, True
        if hop_failed:
            state["failures"] += 1
            log_event("ws_reauthorize_failed", audience="system", level="warning", span="ws",
                      user_id=user_id, fields={"failures": state["failures"]})
            if state["failures"] < WS_REAUTH_MAX_FAILURES:
                return True
            for k in keys:
                await unsubscribe_meeting(*k)
            await ws.send_text(json.dumps({
                "type": "error", "error": "authorization_call_failed",
                "details": "access to the subscribed meetings could not be re-confirmed; subscribe again"}))
            state["failures"] = 0
            return True
        state["failures"] = 0
        # BY ROW, not by pair: a reader removed from one meeting may still reach ANOTHER row with the
        # same native id (a recurring code, their own bot in the same call), and the authorizer then
        # answers with that row. The stream they hold is the removed one, so it must stop.
        still = {str(a.get("meeting_id")) for a in (result.get("authorized") or [])
                 if a.get("meeting_id") is not None}
        for k in keys:
            # Subscribed anew or unsubscribed while the answer was on its way: it is not about this stream.
            if asked[k] in still or streamed_row.get(k) != asked[k]:
                continue
            await unsubscribe_meeting(*k)
            log_event("ws_subscription_revoked", audience="user", span="ws", user_id=user_id,
                      fields={"platform": k[0], "native_id": k[1]})
            await ws.send_text(json.dumps({"type": "error", "error": "subscription_revoked",
                                           "details": {"platform": k[0], "native_id": k[1]}}))
        return True

    async def _reauthorize_loop():
        try:
            while True:
                await asyncio.sleep(WS_REAUTH_INTERVAL_SEC)
                if not await _reauthorize_once():
                    return
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — surfaced, then the socket is closed rather than left unchecked
            log_event("ws_reauthorize_crashed", audience="system", level="error", span="ws",
                      user_id=user_id, fields={"detail": str(e)})
            try:
                await ws.close(code=1011)
            except Exception:
                pass

    reauth_task = asyncio.create_task(_reauthorize_loop())

    try:
        while True:
            try:
                raw = await ws.receive_text()
            except WebSocketDisconnect:
                break

            try:
                msg = json.loads(raw)
            except Exception:
                await ws.send_text(json.dumps({"type": "error", "error": "invalid_json"}))
                continue
            # Syntactically-valid but NON-OBJECT JSON ([1,2,3], 42, "x", null): guard before `.get()`,
            # else AttributeError escapes run_multiplex and KILLS the socket — a trivial public-edge DoS.
            if not isinstance(msg, dict):
                await ws.send_text(json.dumps({"type": "error", "error": "invalid_json"}))
                continue

            action = msg.get("action")
            if action == "subscribe":
                meetings = msg.get("meetings", None)
                if not isinstance(meetings, list):
                    await ws.send_text(json.dumps({
                        "type": "error", "error": "invalid_subscribe_payload",
                        "details": "'meetings' must be a non-empty list"}))
                    continue
                if len(meetings) == 0:
                    await ws.send_text(json.dumps({
                        "type": "error", "error": "invalid_subscribe_payload",
                        "details": "'meetings' list cannot be empty"}))
                    continue
                payload_meetings = []
                named: Dict[Tuple[str, str], Optional[int]] = {}
                fault = None
                for m in meetings:
                    if isinstance(m, dict):
                        plat = str(m.get("platform", "")).strip()
                        nid = str(m.get("native_id", "")).strip()
                        if plat and nid:
                            # An id that cannot be read is refused, never dropped: without it the link would name
                            # whichever meeting is newest.
                            row = named_id(m["meeting_id"]) if "meeting_id" in m else None
                            if "meeting_id" in m and row is None:
                                fault = "'meeting_id' must be a meeting's numeric id"
                            elif named.setdefault((plat, nid), row) != row:
                                fault = "one link may name one meeting in a subscribe"
                            payload_meetings.append(meeting_ref(plat, nid, row))
                if "account_status" in msg and msg["account_status"] is not False:
                    fault = "'account_status' may only be false"
                if fault:
                    await ws.send_text(json.dumps({
                        "type": "error", "error": "invalid_subscribe_payload", "details": fault}))
                    continue
                if not payload_meetings:
                    await ws.send_text(json.dumps({
                        "type": "error", "error": "invalid_subscribe_payload",
                        "details": "no valid meeting objects"}))
                    continue
                refused_streams = streams_refusal(msg.get("streams"))
                if refused_streams:
                    await ws.send_text(json.dumps(refused_streams))
                    continue
                if not held & transcript_scopes:
                    log_event("request_denied_scope", audience="user", level="warning", span="ws",
                              user_id=user_id,
                              fields={"path": "/ws subscribe", "required": sorted(transcript_scopes)})
                    await ws.send_text(json.dumps({
                        **refusal("insufficient_scope", SCOPE_HOW),
                        "details": "subscribing streams a meeting's transcript; this key may not "
                                   "read transcripts"}))
                    continue

                if msg.get("account_status") is False and state["account_status"]:
                    await leave_out_account_status()

                # The downstream authorize hop must never crash the socket: a RAISE → authorization_call_failed
                # frame + continue; a non-200 (errors carried, nothing authorized) → authorization_service_error
                # frame, NOT a misleading empty `subscribed` ack that hides the auth backend being down.
                try:
                    result = await authorizer.authorize_subscribe(api_key, payload_meetings)
                except Exception as e:  # noqa: BLE001 — surface as a protocol error, keep the socket alive
                    await ws.send_text(json.dumps({
                        "type": "error", "error": "authorization_call_failed", "details": str(e)}))
                    continue
                # A meeting-api that does not know `meeting_id` yet answers with the link's newest meeting.
                authorized = [a for a in (result.get("authorized") or [])
                              if named.get((a.get("platform"), a.get("native_id"))) in (None, named_id(a.get("meeting_id")))]
                auth_errors = result.get("errors") or []
                if len(authorized) < len(result.get("authorized") or []):
                    auth_errors = [*auth_errors, "the meeting named by 'meeting_id' could not be opened"]
                if not authorized and auth_errors:
                    first = str(auth_errors[0])
                    code = ("authorization_call_failed"
                            if first.startswith("authorization_call_failed")
                            else "authorization_service_error")
                    await ws.send_text(json.dumps({"type": "error", "error": code, "details": first}))
                    continue
                subscribed: List[Dict[str, str]] = []
                for item in authorized:
                    plat = item.get("platform"); nid = item.get("native_id")
                    user_id = item.get("user_id"); meeting_id = item.get("meeting_id")
                    if plat and nid and user_id and meeting_id:
                        row = named.get((plat, nid))
                        await subscribe_meeting(plat, nid, user_id, meeting_id, row)
                        subscribed.append({"platform": plat, "native_id": nid,
                                           **({} if row is None else {"meeting_id": row})})
                await ws.send_text(json.dumps({"type": "subscribed", "meetings": subscribed}))

            elif action == "unsubscribe":
                meetings = msg.get("meetings", None)
                if not isinstance(meetings, list):
                    await ws.send_text(json.dumps({
                        "type": "error", "error": "invalid_unsubscribe_payload",
                        "details": "'meetings' must be a list"}))
                    continue
                unsubscribed: List[Dict[str, str]] = []
                errors: List[str] = []
                for idx, m in enumerate(meetings):
                    if not isinstance(m, dict):
                        errors.append(f"meetings[{idx}] must be an object")
                        continue
                    plat = str(m.get("platform", "")).strip()
                    nid = str(m.get("native_id", "")).strip()
                    if not plat or not nid:
                        errors.append(f"meetings[{idx}] missing 'platform' or 'native_id'")
                        continue
                    matching_key = None
                    for key in subscribed_meetings:
                        if key[0] == plat and key[1] == nid:
                            matching_key = key
                            break
                    if matching_key:
                        await unsubscribe_meeting(plat, nid, matching_key[2])
                        unsubscribed.append({"platform": plat, "native_id": nid})
                    else:
                        errors.append(f"meetings[{idx}] not currently subscribed")
                if errors and not unsubscribed:
                    await ws.send_text(json.dumps({
                        "type": "error", "error": "invalid_unsubscribe_payload", "details": errors}))
                    continue
                await ws.send_text(json.dumps({"type": "unsubscribed", "meetings": unsubscribed}))

            elif action == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
            else:
                await ws.send_text(json.dumps({"type": "error", "error": "unknown_action"}))
    except WebSocketDisconnect:
        pass
    finally:
        reauth_task.cancel()
        state["user_sub_task"].cancel()  # Track G — tear down the user-scope fan-in on disconnect.
        for task in sub_tasks.values():
            task.cancel()


# Backward-compatible private alias (kept so any existing internal reference still resolves; the
# public name ``run_multiplex`` is the front door the conformance harness now imports).
_run_multiplex = run_multiplex
