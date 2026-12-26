"""A stand-in for ``sql.SqlShareStore``: share links, access list and workspace, in memory."""
from __future__ import annotations


from vexa_meeting_api.meeting.retention.hold import leaves_workspace
from vexa_meeting_api.meeting.sharing import access_list as share_access


class InMemoryShares:
    """Uses the rows of the class it is mixed into, ``transcripts.fakes.InMemoryTranscriptStore``."""

    async def bind_workspace(self, user_id, platform, native_meeting_id, workspace_id, *, meeting_id=None):
        mid = self._find_selected(user_id, platform, native_meeting_id, meeting_id)
        if mid is None:
            return None
        if leaves_workspace(self._meetings[mid]["data"], workspace_id):
            self._assert_not_held(user_id, mid)
        self._meetings[mid]["data"]["workspace_id"] = workspace_id
        return workspace_id

    def _mint_share_on(self, mid, mode, allowed_emails, expires_in_sec):
        """The grant, once, for both address shapes — mirrors the SqlAlchemy store's ``_mint_share_on``."""
        from vexa_meeting_api.meeting.sharing.grant import build_share_grant

        if mid is None or mid not in self._meetings:
            return None
        grant, secret = build_share_grant(mode, allowed_emails, expires_in_sec)
        self._meetings[mid]["data"].setdefault("share_grants", []).append(grant)
        return {"id": grant["id"], "token": f"{mid}.{secret}",
                "mode": mode, "expires_at": grant["expires_at"]}

    async def mint_transcript_share(self, user_id, platform, native_meeting_id, *,
                                    mode="open", allowed_emails=None, expires_in_sec=86400):
        return self._mint_share_on(self._find(user_id, platform, native_meeting_id),
                                   mode, allowed_emails, expires_in_sec)

    async def mint_transcript_share_by_id(self, user_id, meeting_id, *,
                                          mode="open", allowed_emails=None, expires_in_sec=86400):
        """Owner-scoped by primary key. A row that is not this caller's reads exactly like one that
        does not exist — the store never tells a non-owner that an id is taken."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        row = self._meetings.get(mid)
        if row is None or not share_access.owns(row.get("user_id"), row.get("data"), user_id):
            return None
        return self._mint_share_on(mid, mode, allowed_emails, expires_in_sec)

    async def redeem_transcript_share(self, user_id, user_email, token):
        from vexa_meeting_api.meeting.sharing.grant import secret_hash, validate_transcript_grant
        if not token or "." not in token:
            return None
        mid_s, secret = token.split(".", 1)
        try:
            mid = int(mid_s)
        except ValueError:
            return None
        m = self._meetings.get(mid)
        if not m:
            return None
        grant = next((g for g in m["data"].get("share_grants", []) if g.get("secret_hash") == secret_hash(secret)), None)
        if not grant:
            return {"error": "invalid"}
        from vexa_meeting_api.meeting.sharing import access_list as share_access
        err = validate_transcript_grant(grant, user_email) or share_access.redeem_refusal(
            m["data"], user_id, grant)
        if err:
            return {"error": err}
        share_access.record_redeem(m["data"], user_id, user_email, grant)
        return {"meeting_id": mid, "ok": True}

    def _owned_row_edit(self, user_id, meeting_id, edit):
        """Mirror of the SqlAlchemy store's owner-scoped row edit: absent and foreign read alike."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        row = self._meetings.get(mid)
        if row is None or not share_access.owns(row.get("user_id"), row.get("data"), user_id):
            return None
        data = dict(row["data"])
        result = edit(data, mid, row["user_id"])
        if result is None:
            return None
        row["data"] = data
        return result

    async def stamp_share_mail(self, user_id, meeting_id, grant_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access
        self._owned_row_edit(user_id, meeting_id, lambda d, mid, owner: share_access.stamp_mail(d, str(grant_id)))

    async def count_share_mails_since(self, user_id, since_iso):
        n = 0
        for m in self._meetings.values():
            if m.get("user_id") != user_id:
                continue
            for g in (m.get("data") or {}).get("share_grants") or []:
                if str(g.get("mailed_at") or "") >= str(since_iso):
                    n += 1
        return n

    async def backfill_share_roster(self, user_id, meeting_id, emails):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            share_access.backfill_roster(d, emails, owner_id=owner)
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)

    async def get_share_access(self, user_id, meeting_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access
        return self._owned_row_edit(user_id, meeting_id, lambda d, mid, owner: share_access.access_view(
            d, meeting_id=mid, owner_id=owner))

    async def revoke_share_grant(self, user_id, meeting_id, grant_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            if not share_access.revoke_grant(d, str(grant_id)):
                return None
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)

    async def forget_viewer(self, user_id):
        from vexa_meeting_api.meeting.retention.hold import LegalHoldActive

        done = {"left": 0, "held": 0}
        for mid, m in self._meetings.items():
            if m.get("user_id") == user_id or user_id not in ((m.get("data") or {}).get("transcript_viewers") or []):
                continue
            try:
                self._assert_not_held(m["user_id"], mid)
            except LegalHoldActive:
                done["held"] += 1
                continue
            share_access.forget_viewer(m["data"], user_id)
            done["left"] += 1
        return done

    async def remove_share_viewer(self, user_id, meeting_id, viewer_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            if not share_access.remove_viewer(d, int(viewer_id)):
                return None
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)

    async def set_share_settings(self, user_id, meeting_id, *, recording):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            share_access.set_settings(d, recording=recording)
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)
