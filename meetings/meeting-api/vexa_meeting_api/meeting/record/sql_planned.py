"""A planned meeting's row: made, changed, tied to a calendar, and the intent of a meeting."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.meeting.record.planned_time import keeps_the_users_choice, set_time
from vexa_meeting_api.meeting.record.room_plan import KEYS as ROOM_PLAN_KEYS
from vexa_meeting_api.meeting.retention.hold import assert_not_held, plan_loses
from vexa_meeting_api.meeting.sharing.sql import owned_by
from vexa_meeting_api.outputs.transcripts.ports import meeting_is_erased
from vexa_meeting_api.outputs.transcripts.segment_time import iso_utc


class SqlPlannedMeetings:
    """The planning part of the store. Uses the session factory of the class it is mixed into."""

    async def set_intent(self, user_id, platform, native_meeting_id, status, scheduled_at=None, *, meeting_id=None):
        """Owner-scoped atomic write of the INTENT status (``idle`` / ``scheduled``) onto the
        ``meetings.status`` column under ONE ``SELECT … FOR UPDATE`` row lock. Stamps / clears
        ``meeting.data['scheduled_at']``. Only a PLAN is written: a row a bot owns, or an ended one,
        answers ``{"error": "conflict", "status": …}`` unchanged."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    owned_by(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                )
                .order_by(Meeting.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            if meeting_id is not None:
                stmt = stmt.where(Meeting.id == meeting_id)
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            if meeting.status not in ("idle", "scheduled"):
                return {"error": "conflict", "status": meeting.status}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            prev_status = meeting.status
            prev_at = data.get("scheduled_at")
            new_at = scheduled_at if status == "scheduled" else None
            meeting.status = status
            set_time(data, new_at, by_user=True)
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            changed = (prev_status != status) or (prev_at != new_at)
            return {
                "id": meeting.id,
                "user_id": user_id,
                "platform": platform,
                "native_id": native_meeting_id,
                "status": status,
                "scheduled_at": new_at,
                "changed": changed,
            }

    @staticmethod
    def _planned_row(m) -> dict:
        """One meeting ORM row → the ``list_meetings`` dict shape (owner context: shared=False)."""
        return {
            "id": m.id,
            "user_id": m.user_id,
            "platform": m.platform,
            "native_meeting_id": m.platform_specific_id,
            "constructed_meeting_url": (m.data or {}).get("constructed_meeting_url")
            if isinstance(m.data, dict) else None,
            "status": m.status,
            "bot_container_id": m.bot_container_id,
            "start_time": iso_utc(m.start_time),
            "end_time": iso_utc(m.end_time),
            "data": m.data if isinstance(m.data, dict) else {},
            "shared": False,
            "created_at": iso_utc(m.created_at),
            "updated_at": iso_utc(m.updated_at),
        }

    async def create_planned_meeting(self, user_id, *, platform, native_meeting_id,
                                     title=None, scheduled_at=None, meeting_url=None,
                                     workspace_id=None, auto_join=True, calendar_uid=None,
                                     calendar_source=None,
                                     workspace_source=None, attendees=None,
                                     auto_join_last_attempt=None,
                                     auto_join_error=None, auto_join_waiting=None,
                                     room_plan=None, upload=None, participants=None) -> dict:
        """Insert a PLANNED row (intent status, no bot). Takes the SAME per-user advisory lock as
        ``bots.spawn``'s ``create_meeting_guarded`` so planned-create serializes with concurrent spawns
        and calendar sync; the unique partial index remains the DB-level backstop (→ duplicate).
        A calendar's event is planned once: a second non-terminal row of the same calendar and
        ``calendar_uid`` is refused as a duplicate under that lock, link or no link.

        ``auto_join_last_attempt``/``auto_join_error`` seed the row with a backoff already earned
        elsewhere — calendar sync passes them when this row replaces a terminal one the auto-join
        sweep already dispatched for, so the replacement is not due the instant it exists. Written
        in the INSERT, not patched after, so no sweep tick can see the row without them."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.exc import IntegrityError

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        data: dict = {"auto_join": bool(auto_join)}
        if title:
            data["title"] = title
        if scheduled_at:
            data["scheduled_at"] = scheduled_at
        if meeting_url:
            data["constructed_meeting_url"] = meeting_url
        if workspace_id:
            data["workspace_id"] = workspace_id
            if workspace_source:
                data["workspace_source"] = workspace_source
        if calendar_uid:
            data["calendar_uid"] = calendar_uid
        if calendar_source:
            data["calendar_sources"] = [dict(calendar_source)]
            data["calendar_connection_id"] = calendar_source["id"]
            data["calendar_name"] = calendar_source.get("name") or "Calendar"
            data["calendar_managed"] = True
        if attendees:
            data["attendees"] = attendees
        if auto_join_last_attempt:
            data["auto_join_last_attempt"] = auto_join_last_attempt
        if auto_join_error:
            data["auto_join_error"] = auto_join_error
        if auto_join_waiting:
            data["auto_join_waiting"] = auto_join_waiting
        # A ROOM'S PLANNED CALL (rooms): the room that owns it, its agenda page and the calendar
        # event that is its time's source of truth — data the owner's flows and the room read.
        for key, value in (room_plan or {}).items():
            if key in ROOM_PLAN_KEYS and value:
                data[key] = value
        if upload:
            data["upload"] = dict(upload)
        if participants:
            data["participants"] = [{"name": name} for name in participants]
        status = "scheduled" if scheduled_at else "idle"

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            if native_meeting_id is not None:
                dup = (await db.execute(
                    select(Meeting.id).where(
                        Meeting.user_id == user_id,      # the active-row index is per account, room rows too
                        Meeting.platform == platform,
                        Meeting.platform_specific_id == native_meeting_id,
                        Meeting.status.notin_(("completed", "failed")),
                    )
                )).scalars().first()
                if dup is not None:
                    return {"error": "duplicate"}
            if calendar_uid and calendar_source:
                same_event = (await db.execute(
                    select(Meeting.id).where(
                        Meeting.user_id == user_id,
                        Meeting.status.notin_(("completed", "failed")),
                        Meeting.data["calendar_uid"].astext == str(calendar_uid),
                        Meeting.data["calendar_connection_id"].astext == str(calendar_source["id"]),
                    )
                )).scalars().first()
                if same_event is not None:
                    return {"error": "duplicate"}
            m = Meeting(
                user_id=user_id, platform=platform, platform_specific_id=native_meeting_id,
                status=status, data=data,
            )
            db.add(m)
            try:
                await db.commit()
            except IntegrityError:
                await db.rollback()
                return {"error": "duplicate"}
            await db.refresh(m)
            return self._planned_row(m)

    async def attach_calendar_source(self, user_id, meeting_id, *, calendar_uid,
                                     calendar_sources=None) -> "Optional[dict]":
        """Stamp calendar IDENTITY onto a row in ANY status (the live-row adoption path).

        Deliberately narrower than ``update_planned_meeting``, which refuses an FSM-owned row: an
        imported event whose meeting is already live must attach to THAT row rather than create a
        sibling the auto-join sweep would send a second bot for. Identity keys only — status,
        ``auto_join``, ``auto_join_user_set``, ``calendar_managed`` and ``scheduled_at`` are never
        written here, so adopting a live row can never re-arm or re-dispatch it."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, owned_by(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if meeting_is_erased(data):      # ended and deleted since the sync read it: no invitation comes back
                return self._planned_row(meeting)
            if calendar_uid:
                data["calendar_uid"] = calendar_uid
            if calendar_sources:
                data["calendar_sources"] = [dict(s) for s in calendar_sources]
                primary = calendar_sources[0]
                data["calendar_connection_id"] = primary.get("id")
                data["calendar_name"] = primary.get("name") or "Calendar"
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            await db.refresh(meeting)
            return self._planned_row(meeting)

    async def update_planned_meeting(self, user_id, meeting_id, updates) -> "Optional[dict]":
        """ROW-id-addressed PATCH of a planned row (intent status only). ``updates`` carries only
        the keys the caller sent — presence means apply (None clears where documented)."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, owned_by(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ("idle", "scheduled"):
                return {"error": "conflict"}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if plan_loses(data, updates):
                await assert_not_held(db, meeting)

            if "native_meeting_id" in updates:
                new_platform = updates.get("platform") or meeting.platform
                new_native = updates["native_meeting_id"]
                if new_native is not None:
                    dup = (await db.execute(
                        select(Meeting.id).where(
                            owned_by(Meeting, user_id),
                            Meeting.platform == new_platform,
                            Meeting.platform_specific_id == new_native,
                            Meeting.status.notin_(("completed", "failed")),
                            Meeting.id != meeting_id,
                        )
                    )).scalars().first()
                    if dup is not None:
                        return {"error": "duplicate"}
                meeting.platform = new_platform
                meeting.platform_specific_id = new_native
            if "constructed_meeting_url" in updates:
                if updates["constructed_meeting_url"]:
                    data["constructed_meeting_url"] = updates["constructed_meeting_url"]
                else:
                    data.pop("constructed_meeting_url", None)
            if "title" in updates:
                if updates["title"]:
                    data["title"] = updates["title"]
                else:
                    data.pop("title", None)
            if "scheduled_at" in updates:
                set_time(data, updates["scheduled_at"], by_user=bool(updates.get("scheduled_at_user_set")))
                meeting.status = "scheduled" if updates["scheduled_at"] else "idle"
            if "workspace_id" in updates:
                if updates["workspace_id"]:
                    # an explicit bind is the USER's choice — it also lifts any series tombstone
                    data["workspace_id"] = updates["workspace_id"]
                    data["workspace_source"] = "user"
                    data.pop("workspace_unbound", None)
                else:
                    # explicit unbind tombstones the series row so sync never re-inherits it
                    data.pop("workspace_id", None)
                    data.pop("workspace_source", None)
                    if (data.get("calendar_uid")):
                        data["workspace_unbound"] = True
            if "attendees" in updates:
                if updates["attendees"]:
                    data["attendees"] = updates["attendees"]
                else:
                    data.pop("attendees", None)
            for key in ROOM_PLAN_KEYS:
                if key in updates:
                    if updates[key]:
                        data[key] = updates[key]
                    else:
                        data.pop(key, None)
            # A row whose link is set or taken off no longer waits for one, unless the same patch says so.
            if "auto_join_waiting" in updates or "native_meeting_id" in updates:
                if updates.get("auto_join_waiting"):
                    data["auto_join_waiting"] = updates["auto_join_waiting"]
                else:
                    data.pop("auto_join_waiting", None)
            if "auto_join" in updates and not keeps_the_users_choice(data, updates):
                data["auto_join"] = bool(updates["auto_join"])
            # The USER's own auto-join choice, marked so calendar sync stops deriving the flag
            # from the connected calendars' policy for this row.
            if "auto_join_user_set" in updates:
                if updates["auto_join_user_set"]:
                    data["auto_join_user_set"] = True
                else:
                    data.pop("auto_join_user_set", None)
            # The sweep's stamps for ONE occurrence — calendar sync clears them when it moves the row to another.
            for key in ("auto_join_error", "auto_join_last_attempt", "auto_join_next_retry"):
                if key in updates:
                    if updates[key]:
                        data[key] = updates[key]
                    else:
                        data.pop(key, None)
            if "calendar_uid" in updates:
                if updates["calendar_uid"]:
                    data["calendar_uid"] = updates["calendar_uid"]
                else:
                    data.pop("calendar_uid", None)
            if "calendar_sources" in updates:
                if updates["calendar_sources"]:
                    data["calendar_sources"] = updates["calendar_sources"]
                else:
                    data.pop("calendar_sources", None)
            for key in ("calendar_connection_id", "calendar_name"):
                if key in updates:
                    if updates[key]:
                        data[key] = updates[key]
                    else:
                        data.pop(key, None)
            if "calendar_managed" in updates:
                data["calendar_managed"] = bool(updates["calendar_managed"])

            meeting.data = data
            flag_modified(meeting, "data")
            try:
                await db.commit()
            except IntegrityError:
                await db.rollback()
                return {"error": "duplicate"}
            await db.refresh(meeting)
            return self._planned_row(meeting)
