"""A transcript line that no row can hold as it came, and what the log says of one that Postgres refuses."""
from __future__ import annotations

import pytest

from tests.postgres.test_legal_hold import db, pytestmark  # noqa: F401 — the fixture and its skip
from vexa_meeting_api.machinery.infra.logs import fault_name, fault_trace
from vexa_meeting_api.outputs.transcripts import refusals

ODD = "Ann \ud83d\x00" + "e" * 300


def _line(sid, text, speaker="Bob", **more) -> dict:
    return {"segment_id": sid, "start": 1, "end": 2, "text": text, "speaker": speaker, "language": "en", **more}


async def test_an_odd_line_is_stored_and_the_lines_beside_it_too(db):  # noqa: F811
    mid = await db.meeting(status="active")
    await db.store.upsert_segments(mid, [
        _line("odd", "good \ud83d\x00", ODD, language="l" * 40, source="s" * 40), _line("next", "до встречи 👋")])
    rows = {r[0]: r for r in await db.sql(
        "SELECT segment_id, text, speaker, language, source FROM transcriptions WHERE meeting_id = :m", m=mid)}
    assert rows["next"][1] == "до встречи 👋"
    assert rows["odd"][1] == "good ?" and rows["odd"][2].startswith("Ann ?e")
    assert (len(rows["odd"][3]), len(rows["odd"][4])) == (10, 32)


async def test_a_refusal_under_an_odd_name_is_noted_as_the_line_is_stored(db):  # noqa: F811
    mid = await db.meeting(status="active")
    await db.store.upsert_segments(mid, [_line("odd", "said before", ODD)])
    await db.store.remember_refusal(mid, ODD)
    noted = await db.store.refusals_of(mid)
    name, = noted["names"]
    assert any(refusals.folded(seen) == refusals.folded(name) for seen in noted["seen"])


async def test_the_log_of_a_refused_row_does_not_say_what_postgres_quotes(db):  # noqa: F811
    mid, words, who = await db.meeting(status="active"), "we ship on Friday", "Ann Lee"
    with pytest.raises(Exception) as refused:
        await db.sql("INSERT INTO transcriptions (meeting_id, start_time, end_time, text, speaker) "
                     "VALUES (:m, 1, NULL, :t, :who)", m=mid, t=words, who=who)
    assert words in str(refused.value.orig), "Postgres quotes the row it refused"
    assert fault_name(refused.value).endswith(" 23502")
    assert words not in fault_trace(refused.value) and who not in fault_trace(refused.value)
