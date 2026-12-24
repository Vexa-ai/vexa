"""Who may read a meeting, over the tables: share links, the access list and the workspace a meeting is bound to."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.meeting.retention.hold import LegalHoldActive, assert_not_held, leaves_workspace
from vexa_meeting_api.meeting.sharing import access_list as share_access
from vexa_meeting_api.meeting.sharing.grant import build_share_grant, secret_hash, validate_transcript_grant


def owned_by(Meeting, user_id):
    """The SQL of ``share_access.owns``: keyed to ``user_id`` and not a room's meeting."""
    from sqlalchemy import and_

    return and_(Meeting.user_id == user_id, Meeting.data[share_access.ROOM_PRINCIPAL].astext.is_(None))


def deletable(Meeting, user_id, account: bool):
    """The SQL of ``share_access.deletable``."""
    return Meeting.user_id == user_id if account else owned_by(Meeting, user_id)


class SqlShareStore:
    """The sharing part of the store. Uses the session factory of the class it is mixed into."""

    async def bind_workspace(self, user_id, platform, native_meeting_id, workspace_id, *, meeting_id=None) -> "Optional[str]":
        """OWNER-scoped: bind the meeting to a shared workspace (``data.workspace_id``) so its members can
        subscribe to the live transcript feed (authorize_subscribe branch b). Many meetings → one workspace
        (Amendment 6). Returns the bound workspace_id, or None if the caller owns no such meeting."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting).where(
                    owned_by(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                ).order_by(Meeting.created_at.desc()).limit(1).with_for_update()
            )
            if meeting_id is not None:
                stmt = stmt.where(Meeting.id == meeting_id)
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if leaves_workspace(data, workspace_id):
                await assert_not_held(db, meeting)
            data["workspace_id"] = workspace_id
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return workspace_id

    async def _mint_share_on(self, stmt, *, mode, allowed_emails, expires_in_sec) -> "Optional[dict]":
        """Mint a grant onto whichever ONE row ``stmt`` selects. The two public mints differ only in
        how they address the meeting; everything after the row is identical."""
        from sqlalchemy.orm.attributes import flag_modified

        async with self._session_factory() as db:
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            grant, secret = build_share_grant(mode, allowed_emails, expires_in_sec)
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            data["share_grants"] = list(data.get("share_grants", [])) + [grant]
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return {"id": grant["id"], "token": f"{meeting.id}.{secret}",
                    "mode": mode, "expires_at": grant["expires_at"]}

    async def mint_transcript_share(self, user_id, platform, native_meeting_id, *,
                                    mode="open", allowed_emails=None, expires_in_sec=86400) -> "Optional[dict]":
        """OWNER-scoped: mint an INDEPENDENT transcript share grant (no workspace needed). Stored in
        ``data.share_grants[]`` as {id, secret_hash, mode, allowed_emails, expires_at, revoked} — only the
        HASH, never the token. Returns {id, token, ...} ONCE (token = ``<meeting_id>.<secret>`` so redeem
        resolves the meeting). None if the caller owns no such meeting.

        Addressed by the (platform, native) PAIR, which is not a reliable identity: a row planned from
        an invite whose url no platform matched carries ``platform='unknown'`` and an EMPTY
        ``platform_specific_id``, so no pair addresses it at all, and
        an attendee mail for it would carry no token. Prefer ``mint_transcript_share_by_id``; this one
        stays because 0.10 clients and the ``/transcripts/{platform}/{native}/share`` alias call it."""
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        return await self._mint_share_on(
            select(Meeting).where(
                owned_by(Meeting, user_id), Meeting.platform == platform,
                Meeting.platform_specific_id == native_meeting_id,
            ).order_by(Meeting.created_at.desc()).limit(1).with_for_update(),
            mode=mode, allowed_emails=allowed_emails, expires_in_sec=expires_in_sec)

    async def mint_transcript_share_by_id(self, user_id, meeting_id, *,
                                          mode="open", allowed_emails=None, expires_in_sec=86400) -> "Optional[dict]":
        """OWNER-scoped mint addressed by the ROW's primary key — the identity that always exists.

        Same grant, same hash-at-rest, same one-time token shape as the pair-keyed mint above; the
        only difference is the WHERE. Scoped to ``user_id`` so a row the caller does not own is
        indistinguishable from one that does not exist (404 either way) — minting a capability is an
        owner act, and a share route that leaked existence would be worse than one that leaked
        nothing. No ``order_by``: a primary key selects exactly one row or none."""
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        return await self._mint_share_on(
            select(Meeting).where(
                Meeting.id == mid, owned_by(Meeting, user_id),
            ).limit(1).with_for_update(),
            mode=mode, allowed_emails=allowed_emails, expires_in_sec=expires_in_sec)

    async def redeem_transcript_share(self, user_id, user_email, token) -> "Optional[dict]":
        """Redeem a transcript share token (any authenticated user) → grants THIS user subscribe access to
        that meeting's live feed (adds them to ``data.transcript_viewers[]``). Token = ``<meeting_id>.<secret>``.
        Returns {meeting_id, ok} on success, {error} on an invalid/expired/not-allowed grant, or None if the
        token is malformed / the meeting is gone. Cross-user by design — the capability token IS the authz."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        if not token or "." not in token:
            return None
        mid_s, secret = token.split(".", 1)
        try:
            mid = int(mid_s)
        except ValueError:
            return None
        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == mid).with_for_update()
            )).scalars().first()
            if not meeting or not isinstance(meeting.data, dict):
                return None
            data = dict(meeting.data)
            h = secret_hash(secret)
            grant = next((g for g in data.get("share_grants", []) if g.get("secret_hash") == h), None)
            if not grant:
                return {"error": "invalid"}
            err = validate_transcript_grant(grant, user_email) or share_access.redeem_refusal(
                data, user_id, grant)
            if err:
                return {"error": err}
            share_access.record_redeem(data, user_id, user_email, grant)
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return {"meeting_id": mid, "ok": True}

    async def stamp_share_mail(self, user_id, meeting_id, grant_id) -> None:
        """OWNER-scoped: mark that an invite mail was handed over for this grant (`mailed_at`) — what
        the hourly cap counts."""
        await self._owned_row_edit(user_id, meeting_id,
                                   lambda data, m: share_access.stamp_mail(data, str(grant_id)))

    async def count_share_mails_since(self, user_id, since_iso) -> int:
        """Invite mails this owner handed over since ``since_iso``, across all their meetings. One
        indexed scan of the owner's own rows (``ix_meeting_user_created_at``); grants are few."""
        from sqlalchemy import text as sql_text

        async with self._session_factory() as db:
            n = (await db.execute(sql_text(
                "SELECT count(*) FROM meetings m, "
                "jsonb_array_elements(COALESCE(m.data->'share_grants', '[]'::jsonb)) g "
                "WHERE m.user_id = :uid AND (g->>'mailed_at') >= :since"),
                {"uid": int(user_id), "since": str(since_iso)})).scalar()
        return int(n or 0)

    async def backfill_share_roster(self, user_id, meeting_id, emails) -> "Optional[dict]":
        """OWNER-scoped, ONE-TIME per reader: name readers who redeemed before the roster existed
        (``share_access.backfill_roster``), under the row lock, and answer the access view."""
        return await self._owned_row_edit(
            user_id, meeting_id,
            lambda data, m: (share_access.backfill_roster(data, emails, owner_id=m.user_id),
                             share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id))[1])

    async def _owned_row_edit(self, user_id, meeting_id, edit, *, write: bool = True):
        """Run ``edit(data, meeting)`` on the caller's OWN row ``meeting_id`` under its row lock and
        commit. ``None`` when the row is absent or not the caller's — the two are indistinguishable,
        as on every owner-scoped share route. ``edit`` returns the response, or ``None`` for 404."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        async with self._session_factory() as db:
            stmt = select(Meeting).where(Meeting.id == mid, owned_by(Meeting, user_id)).limit(1)
            meeting = (await db.execute(stmt.with_for_update() if write else stmt)).scalars().first()
            if not meeting:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            result = edit(data, meeting)
            if result is None or not write:
                return result
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return result

    async def get_share_access(self, user_id, meeting_id) -> "Optional[dict]":
        """OWNER-scoped: who can read this meeting (``share_access.access_view``)."""
        return await self._owned_row_edit(
            user_id, meeting_id,
            lambda data, m: share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id),
            write=False)

    async def revoke_share_grant(self, user_id, meeting_id, grant_id) -> "Optional[dict]":
        """OWNER-scoped: revoke one grant and drop whoever joined through it."""
        def edit(data, m):
            if not share_access.revoke_grant(data, str(grant_id)):
                return None
            return share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id)
        return await self._owned_row_edit(user_id, meeting_id, edit)

    async def remove_share_viewer(self, user_id, meeting_id, viewer_id) -> "Optional[dict]":
        """OWNER-scoped: remove one person's access to this meeting."""
        def edit(data, m):
            if not share_access.remove_viewer(data, int(viewer_id)):
                return None
            return share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id)
        return await self._owned_row_edit(user_id, meeting_id, edit)

    async def forget_viewer(self, user_id) -> dict:
        from sqlalchemy import func, literal_column, select
        from sqlalchemy.dialects.postgresql import JSONB
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        # The expression of ix_meeting_transcript_viewers_gin, with its literal key.
        viewers = Meeting.data.op("->", return_type=JSONB)(literal_column("'transcript_viewers'"))
        shared = viewers.op("@>")(func.to_jsonb(int(user_id)))
        async with self._session_factory() as db:
            ids = (await db.execute(
                select(Meeting.id).where(shared, Meeting.user_id != user_id).order_by(Meeting.id))).scalars().all()
        done = {"left": 0, "held": 0}
        for meeting_id in ids:
            async with self._session_factory() as db:
                meeting = (await db.execute(
                    select(Meeting).where(Meeting.id == meeting_id).with_for_update())).scalars().first()
                if meeting is None:
                    continue
                try:
                    await assert_not_held(db, meeting)
                except LegalHoldActive:
                    done["held"] += 1
                    continue
                data = dict(meeting.data)
                share_access.forget_viewer(data, int(user_id))
                meeting.data = data
                flag_modified(meeting, "data")
                await db.commit()
                done["left"] += 1
        return done

    async def set_share_settings(self, user_id, meeting_id, *, recording: bool) -> "Optional[dict]":
        """OWNER-scoped: whether people this meeting is shared with may play its recording."""
        def edit(data, m):
            share_access.set_settings(data, recording=recording)
            return share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id)
        return await self._owned_row_edit(user_id, meeting_id, edit)
