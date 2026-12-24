"""A bot's raw copy of a meeting is shown to an instance admin only, and never without a row."""
from __future__ import annotations

import asyncio

import pytest

from vexa_meeting_api.bots.bot_accounts.fakes import FakeAdminOracle
from vexa_meeting_api.machinery.read_log.tests.whole_app import MEETING, OWNER, STRANGER, World
from vexa_meeting_api.outputs.recordings.signal_tapes import SIGNAL_PROMOTED_MARKER, signal_tape_key, signal_tape_prefix

ADMIN = 1
LIST = f"/meetings/{MEETING}/signal-tapes"
SOUND = f"{LIST}/sess/captured-signal"


def _world(**kw):
    world = World(**kw)
    world.app.state.bot_accounts.admin = FakeAdminOracle({ADMIN: {"is_admin": True}})
    where = {"user_id": OWNER, "meeting_id": MEETING, "session_uid": "sess"}
    for key, body in ((signal_tape_key(**where, part="captured-signal"), b"SOUND"),
                      (signal_tape_key(**where, part="botlog", media_format="txt"), b"a log"),
                      (signal_tape_key(**where, part="stt"), b""),
                      (signal_tape_prefix(**where) + SIGNAL_PROMOTED_MARKER, b""),
                      (signal_tape_prefix(**where) + "stray.bin", b"?")):
        asyncio.run(world.storage.upload(key, body, content_type="x"))
    return world


def test_an_admin_reads_a_part_and_the_row_says_who_and_of_which_meeting():
    world = _world()
    answer = world.ask("GET", SOUND, user=ADMIN)
    assert (answer.status_code, answer.content) == (200, b"SOUND")
    assert answer.headers["content-disposition"] == 'attachment; filename="captured-signal.jsonl"'
    assert world.written() == [("raw_copy", ADMIN, MEETING, None)]
    assert world.ask("GET", f"{LIST}/sess/stt", user=ADMIN).content == b""
    assert world.ask("GET", f"{LIST}/sess/botlog", user=ADMIN).content == b"a log"
    assert len(world.written()) == 3


def test_the_list_shows_no_content_and_writes_no_row():
    world = _world()
    (tape,) = world.ask("GET", LIST, user=ADMIN).json()["tapes"]
    assert tape["promoted"] is True and tape["session_uid"] == "sess"
    assert {p["part"]: p["bytes"] for p in tape["parts"]} == {"captured-signal": 5, "botlog": 5, "stt": 0}
    assert world.written() == []


@pytest.mark.parametrize("user", (OWNER, STRANGER))
def test_nobody_else_reads_one_the_meetings_owner_neither(user):
    world = _world()
    for path in (LIST, SOUND, f"{LIST}/sess/nothing"):
        assert world.ask("GET", path, user=user).status_code == 403
    assert world.written() == []


@pytest.mark.parametrize("path", (f"{LIST}/sess/PROMOTED", f"{LIST}/sess/stray.bin", f"{LIST}/other/stt",
                                  f"{LIST}/sess/captions", "/meetings/999/signal-tapes/sess/stt"))
def test_what_is_no_part_is_not_found_and_writes_no_row(path):
    world = _world()
    assert world.ask("GET", path, user=ADMIN).status_code == 404
    assert world.written() == []


@pytest.mark.parametrize("kw", ({"enabled": False}, {"read_log": False}))
def test_with_the_log_off_nothing_is_handed_out(kw):
    world = _world(**kw)
    answer = world.ask("GET", SOUND, user=ADMIN)
    assert (answer.status_code, answer.json()["detail"]["code"]) == (409, "read_log_off")
    assert world.ask("GET", LIST, user=ADMIN).status_code == 200


def test_a_row_that_cannot_be_written_refuses_the_copy_also_when_the_log_is_not_strict(monkeypatch):
    world = _world(strict=False)

    async def down(rows):
        raise OSError("down")
    monkeypatch.setattr(world.rows, "add", down)
    answer = world.ask("GET", SOUND, user=ADMIN)
    assert (answer.status_code, answer.json()["detail"]["code"]) == (503, "read_log_unavailable")
    assert world.ask("GET", f"/meetings/{MEETING}").status_code == 200      # every other read goes on
