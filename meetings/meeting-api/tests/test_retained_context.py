"""#861 — the roster and speaker timeline, from the bot's terminal event to the API.

Pins: persisted once, on a terminal only; contract-shaped and bounded whatever the producer sends; a
defect in it never costs the terminal; typed on the single meeting, counts on a list, nothing on a
webhook; absent when nobody recorded it. Erasure is pinned in
``test_completed_artifact_deletion``.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from doubles.public_api_contract import assert_api_conforms
from vexa_meeting_api import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.bots.lifecycle import MeetingStore
from vexa_meeting_api.bots.lifecycle.callbacks.alone import create_app as create_receiver
from vexa_meeting_api.bots.lifecycle.receiver import conforms
from vexa_meeting_api.meeting.record.retained_context import (
    MAX_BYTES, MAX_PARTICIPANTS, MAX_SPEAKER_EVENTS, join_contexts, sanitize_retained_context,
)
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data

GOLDEN = json.loads(next(
    p for p in (parent / "meetings/shared/contracts/lifecycle.v1/golden/LifecycleEvent.completed-retained-context.json"
                for parent in Path(__file__).resolve().parents) if p.exists()
).read_text(encoding="utf-8"))
CONTEXT = GOLDEN["retained_context"]
ALICE = CONTEXT["participants"][0]["participant_key"]
USER = 7


def _key(i: int) -> str:
    return f"p_{i:024x}"


def _person(i: int, name: str | None = None) -> dict:
    return {**CONTEXT["participants"][0], "participant_key": _key(i), "display_name": name or f"Person {i}"}


def _event(seq: int, **over) -> dict:
    return {**CONTEXT["speaker_events"][0], "seq": seq, **over}


def _drive(*events):
    hooks: list = []
    client = TestClient(create_receiver(store=MeetingStore(), on_status_change=hooks.append))
    out = []
    for ev in ({"connection_id": "sess-uid", "status": "joining"}, *events):
        r = client.post("/bots/internal/callback/lifecycle", json=ev)
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out, hooks


ACTIVE = {"connection_id": "sess-uid", "status": "active"}


# ── the write edge ───────────────────────────────────────────────────────────────────────────────

def test_the_terminal_event_persists_the_context_and_no_webhook_carries_it():
    out, hooks = _drive(ACTIVE, GOLDEN)
    assert out[-1]["data"]["retained_context"] == CONTEXT
    assert hooks and "Alice Example" not in json.dumps(hooks)
    assert "retained_context" not in clean_meeting_data({"retained_context": CONTEXT, "title": "t"})


def test_a_non_terminal_event_and_a_meeting_without_one_persist_nothing():
    out, _ = _drive({**ACTIVE, "retained_context": CONTEXT},
                    {k: v for k, v in GOLDEN.items() if k != "retained_context"})
    assert all("retained_context" not in (r.get("data") or {}) for r in out)


@pytest.mark.parametrize("bad", [
    "text", [], {}, {**CONTEXT, "schema_version": 2}, {**CONTEXT, "participants": None},
    {**CONTEXT, "participants": [{"participant_key": "alice@example.com", "display_name": "Alice"}]},
])
def test_an_unusable_context_is_dropped_and_the_meeting_still_completes(bad):
    out, _ = _drive(ACTIVE, {**GOLDEN, "retained_context": bad})
    assert out[-1]["data"]["completion_reason"] == "stopped"
    assert "retained_context" not in out[-1]["data"]


def test_only_the_contracts_own_keys_and_values_pass():
    raw = copy.deepcopy(CONTEXT)
    raw["meeting_url"] = "https://secret.example/join"
    raw["participants"][0].update(email="alice@example.com", platform_id="8:orgid:1", display_name=" Zoe\u0308 ")
    raw["speaker_events"][0]["text"] = "confidential"
    raw["speaker_events"] += [
        _event(2), _event(3, kind="left"), _event(4, source="guess"), _event(5, at="yesterday"),
        _event(6, at="2026-13-45T10:03:00Z"), _event(7, participant_key=_key(99)), "x",
        _event(True), _event(8, kind=["started_speaking"]), _event(9),
    ]
    clean = sanitize_retained_context(raw)
    assert clean["participants"][0]["display_name"] == "Zo\u00eb"
    assert [e["seq"] for e in clean["speaker_events"]] == [1, 2, 9]
    assert clean["speaker_events_dropped"] == 9 and clean["truncated"] is True
    text = json.dumps(clean)
    assert not any(leak in text for leak in ("secret.example", "@", "orgid", "confidential", "yesterday"))
    conforms({**GOLDEN, "retained_context": clean}, "LifecycleEvent")
    assert sanitize_retained_context(clean) == clean


def test_a_name_without_a_utf8_form_never_reaches_the_database():
    person = {**CONTEXT["participants"][0], "display_name": "Al\ud800ice\0"}
    clean = sanitize_retained_context({**CONTEXT, "participants": [person], "speaker_events": []})
    assert clean["participants"][0]["display_name"] == "Alice"


def test_the_caps_hold_whatever_the_producer_sends():
    people = [_person(i, "\u540d" * 128) for i in range(MAX_PARTICIPANTS + 1)]
    events = [_event(s, participant_key=_key(s % 7)) for s in range(1, 3001)]
    clean = sanitize_retained_context({**CONTEXT, "participants": people, "speaker_events": events})
    assert 0 < len(clean["participants"]) <= MAX_PARTICIPANTS
    assert len(clean["participants"]) + clean["participants_dropped"] == MAX_PARTICIPANTS + 1
    kept = [e["seq"] for e in clean["speaker_events"]]
    assert len(kept) <= MAX_SPEAKER_EVENTS and len(kept) + clean["speaker_events_dropped"] == 3000
    assert len(json.dumps(clean, separators=(",", ":"), ensure_ascii=False).encode()) <= MAX_BYTES
    conforms({**GOLDEN, "retained_context": clean}, "LifecycleEvent")
    small = sanitize_retained_context({**CONTEXT, "participants": people[:7], "speaker_events": events})
    kept = [e["seq"] for e in small["speaker_events"]]
    assert kept[0] == 1 and kept[-1] == 3000
    assert sum(b != a + 1 for a, b in zip(kept, kept[1:])) == 1, "one hole, in the middle"


# ── a continued meeting: one meeting, several runs ───────────────────────────────────────────────────

def _run(keys, names, at, *events):
    return {**CONTEXT, "speaker_events": list(events), "participants": [
        {**_person(k, n), "first_seen_at": f"{at}:00.000Z", "last_seen_at": f"{at}:30.000Z"} for k, n in zip(keys, names)]}


def test_a_later_run_joins_the_earlier_ones_people_and_turns():
    first = _run([1, 2], ["Alice", "Left Early"], "2026-07-28T10:00",
                 _event(1, participant_key=_key(1)), _event(2, participant_key=_key(2)))
    second = _run([8, 9], ["Alice", "Joined Late"], "2026-07-28T11:00", _event(1, participant_key=_key(8)))
    joined = join_contexts(first, second)
    assert [(p["display_name"], p["participant_key"]) for p in joined["participants"]] == [
        ("Alice", _key(8)), ("Left Early", _key(2)), ("Joined Late", _key(9))]
    assert joined["participants"][0]["first_seen_at"] == "2026-07-28T10:00:00.000Z"
    assert joined["participants"][0]["last_seen_at"] == "2026-07-28T11:00:30.000Z"
    assert [(e["seq"], e["participant_key"]) for e in joined["speaker_events"]] == [(1, _key(8)), (2, _key(2)), (3, _key(8))]
    conforms({**GOLDEN, "retained_context": joined}, "LifecycleEvent")
    assert join_contexts(joined, second) == joined, "the same run written again changes nothing"
    assert join_contexts(None, second) == second and join_contexts(first, None) == first


def test_joined_runs_stay_under_the_caps_and_are_joined_once():
    first = _run(range(256), [f"A{i}" for i in range(256)], "2026-07-28T10:00")
    second = _run(range(900, 910), [f"B{i}" for i in range(10)], "2026-07-28T11:00")
    joined = join_contexts(first, second)
    assert len(joined["participants"]) == MAX_PARTICIPANTS and joined["participants_dropped"] == 10 and joined["truncated"]
    assert join_contexts(joined, second) == joined


# ── the read edges ───────────────────────────────────────────────────────────────────────────────

def _client():
    store = InMemoryTranscriptStore()
    ids = {
        name: store.seed_meeting(user_id=USER, platform="teams", native_meeting_id=name, status="completed",
                                 data={"title": name, **data})
        for name, data in (("with", {"retained_context": CONTEXT, "transcript_viewers": [8]}), ("without", {}))
    }
    return TestClient(create_app(transcript_store=store)), ids


def test_the_single_meeting_carries_the_typed_context_once():
    client, ids = _client()
    for reader in (USER, 8):   # the owner, and somebody the transcript is shared with
        body = client.get(f"/meetings/{ids['with']}", headers={"x-user-id": str(reader)}).json()
        assert body["retained_context"] == CONTEXT and body["retained_context_status"] == "recorded"
        assert "retained_context" not in body["data"]
        assert_api_conforms("MeetingResponse", body)
    assert client.get(f"/meetings/{ids['with']}", headers={"x-user-id": "9"}).status_code == 404


def test_a_meeting_without_a_record_answers_as_before():
    client, ids = _client()
    body = client.get(f"/meetings/{ids['without']}", headers={"x-user-id": str(USER)}).json()
    assert "retained_context" not in body and "retained_context_status" not in body
    assert_api_conforms("MeetingResponse", body)


@pytest.mark.parametrize("path", ["/meetings", "/bots"])
def test_a_list_row_carries_counts_and_never_a_name(path):
    client, _ = _client()
    r = client.get(path, headers={"x-user-id": str(USER)})
    assert "Alice Example" not in r.text and ALICE not in r.text
    rows = {m["native_meeting_id"]: m for m in r.json()["meetings"]}
    assert (rows["with"]["participant_count"], rows["with"]["speaker_event_count"],
            rows["with"]["retained_context_truncated"]) == (2, 2, False)
    assert "participant_count" not in rows["without"]
