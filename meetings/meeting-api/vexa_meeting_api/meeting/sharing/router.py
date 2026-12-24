"""Who may read a meeting: the owner's list, share links, and the workspace it is bound to."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Callable, Optional
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.doors.inbound.workspace_write import require_writable
from vexa_meeting_api.machinery import read_log
from vexa_meeting_api.meeting.record.row_selection import selected_row
from vexa_meeting_api.meeting.sharing import reader_directory as _reader_directory
from vexa_meeting_api.meeting.sharing.invite_mail import mail_the_invite, notify_payload

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore

# ── transcript-share mint bounds (`_share_payload`) ────────────────────────────────────────────
# THE MODE SET IS CLOSED AND THAT IS THE SECURITY-RELEVANT ONE. `validate_transcript_grant`
# (sharing/grant.py) applies the email allow-list only when `mode == "restricted"` — every
# other string, including a near-miss typo, is stored verbatim and read back as an OPEN share that
# anyone authenticated can redeem. The failure is silent and it points the wrong way, so the value
# is checked at the door instead of being trusted downstream.
SHARE_MODES = frozenset({"open", "restricted"})

# A workspace invite token handed through for the share mail (agent-api's `secrets.token_urlsafe`).
_ONE_ADDRESS = re.compile(r"[^@\s,;<>()\[\]\\\"\x00-\x1f\x7f]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,253}[A-Za-z0-9])?\.[A-Za-z]{2,63}")

#: Invite emails one owner may have flows send in an hour, across all their meetings.
SHARE_MAILS_PER_OWNER_PER_HOUR = 30

SHARE_DEFAULT_TTL_SEC = 86_400                  # 24h — unchanged default

SHARE_MIN_TTL_SEC = 60                          # a link nobody can redeem in time is not a share

SHARE_MAX_TTL_SEC = 30 * 24 * 60 * 60           # 30d — a capability, not a second front door

# The list lives in the meeting row's JSONB and is walked on every access check, so its length is
# a cost the OWNER pays on every read of that meeting, for ever.
SHARE_MAX_ALLOWED_EMAILS = 200


def build_router(store: TranscriptStore, *, log_event: Callable[..., dict], reader_email: Optional[Callable] = None) -> APIRouter:
    """The routes. Mounted before the other meeting routes: `{id}/viewers/{person}` has the length of `{platform}/{native}/docs`."""
    router = APIRouter()

    # --- The OWNER's side of a share: who can read this meeting, and taking it back.
    #
    # Minting and redeeming existed; seeing who holds the capability and revoking it did not, so a
    # share was a one-way door. These four routes are owner-scoped by ROW id exactly like the mint
    # above — a row that is not the caller's 404s like an unknown one — and the rule they apply is
    # `share_access` (pure, shared with the fake store). Removing someone takes their id out of
    # `transcript_viewers`, the set every read path consults: REST reads refuse them at once, and the
    # two live paths (agent-api's SSE, the gateway `/ws`) re-check access while open and end the
    # stream. REGISTERED BEFORE THE PAIR ROUTES: `PATCH /meetings/{meeting_id}/access` has the same
    # segment count as `PATCH /meetings/{platform}/{native_meeting_id}`, which would otherwise
    # swallow it (platform="7", native="access") and answer 404. ---
    @router.get("/meetings/{meeting_id}/access", dependencies=[Depends(require_person)])
    async def get_share_access(meeting_id: int, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        view = await store.get_share_access(user_id, meeting_id)
        if view is None:
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        # ONE-TIME BACKFILL. A reader who redeemed before the roster existed has no address here;
        # name them from identity, once, so the owner sees a person, the invite they used stops
        # reading "pending", and removing them withdraws it. A failed lookup leaves the id listed.
        unnamed = [p["user_id"] for p in view.get("people", []) if not p.get("email")]
        lookup = reader_email if reader_email is not None else _reader_directory.from_env()
        if unnamed and lookup is not None:
            emails = {}
            for uid in unnamed[:_reader_directory.MAX_LOOKUPS]:
                email = await lookup(uid)
                if email:
                    emails[uid] = email
            if emails:
                view = await store.backfill_share_roster(user_id, meeting_id, emails) or view
                log_event("meeting_share_roster_backfilled", audience="system",
                          span="meetings.share.backfill", user_id=user_id,
                          meeting_id=str(meeting_id), fields={"named": len(emails),
                                                              "unnamed": len(unnamed)})
        return JSONResponse(content=view)

    @router.patch("/meetings/{meeting_id}/access", dependencies=[Depends(require_person)])
    async def set_share_access(meeting_id: int, request: Request,
                               x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        recording = payload.get("recording") if isinstance(payload, dict) else None
        if not isinstance(recording, bool):
            raise HTTPException(status_code=422, detail="'recording' must be true or false")
        view = await store.set_share_settings(user_id, meeting_id, recording=recording)
        if view is None:
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        log_event("meeting_share_settings_changed", audience="user", span="meetings.share.settings",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"recording": recording})
        return JSONResponse(content=view)

    @router.delete("/meetings/{meeting_id}/share/{grant_id}", dependencies=[Depends(require_person)])
    async def revoke_share_grant(meeting_id: int, grant_id: str,
                                 x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        view = await store.revoke_share_grant(user_id, meeting_id, grant_id)
        if view is None:
            raise HTTPException(status_code=404, detail="No such share on this meeting")
        log_event("transcript_share_revoked", audience="user", span="meetings.share.revoke",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"grant_id": grant_id})
        return JSONResponse(content=view)

    @router.delete("/meetings/{meeting_id}/viewers/{viewer_id}", dependencies=[Depends(require_person)])
    async def remove_share_viewer(meeting_id: int, viewer_id: int,
                                  x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        view = await store.remove_share_viewer(user_id, meeting_id, viewer_id)
        if view is None:
            raise HTTPException(status_code=404, detail="That person does not have access to this meeting")
        log_event("meeting_share_viewer_removed", audience="user", span="meetings.share.remove",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"viewer_id": viewer_id})
        return JSONResponse(content=view)

    # --- POST /meetings/{platform}/{native_meeting_id}/workspace → BIND the meeting to a shared workspace
    # (meetings.data.workspace_id). Owner-scoped. Members of that workspace can then subscribe to this
    # meeting's live transcript feed (authorize_subscribe branch b). Many meetings → one workspace. ---
    @router.post("/meetings/{platform}/{native_meeting_id}/workspace", dependencies=[Depends(require_person)])
    async def bind_workspace(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        workspace_id = str(payload.get("workspace_id", "")).strip() if isinstance(payload, dict) else ""
        if not workspace_id:
            raise HTTPException(status_code=422, detail="'workspace_id' is required")
        require_writable(workspace_id, request.headers)
        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        bound = await store.bind_workspace(user_id, platform, native_meeting_id, workspace_id, meeting_id=meeting_id)
        if bound is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        log_event(
            "meeting_workspace_bound", audience="user", span="meetings.workspace.bind",
            user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
            fields={"workspace_id": workspace_id},
        )
        return JSONResponse(content={"workspace_id": bound})

    def _share_payload(payload) -> "tuple[str, list, int]":
        """mode | allowed_emails | ttl out of a share-mint body, defaulted and VALIDATED the same
        way for both address shapes.

        `restricted` + allowed_emails is what makes a forwarded mail grant nothing — and that is
        exactly why `mode` has to be checked against the closed set. `validate_transcript_grant`
        gates on `mode == "restricted"` and nothing else, so ANY other string — `"Restricted"`,
        `"restrcted"`, `""` — is stored verbatim and read back as an OPEN share. A typo in a caller
        minted a link anyone authenticated could redeem, silently, while the caller believed they
        had restricted it. Refusing an unknown mode is the whole fix; the caller finds out at mint
        time instead of the recipient finding out later.

        The other two are denial-of-service shaped rather than disclosure shaped, and both used to
        be unbounded: a non-numeric `expires_in_sec` raised inside `int()` and became a 500 (an
        unhandled exception on a public route), and neither the TTL nor `allowed_emails` had a
        ceiling, so one request could plant a share lasting a century or a JSONB grant with a
        million addresses in it — on the meeting row every read of that meeting loads."""
        if not isinstance(payload, dict):
            payload = {}

        mode = str(payload.get("mode", "open")).strip() or "open"
        if mode not in SHARE_MODES:
            raise HTTPException(
                status_code=422,
                detail=f"'mode' must be one of {sorted(SHARE_MODES)} — got {mode!r}",
            )

        emails = payload.get("allowed_emails")
        if emails is None or emails == "":
            emails = []
        if not isinstance(emails, list):
            raise HTTPException(status_code=422, detail="'allowed_emails' must be a list")
        if len(emails) > SHARE_MAX_ALLOWED_EMAILS:
            raise HTTPException(
                status_code=422,
                detail=(f"'allowed_emails' holds {len(emails)} entries; the maximum is "
                        f"{SHARE_MAX_ALLOWED_EMAILS} — the list is stored on the meeting row and "
                        "read back on every access check"),
            )
        emails = [str(e).strip() for e in emails if str(e).strip()]
        # ONE ADDRESS PER ENTRY: an entry is matched against a verified address and may be
        # the recipient of a mail, so a value that could expand into several recipients — a comma,
        # a semicolon, whitespace, angle brackets, a control character — is refused, not stored.
        bad = [e for e in emails if not _ONE_ADDRESS.fullmatch(e)]
        if bad:
            raise HTTPException(status_code=422,
                                detail=f"'allowed_emails' entries must each be one address — refused {bad[0]!r}")

        raw_ttl = payload.get("expires_in_sec", SHARE_DEFAULT_TTL_SEC)
        if raw_ttl in (None, ""):
            raw_ttl = SHARE_DEFAULT_TTL_SEC
        if isinstance(raw_ttl, bool):    # `True` is an int in python and is not a duration
            raise HTTPException(status_code=422, detail="'expires_in_sec' must be a number")
        try:
            ttl = int(raw_ttl)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="'expires_in_sec' must be a number")
        # CLAMPED, not refused: an out-of-range TTL is a caller asking for something we will not
        # give, not a malformed request, and the safe direction is the shorter link. The floor
        # keeps a share usable long enough to be redeemed at all.
        ttl = max(SHARE_MIN_TTL_SEC, min(ttl, SHARE_MAX_TTL_SEC))
        return mode, emails, ttl

    # --- POST /meetings/{meeting_id}/share → the SAME mint, addressed by the ROW's primary key.
    #
    # Why it exists: the (platform, native) pair is not an identity. A meeting planned from an invite
    # whose url matched no platform lands as platform='unknown' with an EMPTY platform_specific_id —
    # no pair addresses it, so the pair-keyed mint below answers 404 and every attendee mail for that
    # meeting went out with no capability at all. The row id always exists.
    #
    # Route ordering / shadowing: this path is THREE segments (`meetings/{id}/share`) and the pair
    # route is FOUR — Starlette compiles a full-path regex per route, so on segment count alone
    # neither can swallow the other, the same property the gateway's by-row-id notes rely on. The
    # `meeting_id: int` annotation is belt-and-braces: a non-numeric id is refused by validation here
    # rather than being resolved as some other kind of name. Registered BEFORE the pair route anyway,
    # matching the `by-id` precedent at the top of this file.
    #
    # Owner-scoped: a row that is not the caller's 404s exactly like an unknown one. Minting a
    # capability is an owner act, and a share route that distinguished the two would leak existence.
    @router.post("/meetings/{meeting_id}/share", dependencies=[Depends(require_person)])
    async def mint_transcript_share_by_id(
        meeting_id: int,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        mode, emails, ttl = _share_payload(payload)
        notify = notify_payload(payload, mode, emails)
        if notify:
            # THE HOURLY CAP is checked before anything is minted, so a refusal changes nothing.
            since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
            if await store.count_share_mails_since(user_id, since) >= SHARE_MAILS_PER_OWNER_PER_HOUR:
                raise HTTPException(status_code=429, detail=(
                    f"You have sent {SHARE_MAILS_PER_OWNER_PER_HOUR} invite emails in the last hour. "
                    "Copy the link instead, or try again later."))
        minted = await store.mint_transcript_share_by_id(
            user_id, meeting_id, mode=mode, allowed_emails=emails, expires_in_sec=ttl,
        )
        if minted is None:
            log_event(
                "transcript_share_mint_failed", audience="system", level="warning",
                span="meetings.transcript.share", user_id=user_id, meeting_id=str(meeting_id),
                fields={"mode": mode, "reason": "no such meeting for this owner"},
            )
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        log_event("transcript_share_minted", audience="user", span="meetings.transcript.share",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"mode": mode, "by": "row_id"})
        if notify:
            minted["notified"] = await mail_the_invite(store, log_event, user_id, meeting_id, minted, emails[0], request)
        return JSONResponse(content=minted)

    # --- POST /meetings/{platform}/{native_meeting_id}/share → mint an INDEPENDENT transcript share link
    # (capability token). Owner-scoped. open|restricted(+allowed_emails), TTL. The token is returned ONCE
    # (only its hash is stored). Redeemed at POST /transcripts/share/accept — NO workspace involved.
    # Kept for 0.10 clients and the /transcripts/{platform}/{native}/share alias; new callers use the
    # by-row-id route above, which can address rows this one cannot. ---
    @router.post("/meetings/{platform}/{native_meeting_id}/share", dependencies=[Depends(require_person)])
    async def mint_transcript_share(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        mode, emails, ttl = _share_payload(payload)
        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        if meeting_id is None:
            minted = await store.mint_transcript_share(
                user_id, platform, native_meeting_id, mode=mode, allowed_emails=emails, expires_in_sec=ttl,
            )
        else:
            minted = await store.mint_transcript_share_by_id(
                user_id, meeting_id, mode=mode, allowed_emails=emails, expires_in_sec=ttl,
            )
        if minted is None:
            log_event(
                "transcript_share_mint_failed", audience="system", level="warning",
                span="meetings.transcript.share", user_id=user_id,
                meeting_id=f"{platform}/{native_meeting_id}",
                fields={"mode": mode, "reason": "no meeting addressed by this (platform, native) pair"},
            )
            raise HTTPException(status_code=404, detail=f"Meeting not found for {platform}/{native_meeting_id}")
        log_event("transcript_share_minted", audience="user", span="meetings.transcript.share",
                  user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
                  fields={"mode": mode, "by": "pair"})
        return JSONResponse(content=minted)

    # --- POST /transcripts/share/accept → redeem a transcript share token (any authenticated user) →
    # subscribe access to that meeting's live feed. Token carries the meeting; NO workspace. ---
    @router.post("/transcripts/share/accept")
    async def accept_transcript_share(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        x_user_email: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        token = str(payload.get("token", "")).strip() if isinstance(payload, dict) else ""
        if not token:
            raise HTTPException(status_code=422, detail="'token' is required")
        result = await store.redeem_transcript_share(user_id, x_user_email, token)
        if result is None:
            raise HTTPException(status_code=404, detail="invalid or unknown share token")
        if result.get("error"):
            code = 403 if result["error"] in ("not_allowed", "revoked", "expired") else 400
            raise HTTPException(status_code=code, detail=result["error"])
        await read_log.note_read(request, read_log.SHARE_LINK, read_log.What(int(result["meeting_id"])))
        log_event("transcript_share_accepted", audience="user", span="meetings.transcript.accept",
                  user_id=user_id, meeting_id=str(result.get("meeting_id")), fields={})
        return JSONResponse(content=result)

    return router
