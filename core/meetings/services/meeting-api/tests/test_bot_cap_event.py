"""Each POST /bots emits one bot_cap_precheck event saying whether a per-user cap arrived."""
import json

from test_max_bots import SECRET, USER, InMemoryMeetingRepo, FakeRuntimeClient, _client


def _events(capsys):
    out = capsys.readouterr().out
    return [json.loads(l) for l in out.splitlines() if l.startswith("{") and '"bot_cap_precheck"' in l]


def test_cap_event_with_and_without_header(monkeypatch, capsys):
    monkeypatch.setenv("ADMIN_TOKEN", SECRET)
    client = _client(InMemoryMeetingRepo(), FakeRuntimeClient())
    client.post("/bots", headers={"x-user-id": str(USER), "x-user-limits": "0"},
                json={"platform": "google_meet", "native_meeting_id": "m-0"})
    client.post("/bots", headers={"x-user-id": str(USER)},
                json={"platform": "google_meet", "native_meeting_id": "m-1"})
    caps = [e["fields"]["cap"] for e in _events(capsys)]
    assert caps == [0, "none"], caps
