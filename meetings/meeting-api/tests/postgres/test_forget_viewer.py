"""A deleted account leaves the sharing of other people's meetings, over a real Postgres."""
from __future__ import annotations

from tests.postgres.test_legal_hold import USER, db, every_hold, pytestmark  # noqa: F401 (the fixture and its skip)

OWNER, OTHER_READER = 70, 8


def _sharing(reader):
    return {"transcript_viewers": [reader, OTHER_READER],
            "share_viewers": [{"user_id": reader, "email": "ana@example.test"}],
            "share_grants": [{"id": "g", "mode": "restricted", "allowed_emails": ["Ana@example.test"]}]}


async def _data(db, mid):  # noqa: F811
    return (await db.sql("SELECT data FROM meetings WHERE id = :m", m=mid))[0][0]


async def test_only_the_meetings_shared_with_them_change(db):  # noqa: F811
    theirs = await db.meeting(user=OWNER, **_sharing(USER))
    other = await db.meeting(user=OWNER, **_sharing(77))   # 77 is not 7
    own = await db.meeting(**_sharing(USER))
    before = await _data(db, other), await _data(db, own)
    assert await db.store.forget_viewer(USER) == {"left": 1, "held": 0}
    data = await _data(db, theirs)
    assert "ana@" not in repr(data).lower() and data["transcript_viewers"] == [OTHER_READER]
    assert (await _data(db, other), await _data(db, own)) == before
    assert await db.words(theirs) == 1
    assert await db.store.forget_viewer(USER) == {"left": 0, "held": 0}


@every_hold
async def test_a_held_meeting_keeps_its_sharing_and_the_next_one_still_changes(db, scope, target):  # noqa: F811
    held = await db.meeting(user=OWNER, **_sharing(USER))
    free = await db.meeting(user=OWNER + 1, workspace="w2", **_sharing(USER))
    await db.hold(scope, {"account": OWNER}.get(scope) or target or held)
    assert await db.store.forget_viewer(USER) == {"left": 1, "held": 1}
    assert (await _data(db, held))["transcript_viewers"] == [USER, OTHER_READER]
    assert (await _data(db, free))["transcript_viewers"] == [OTHER_READER]
