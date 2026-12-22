"""declared_call.keep over a list whose items lack different paths (29 Nov 2026: a meetings.list load wrote 0 rows).

Before: take() dropped the items that lacked a path, so each kept path gave a list of another length; merge() then kept only the
later list (every other field lost) or, when two lengths happened to match, joined fields of DIFFERENT items by position. Now an
item lacking a path keeps its place as {}, and every field stays on its own item."""
from credential_broker.declared_call import keep

MEETINGS_LIST = ["meetings.id", "meetings.platform", "meetings.native_meeting_id", "meetings.constructed_meeting_url",
                 "meetings.status", "meetings.start_time", "meetings.end_time", "meetings.created_at", "meetings.updated_at",
                 "meetings.data.name", "meetings.data.title", "meetings.data.participants", "meetings.data.languages",
                 "has_more", "meetings.user_id", "meetings.shared"]   # the live Connection's keep


def rows(n=100):
    """production-shaped rows (meeting-api v0.12.27 list _row): every top-level field on every row, data keys on some only"""
    out = []
    for i in range(n):
        d = {}
        if i % 4 == 0: d["title"] = "title of %d" % i
        if i % 15 == 0: d["name"] = "name of %d" % i
        if i % 8 == 0: d["participants"] = ["p%d" % i]
        if i % 12 == 0: d["languages"] = ["en"]
        out.append({"id": i, "user_id": 23, "shared": False, "platform": "zoom", "native_meeting_id": "n%d" % i,
                    "constructed_meeting_url": None, "status": "completed", "start_time": None, "end_time": None,
                    "created_at": "c%d" % i, "updated_at": "u%d" % i, "bot_container_id": "secret", "data": dict(d, webhook_url="x")})
    return out


def test_every_row_keeps_its_own_id_and_fields():
    src = rows()
    got = keep({"meetings": src, "has_more": True}, MEETINGS_LIST)
    assert got["has_more"] is True and len(got["meetings"]) == len(src)
    for r, o in zip(src, got["meetings"]):
        assert o["id"] == r["id"] and o["native_meeting_id"] == "n%d" % r["id"] and o["created_at"] == "c%d" % r["id"]
        assert o.get("data", {}) == {k: v for k, v in r["data"].items() if k in ("name", "title", "participants", "languages")}
        assert "bot_container_id" not in o and "webhook_url" not in o.get("data", {})


def test_no_field_crosses_rows_when_lengths_match():
    # the exact case the old merge joined across rows: row 0 has title only, row 2 has name only, two of three each
    src = [{"id": 1, "data": {"title": "T1"}}, {"id": 2, "data": {}}, {"id": 3, "data": {"name": "N3"}}]
    got = keep({"meetings": src}, ["meetings.id", "meetings.data.name", "meetings.data.title"])["meetings"]
    assert got == [{"id": 1, "data": {"title": "T1"}}, {"id": 2}, {"id": 3, "data": {"name": "N3"}}]


def test_a_row_lacking_a_top_level_field_stays_in_place():
    src = [{"id": 1, "status": "a"}, {"id": 2}, {"id": 3, "status": "c"}]
    got = keep({"meetings": src}, ["meetings.id", "meetings.status"])["meetings"]
    assert got == [{"id": 1, "status": "a"}, {"id": 2}, {"id": 3, "status": "c"}]


def test_transcript_segments_keep_their_words():
    segs = [dict({"start": float(i), "end": i + 1.0, "text": "w%d" % i, "language": "en"},
                 **({"speaker": "A", "segment_id": "s%d" % i, "completed": True} if i % 3 else {})) for i in range(30)]
    paths = ["id"] + ["segments." + f for f in ("start", "end", "text", "language", "speaker", "completed",
                                                "absolute_start_time", "absolute_end_time", "segment_id")]
    got = keep({"id": 7, "segments": segs, "words_elsewhere": 1}, paths)
    assert got["id"] == 7 and "words_elsewhere" not in got
    assert [s["text"] for s in got["segments"]] == ["w%d" % i for i in range(30)]
    assert all(("speaker" in s) == bool(i % 3) for i, s in enumerate(got["segments"]))


def test_empty_list_and_absent_list():
    assert keep({"meetings": [], "has_more": False}, MEETINGS_LIST) == {"meetings": [], "has_more": False}
    assert keep({"has_more": False}, MEETINGS_LIST) == {"has_more": False}


def test_items_that_are_not_objects_keep_their_place():
    got = keep({"meetings": [{"id": 1}, "junk", None, {"id": 4}]}, ["meetings.id"])["meetings"]
    assert got == [{"id": 1}, {}, {}, {"id": 4}]


def test_a_path_ending_at_a_list_keeps_the_list_whole():
    assert keep({"a": {"tags": ["x", "y"]}}, ["a.tags"]) == {"a": {"tags": ["x", "y"]}}
