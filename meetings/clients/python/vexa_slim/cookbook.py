"""Cookbook — high-level composed operations over the Slim client.

These are the verbs you actually want: "log in", "put a bot on a meeting", "listen to a meeting
end-to-end". Each orchestrates the client and RETURNS data (never prints), so they compose into bigger
flows, tests, or notebooks. The SDK (`client.py`) is the mechanism; the cookbook is the intent.
"""
from __future__ import annotations

import httpx

from .client import Slim


# ── identity & connect (bootstrap) — the one INVERTED verb: PRODUCES a bound `slim` ─────────────────-
# The cookbook owns only the VERB; the identity domain owns the mechanism (admin-api mints scoped tokens;
# the gateway resolves X-API-Key → user → X-User-Id, and exposes the read at GET /auth/me). We NEVER
# reimplement token/credential logic — `connect` just drives those endpoints and returns a bound `Slim`.
async def connect(gateway: str, *, api_key: "str | None" = None, email: "str | None" = None,
                  admin_api: "str | None" = None, admin_token: "str | None" = None) -> Slim:
    """JTBD: "log in." The human-level auth entrypoint — INVERTS the cookbook convention: returns a bound
    `Slim` instead of taking one. Two ways in:

    - **Bind a key** — `connect(gw, api_key=…)` binds an existing key and verifies it resolves (`whoami`).
    - **Provision a fresh user** (dev/throwaway) — `connect(gw, email=…, admin_api=…, admin_token=…)` drives
      the identity admin-api to create-or-find the user + mint a scoped token, then binds it.

    The cookbook holds no credential logic: identity mints, the gateway resolves; `connect` only composes.
    """
    if not api_key:
        if not (email and admin_api and admin_token):
            raise ValueError("connect: pass api_key=… OR email=… + admin_api=… + admin_token=…")
        api_key = await _provision_token(admin_api, admin_token, email)
    slim = Slim(gateway, api_key)
    await whoami(slim)  # verify the key resolves (raises on a bad key)
    return slim


async def whoami(slim: Slim) -> dict:
    """JTBD: "who am I connected as?" — the subject the gateway resolves this connection to.
    Reads the identity edge `GET /auth/me` (`{user_id, email, scopes, …}`)."""
    return await slim.auth_me()


async def _provision_token(admin_api: str, admin_token: str, email: str) -> str:
    """Create-or-find a user by email and mint a token (identity admin-api). Dev/throwaway helper behind
    `connect(email=…)` — the admin-api is the identity domain's mint, never reimplemented here."""
    h = {"X-Admin-API-Key": admin_token, "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.post(f"{admin_api}/admin/users", headers=h, json={"email": email})
        if r.status_code in (400, 409):  # already exists → look it up
            r = await c.get(f"{admin_api}/admin/users/email/{email}", headers=h)
        r.raise_for_status()
        user_id = r.json()["id"]
        t = await c.post(f"{admin_api}/admin/users/{user_id}/tokens", headers=h)
        t.raise_for_status()
        return t.json()["token"]


async def bot_on_meeting(slim: Slim, native: str, *, meet_url: "str | None" = None,
                         platform: str = "google_meet") -> dict:
    """Put a BOT on a meeting so a transcript flows. Returns the send result."""
    if not meet_url:
        return {"sent": False, "reason": "no meeting url — the bot is only sent when one is given"}
    return await slim.meetings.send_bot(native, url=meet_url, platform=platform)


async def read_transcript(slim: Slim, native: str, *, platform: str = "google_meet") -> list:
    """The meeting's transcript segments as they stand now; [] when there are none."""
    doc = await slim.meetings.transcript(native, platform=platform)
    return (doc or {}).get("segments") or []


async def listen_to_meeting(slim: Slim, native: str, *, seconds: float = 30.0,
                            meet_url: "str | None" = None, platform: str = "google_meet",
                            on_segment=None) -> list:
    """The happy path as one call: send the bot when a URL is given, follow the transcript for
    `seconds`, and return its segments — whether the meeting is live or finished."""
    await bot_on_meeting(slim, native, meet_url=meet_url, platform=platform)
    return await slim.meetings.watch(native, seconds=seconds, platform=platform, on_segment=on_segment)
