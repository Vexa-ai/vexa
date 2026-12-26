"""Every route shows a stored row through one projection: its free text masked, its internal keys left out
(doors/outbound/stored_text.py, meeting/record/projection.py).

Every route of the whole app is listed here, so a new one fails ``test_every_route_is_listed`` until it
gets a case, or a line in ``NO_ROW`` saying why it has no row to show.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.doors.outbound import stored_text as st
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.meeting.record.projection import (
    OWNER_ONLY_KEYS, SENSITIVE_OMIT_KEYS, project_list_data, project_response_data,
)
from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import _SharedStore
from doubles.places import SERVICE, source_files

USER = 7
H = {"x-user-id": str(USER)}
WEBHOOK_SECRET = "planted-webhook-secret"
TECHNICAL = "runtime kernel returned 502: planted-technical"


def _planted(key):
    """A text with a credential of each shape in it, named after the key that holds it."""
    return (f"prose about {key} https://planted-cred-{key}@h.example.test/a?x=1 "
            f"redis://bot:planted-cred-{key}@redis:6379/0 https://h.example.test/cb?token=planted-cred-{key}&y=2 "
            f"eyJhbGciOiJIUzI1NiJ9.planted-cred-{key}.c2ln and more prose")


DONE, PLANNED, LIVE = 101, 102, 103                       # the seeded rows
P = "google_meet"
NATIVE = {DONE: "aaa-aaaa-aaa", PLANNED: "bbb-bbbb-bbb", LIVE: "ccc-cccc-ccc"}


def _zip(files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    return out.getvalue()


class Listening(InMemoryCommandPublisher):
    """A command bus with a bot on the other end."""

    async def publish(self, channel, message):
        await super().publish(channel, message)
        return 1


#: Every ``meeting.data`` key that holds free text -> its value around the text ``t(name)``.
FREE_TEXT = {
    "failure_reason": lambda t: t("failure_reason"),
    "auto_join_error": lambda t: t("auto_join_error"),
    "reason": lambda t: t("reason"),
    "last_error": lambda t: {"exit_code": 1, "reason": t("last_error.reason"),
                             "error_details": {"a": [{"b": t("last_error.details")}]}},
    "error_details": lambda t: {"message": t("error_details"), "deep": [[{"x": [t("error_details.deep")]}]]},
    "join_evidence": lambda t: {"detail": t("join_evidence"), "platform_response": {"body": t("join_evidence.body")}},
    "status_transition": lambda t: [{"from": "joining", "to": "failed", "reason": t("status_transition"),
                                     "error_details": t("status_transition.details")}],
    "meet_respawn": lambda t: {"state": "exhausted", "attempts": [{"refused": True, "detail": t("meet_respawn")}]},
    "bot_logs": lambda t: ["line one", t("bot_logs")],
    "stt_fault": lambda t: {"message": t("stt_fault"), "token": "planted-cred-by-name"},
    "recording_fault": lambda t: {"kind": "start_failed", "detail": t("recording_fault")},
    "completion_history": lambda t: [{"failure_reason": t("history"), "reason": t("history.reason"),
                                      "last_error": {"reason": t("history.last_error")}}],
}


#: Marks of a start and a stop on the row, for the sweeps alone.
MARKS = ("workload_left", "start_heard", "stop_requested_at", "bot_wrote_at")


def _data(text=_planted):
    return {
        "title": "planted title", **{k: make(text) for k, make in FREE_TEXT.items()},
        **{k: f"planted-mark {k}" for k in MARKS}, "webhook_secret": WEBHOOK_SECRET, "webhook_url": "https://hooks.example.test",
        "scheduled_at": "2026-07-08T15:00:00+00:00", "attendees": [{"email": "a@example.test"}],
        "docs": [{"path": "a.md"}], "transcript_viewers": [9], "workspace_id": "w1",
        "recordings": [{"id": 5, "meeting_id": DONE, "status": "completed", "media_files": []}],
    }


class World:
    def __init__(self, text=_planted):
        self.store, self.repo = _SharedStore(), InMemoryMeetingRepo()
        for mid, status in ((DONE, "completed"), (PLANNED, "scheduled"), (LIVE, "active")):
            self.store.seed_meeting(user_id=USER, platform=P, native_meeting_id=NATIVE[mid], meeting_id=mid,
                                    status=status, data=_data(text), bot_container_id=f"mtg-{mid}-x",
                                    end_time="2026-06-20T10:00:00Z" if status == "completed" else None,
                                    segments=[{"segment_id": "s1", "start": 0.0, "end": 1.0, "text": "hello",
                                               "speaker": "Ann", "language": "en", "completed": True}])
            self.store._meetings[mid].update(id=mid, platform_specific_id=NATIVE[mid])
        self.repo._meetings = self.store._meetings          # one table, two ports
        self.repo._next_id = 10_000
        for mid in NATIVE:
            self.repo.sessions.append({"meeting_id": mid, "session_uid": f"sess-{mid}"})
        recordings = InMemoryRecordingRepo()
        recordings.seed(meeting_id=DONE, user_id=USER, session_uid=f"sess-{DONE}", data=_data(text))
        recordings._meetings[DONE]["recordings"] = _data()["recordings"]
        self.app = create_app(transcript_store=self.store, meeting_repo=self.repo, runtime=FakeRuntimeClient(),
                              command_publisher=Listening(), recording_repo=recordings, token_secret="s", open_callbacks=True)
        self.client = TestClient(self.app)


#: (method, route) → [(path, the rest of the request, what the answer is), …]. Each one answers 2xx and
#: each reads or writes a seeded row.
BY_ID, PAIR = f"/meetings/{DONE}", f"/meetings/{P}/{NATIVE[DONE]}"
PARTS = _zip({"workspace/a.md": b"hello"})
NOTE = {"json": {"title": "planted title", "metadata": {"k": "v"}}}
CASES = {
    ("GET", "/meetings"): [("/meetings", {}), ("/meetings?limit=1", {})],
    ("GET", "/bots"): [("/bots", {})],
    ("GET", "/bots/status"): [("/bots/status", {})],
    ("GET", "/meetings/{meeting_id}"): [(f"/meetings/{m}", {}) for m in NATIVE],
    ("POST", "/meetings"): [("/meetings", {"json": {"title": "planted title"}})],
    ("PATCH", "/meetings/{meeting_id}"): [(f"/meetings/{PLANNED}", {"json": {"title": "planted title"}})],
    ("PATCH", "/meetings/{platform}/{native_meeting_id}"): [
        (f"/meetings/{P}/{NATIVE[PLANNED]}", {"json": {"title": "planted title"}})],
    ("POST", "/meetings/{meeting_id}/annotate"): [(BY_ID + "/annotate", NOTE)],
    ("POST", "/meetings/{platform}/{native_meeting_id}/annotate"): [(PAIR + "/annotate", NOTE)],
    ("POST", "/bots"): [
        ("/bots", {"json": {"platform": P, "native_meeting_id": NATIVE[PLANNED], "transcribe_enabled": False}}),
        ("/bots", {"json": {"platform": P, "native_meeting_id": NATIVE[DONE], "transcribe_enabled": False,
                            "continue_meeting": True}})],
    ("DELETE", "/bots/{platform}/{native_meeting_id}"): [(f"/bots/{P}/{NATIVE[LIVE]}", {})],
    ("PUT", "/bots/{platform}/{native_meeting_id}/config"): [
        (f"/bots/{P}/{NATIVE[LIVE]}/config", {"json": {"language": "en"}})],
    ("GET", "/bots/{platform}/{native_meeting_id}/chat"): [(f"/bots/{P}/{NATIVE[DONE]}/chat", {})],
    ("GET", "/transcripts/by-id/{meeting_id}"): [(f"/transcripts/by-id/{DONE}", {})],
    ("GET", "/transcripts/search"): [("/transcripts/search?q=hello", {})],
    ("GET", "/transcripts/{platform}/{native_meeting_id}"): [(f"/transcripts/{P}/{NATIVE[DONE]}", {})],
    ("GET", "/transcripts/{platform}/{native_meeting_id}/signal"): [
        (f"/transcripts/{P}/{NATIVE[DONE]}/signal", {})],
    ("GET", "/meetings/{meeting_id}/access"): [(BY_ID + "/access", {})],
    ("PATCH", "/meetings/{meeting_id}/access"): [(BY_ID + "/access", {"json": {"recording": True}})],
    ("DELETE", "/meetings/{meeting_id}/share/{grant_id}"): [(BY_ID + "/share/{grant}", {})],
    ("DELETE", "/meetings/{meeting_id}/viewers/{viewer_id}"): [(BY_ID + "/viewers/9", {})],
    ("GET", "/meetings/{meeting_id}/ics"): [
        (f"/meetings/{PLANNED}/ics", {"headers": {**H, "x-user-features": "rooms"}})],
    ("DELETE", "/meetings/{meeting_id}"): [(f"/meetings/{PLANNED}", {})],
    ("DELETE", "/meetings/{platform}/{native_meeting_id}"): [(f"/meetings/{P}/{NATIVE[PLANNED]}", {})],
    ("GET", "/meetings/{platform}/{native_meeting_id}/participants"): [(PAIR + "/participants", {})],
    ("POST", "/meetings/{platform}/{native_meeting_id}/workspace"): [
        (PAIR + "/workspace", {"json": {"workspace_id": "w1"}, "headers": {**H, "x-user-workspaces": "w1",
                                                                          "x-user-writable-workspaces": "w1"}})],
    ("POST", "/meetings/{meeting_id}/transcript-import"): [
        (f"/meetings/{PLANNED}/transcript-import",
         {"json": {"started_at": "2026-07-08T15:00:00Z", "segments": [{"start": 0, "end": 1, "text": "hi", "speaker": "Ann"}]}})],
    ("POST", "/meetings/{meeting_id}/share"): [(BY_ID + "/share", {"json": {}})],
    ("POST", "/meetings/{platform}/{native_meeting_id}/share"): [(PAIR + "/share", {"json": {}})],
    ("POST", "/transcripts/share/accept"): [
        ("/transcripts/share/accept", {"json": {"token": "{token}"}, "headers": {"x-user-id": "9"}})],
    ("POST", "/meetings/{platform}/{native_meeting_id}/docs"): [(PAIR + "/docs", {"json": {"path": "b.md", "workspace": "w1"}})],
    ("DELETE", "/meetings/{platform}/{native_meeting_id}/docs"): [(PAIR + "/docs?path=a.md", {})],
    ("PUT", "/meetings/{platform}/{native_meeting_id}/intent"): [
        (f"/meetings/{P}/{NATIVE[PLANNED]}/intent", {"json": {"intent": "idle"}})],
    ("POST", "/ws/authorize-subscribe"): [
        ("/ws/authorize-subscribe", {"json": {"meetings": [{"platform": P, "native_meeting_id": NATIVE[DONE]}]}})],
    ("GET", "/meetings/{meeting_id}/export"): [(BY_ID + "/export", {})],
    ("POST", "/meetings/{meeting_id}/export"): [(BY_ID + "/export", {"content": PARTS})],
    ("GET", "/recordings"): [("/recordings", {})],
    ("GET", "/recordings/{recording_id}"): [("/recordings/5", {})],
}

#: The routes that show nothing of a meeting row, and what they answer instead.
_ACCOUNT, _DOOR = "a saved browser account or its session", "a bot or the runtime calls it; an acknowledgement"
_CALL = "a call's room on the LiveKit server, or the caller's own server at the broker: no meeting row"
NO_ROW = {
    ("GET", "/health"): "the service's own state",
    ("GET", "/ready"): "whether the database answers",
    ("GET", "/metrics"): "the service's own counters",
    ("GET", "/.well-known/mcp-tools.json"): "a fixed manifest",
    ("GET", "/webhooks/deliveries"): "the delivery ledger: event, status and attempt, no payload",
    ("GET", "/meetings/completion-summary"): "counts of statuses and reasons",
    ("GET", "/transcription/languages"): "the backend's languages",
    ("GET", "/meetings/{meeting_id}/signal-tapes"): "names, sizes and times of stored files; no row's data",
    ("PUT", "/meetings/{meeting_id}/signal-tapes/{session_uid}/mark"): "why a stored file is kept and until when",
    ("DELETE", "/meetings/{meeting_id}/signal-tapes/{session_uid}/mark"): "that it is kept no longer",
    ("GET", "/meetings/{meeting_id}/signal-tapes/{session_uid}/{part}"): "a stored file as the bot wrote it",
    ("POST", "/internal/recordings/signal/settle"): _DOOR,
    ("GET", "/read-log"): "numbers of readers and meetings, and times; no text of a row",
    ("GET", "/link/events"): "redis stream events",
    ("GET", "/retention-policies"): "the caller's own policies; no meeting",
    ("PUT", "/retention-policies/{scope}/{target}"): "the policy just set",
    ("DELETE", "/retention-policies/{scope}/{target}"): "the policy just removed",
    ("GET", "/legal-holds"): "the holds: scope, target and who set them; no meeting",
    ("POST", "/legal-holds"): "the hold just set",
    ("DELETE", "/legal-holds/{hold_id}"): "the hold just lifted",
    ("GET", "/user/calendar/sync"): "the calendar's sync stamp",
    ("POST", "/user/calendar/sync"): "the calendar's sync stamp",
    ("GET", "/user/calendars/{calendar_id}/sync"): "the calendar's sync stamp",
    ("POST", "/user/calendars/{calendar_id}/sync"): "the calendar's sync stamp",
    ("POST", "/meetings/calendar-sync"): "ids and counts of what the caller's own feed changed",
    ("POST", "/meetings/upload"): "the meeting just made of the caller's own upload; no earlier row",
    ("POST", "/meetings/{meeting_id}/transcribe"): "how much of the caller's own recording was transcribed; no row",
    ("POST", "/meetings/{meeting_id}/speakers/erase"): "counts of what was taken out, and names of fields that stay",
    ("POST", "/meetings/import"): "a preview of the uploaded file, or the new meeting's id",
    ("POST", "/bots/{platform}/{native_meeting_id}/speak"): "the request's id; the bot speaks it later",
    ("DELETE", "/bots/{platform}/{native_meeting_id}/speak"): "how many bots the stop reached",
    ("POST", "/bots/{platform}/{native_meeting_id}/chat"): "the request's id; the bot answers it later",
    ("GET", "/bots/{platform}/{native_meeting_id}/chat/{request_id}"): "what the bot answered, from redis",
    ("POST", "/meetings/upload"): "the row it has just made: the title and names in this request and a deadline",
    ("POST", "/meetings/{meeting_id}/transcribe"): "how many segments were stored, and the language",
    ("POST", "/meetings/voice_note/{native_meeting_id}/voices"): "counts of the caller's own note's voices and lines",
    ("PUT", "/meetings/voice_note/{native_meeting_id}/voices/{voice}"): "the caller's own note's voices: state and names",
    ("DELETE", "/meetings/voice_note/{native_meeting_id}/voices"): "the caller's own note's voices: withdrawn, and a count",
    ("DELETE", "/recordings/{recording_id}"): "a deletion's outcome",
    ("GET", "/recordings/{recording_id}/master"): "a media file's address",
    ("GET", "/recordings/{recording_id}/media/{media_file_id}/raw"): "media bytes",
    ("GET", "/recordings/{recording_id}/hls/{name}"): "media bytes",
    ("GET", "/voice-notes/{native_meeting_id}/stream"): "426, use the websocket",
    ("WS", "/voice-notes/{native_meeting_id}/stream"): "takes audio in",
    ("WS", "/jitsi-bridge/{server_id}/stream"): "takes a Jitsi server's sound in",
    ("WS", "/jitsi-bridge/{server_id}/names"): "takes the names of a Jitsi room in",
    ("POST", "/voice-notes/recorder"): "a fixed instruction to open the recorder",
    ("POST", "/internal/recordings/upload"): _DOOR,
    ("POST", "/internal/users/{user_id}/erase"): "account delete, for identity: a count, no meeting content",
    ("POST", "/internal/recordings/hls"): _DOOR,
    ("POST", "/internal/join-evidence/screenshot"): _DOOR,
    ("PUT", "/internal/browser-session/{session_uid}"): _DOOR,
    ("POST", "/bots/internal/callback/lifecycle"): _DOOR,
    ("POST", "/bots/internal/hot/launch"): "a bot asks what code to run: the operator's rollout and links, no meeting content",
    ("POST", "/runtime/callback"): _DOOR,
    ("GET", "/calls"): _CALL,
    ("GET", "/calls/server"): _CALL,
    ("PUT", "/calls/server"): _CALL,
    ("DELETE", "/calls/server"): _CALL,
    ("POST", "/calls/{room}/link"): _CALL,
    ("POST", "/calls/{room}/join"): _CALL,
    ("POST", "/calls/{room}/look"): _CALL,
    ("POST", "/calls/{room}/guest"): _CALL,
    ("POST", "/calls/{room}/choice"): _CALL,
    ("DELETE", "/calls/{room}/participants/{identity}"): _CALL,
    ("DELETE", "/calls/{room}"): _CALL,
    ("GET", "/bot-accounts"): _ACCOUNT,
    ("POST", "/bot-accounts/sessions"): _ACCOUNT,
    ("GET", "/bot-accounts/sessions/{session_id}"): _ACCOUNT,
    ("DELETE", "/bot-accounts/sessions/{session_id}"): _ACCOUNT,
    ("POST", "/bot-accounts/sessions/{session_id}/ticket"): _ACCOUNT,
    ("GET", "/bot-accounts/sessions/{session_id}/view/{path:path}"): _ACCOUNT,
    ("WS", "/bot-accounts/sessions/{session_id}/vnc"): _ACCOUNT,
    ("POST", "/bot-accounts/{account_id}/verify"): _ACCOUNT,
    ("PUT", "/bot-accounts/{account_id}/default"): _ACCOUNT,
    ("DELETE", "/bot-accounts/{account_id}"): _ACCOUNT,
    ("PUT", "/internal/bot-accounts/sessions/{session_id}/profile"): _ACCOUNT,
    ("POST", "/internal/bot-accounts/checks/{check_id}"): _ACCOUNT,
    ("GET", "/internal/browser-session-check/{check_id}"): _ACCOUNT,
    ("GET", "/internal/browser-session/{session_uid}"): _ACCOUNT,
}


def _served(app):
    """What the app serves, and every route decorator in the source: some are mounted only where a
    deployment has the feature."""
    def walk(routes):
        out = set()
        for r in routes:
            if hasattr(r, "original_router"):
                out |= walk(r.original_router.routes)
            elif isinstance(r, APIRoute):
                out |= {(m, r.path) for m in r.methods}
            elif isinstance(r, APIWebSocketRoute):
                out.add(("WS", r.path))
        return out

    found = {(m.upper().replace("WEBSOCKET", "WS"), path) for f in source_files()
             for m, path in re.findall(
                 r"@\w+\.(get|post|put|patch|delete|websocket)\(\s*\"([^\"]+)\"", f.read_text())}
    assert len(found) > 50, "the scan of the source is broken"
    return walk(app.routes) | found


def test_every_route_is_listed():
    served, listed = _served(World().app), set(CASES) | set(NO_ROW)
    assert not set(CASES) & set(NO_ROW)
    new = sorted(served - listed)
    assert not new, f"give each new route a case here, or say in NO_ROW why it shows no row: {new}"
    assert not listed - served, f"listed, but served no more: {sorted(listed - served)}"


@pytest.mark.parametrize("path", ["/meetings/upload", "/meetings/{meeting_id}/transcribe"])
def test_who_may_have_a_recording_transcribed(path):
    """A signed-in user, with a key that may send bots or read transcripts; nobody without an identity."""
    table = json.loads((SERVICE / "routes.v1.json").read_text())["routes"]
    (scopes,) = [r["scopes"] for r in table if (r["method"], r["path"]) == ("POST", path)]
    assert scopes == ["bot", "tx"]
    assert World().client.post(path.replace("{meeting_id}", str(DONE))).status_code == 401


def _text(r) -> str:
    if r.headers.get("content-type", "").startswith("application/zip"):
        z = zipfile.ZipFile(io.BytesIO(r.content))
        return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
    return r.text + json.dumps(dict(r.headers))


def _plain(text):
    assert "planted-cred" not in text and "eyJhbGci" not in text and "planted-technical" not in text
    assert WEBHOOK_SECRET not in text and "planted-mark" not in text


@pytest.mark.parametrize("stored", [_planted, lambda key: TECHNICAL], ids=["credentials", "technical"])
@pytest.mark.parametrize("route,call", [(r, c) for r, calls in CASES.items() for c in calls],
                         ids=lambda v: " ".join(v) if isinstance(v[1], str) else "")
def test_a_route_shows_the_row_projected(route, call, stored, monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "s")
    world, (path, rest) = World(stored), call
    if "{grant}" in path or "{token}" in str(rest):
        minted = world.client.post(BY_ID + "/share", headers=H, json={}).json()
        (grant,) = world.store._meetings[DONE]["data"]["share_grants"]
        path = path.replace("{grant}", str(grant.get("id")))
        rest = json.loads(json.dumps(rest).replace("{token}", str(minted.get("token"))))
    r = world.client.request(route[0], path, **{"headers": H, **rest})
    assert r.status_code < 300, (r.status_code, r.text[:300])
    text = _text(r)
    _plain(text)
    if '"failure_reason"' in text:
        assert ("prose about" if stored is _planted else "could not be started") in text
    if r.status_code != 204 and '"data"' in text:
        assert "planted title" in text


def test_another_reader_is_shown_the_same_masked_text(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "s")
    read = {}
    for (method, _), calls in CASES.items():
        for path, _ in calls if method == "GET" else ():
            r = World().client.get(path, headers={"x-user-id": "9"})
            _plain(_text(r))
            if r.status_code == 200 and "prose about" in r.text:
                read[path] = r
    assert {BY_ID, f"/transcripts/by-id/{DONE}", "/meetings"} <= set(read), sorted(read)


@pytest.mark.parametrize("key", list(FREE_TEXT))
def test_each_key_is_masked_for_every_reader_and_the_row_is_kept(key):
    data = {"title": "t", key: FREE_TEXT[key](_planted)}
    before = json.dumps(data)
    whole = {"stt_fault": 0}.get(key, before.count("prose about"))       # a transcription fault is a fixed sentence
    views = [project_response_data(data, viewer_is_owner=True), project_response_data(data, viewer_is_owner=False),
             clean_meeting_data(data)]
    if key in SENSITIVE_OMIT_KEYS:    # shown to nobody; masked all the same wherever the row's text is read
        assert views == [{"title": "t"}] * 3
        views = [st.safe_row_data(data)]
    if key in OWNER_ONLY_KEYS:        # not masked for another reader: absent
        assert views.pop(1) == {"title": "t"}
    for shown in views:
        text = json.dumps(shown)
        _plain(text)
        assert text.count("prose about") == text.count("and more prose") == whole
        assert not whole or ("h.example.test/a?x=1" in text and "redis:6379/0" in text)
    for owner in (True, False):
        _plain(json.dumps(project_list_data(data, viewer_is_owner=owner)))
    assert json.dumps(data) == before


def test_the_list_of_free_text_keys_is_whole():
    assert set(FREE_TEXT) == set(st.TEXT_KEYS)


@pytest.mark.parametrize("status,typed", [("failed", "bot.failed"), ("completed", "meeting.completed")])
@pytest.mark.parametrize("with_row", [True, False])
def test_the_webhooks_are_masked(status, typed, with_row):
    """The bot's own report carries the planted texts; both envelopes, with the row and without it."""
    repo = InMemoryMeetingRepo()
    if with_row:
        repo._meetings[LIVE] = {"id": LIVE, "user_id": USER, "platform": P, "native_meeting_id": NATIVE[LIVE],
                                "status": "joining", "data": _data(), "bot_container_id": "mtg-x"}
        repo.sessions.append({"meeting_id": LIVE, "session_uid": "sess-x"})
    app = create_app(meeting_repo=repo, runtime=FakeRuntimeClient(), open_callbacks=True)
    client = TestClient(app)
    for event in ({"status": "joining"}, {"status": "active"} if status == "completed" else None,
                  {"status": status, "exit_code": 1, "reason": _planted("event.reason"),
                   "completion_reason": "stopped" if status == "completed" else "join_failure",
                   "failure_stage": "joining" if status == "failed" else None,
                   "error_details": _planted("event.details"),
                   "bot_logs": [_planted("event.logs")]}):
        if event:
            r = client.post("/bots/internal/callback/lifecycle", json={
                "connection_id": "sess-x", "timestamp": "2026-11-02T10:00:00.000Z",
                **{k: v for k, v in event.items() if v is not None}})
            assert r.status_code == 200, r.text
    sent = [*app.state.status_change_webhooks, *app.state.typed_webhooks]
    assert typed in {e["event_type"] for e in sent} and "meeting.status_change" in {e["event_type"] for e in sent}
    for envelope in sent:
        _plain(json.dumps(envelope, default=str))
    last = [e for e in sent if e["event_type"] == "meeting.status_change"][-1]
    assert "prose about event.reason" in json.dumps(last)


def test_a_planned_meetings_answer_is_projected(monkeypatch):
    """POST /meetings echoes what the store answers."""
    world = World()
    real = world.store.create_planned_meeting

    async def planted(*a, **kw):
        return {**(await real(*a, **kw)), "data": _data()}

    monkeypatch.setattr(world.store, "create_planned_meeting", planted)
    r = world.client.post("/meetings", headers=H, json={"title": "planted title"})
    assert r.status_code < 300 and "prose about failure_reason" in r.text
    _plain(r.text)


def _announced(envelope):
    """The envelope is masked and without the row's own marks and secret; so is what a named target is sent."""
    from vexa_meeting_api.events.webhooks.system.envelope import minimal_terminal_envelope

    text = json.dumps(envelope, default=str)
    assert "prose about failure_reason" in text
    _plain(text)
    assert "meet_respawn" not in text
    _plain(json.dumps(minimal_terminal_envelope(envelope), default=str))


async def test_a_failed_row_is_announced_masked():
    from vexa_meeting_api.bots.lifecycle.system_status import announce_failures

    sent = []

    class Sink:
        def takes(self, envelope):
            sent.append(envelope)
            return False

    repo = InMemoryMeetingRepo()
    repo._meetings[LIVE] = {"id": LIVE, "user_id": USER, "platform": P, "native_meeting_id": NATIVE[LIVE], "status": "joining",
                            "data": _data(), "bot_container_id": "mtg-x"}
    await announce_failures(repo, Sink()).fail_meeting(meeting_id=LIVE, reason=_planted("failure_reason"), failure_stage="joining")
    (envelope,) = sent
    _announced(envelope)


@pytest.mark.parametrize("start", ["create_meeting_guarded", "reopen_meeting"])
async def test_the_rows_a_new_start_ends_are_announced_masked(start):
    from vexa_meeting_api.bots.lifecycle.system_status import announce_failures

    sent = []

    class Sink:
        def takes(self, envelope):
            sent.append(envelope)
            return False

    class Repo(InMemoryMeetingRepo):
        async def _started(self, **kw):
            return {"id": 1, "ended_stale": [{"id": LIVE, "user_id": USER, "platform": P, "status": "failed",
                                              "native_meeting_id": NATIVE[LIVE], "data": _data()}]}

        create_meeting_guarded = reopen_meeting = _started

    await getattr(announce_failures(Repo(), Sink()), start)()
    (envelope,) = sent
    _announced(envelope)


@pytest.mark.parametrize("path", [f"/transcripts/by-id/{DONE}", f"/transcripts/{P}/{NATIVE[DONE]}"])
def test_a_gaps_reason_is_masked(path):
    world = World()
    world.store._meetings[DONE]["data"]["transcript_gaps"] = [
        {"start": 1.0, "end": 2.0, "speaker": "Ann", "reason": _planted("gap")}, {"start": 3.0, "end": 4.0}]
    r = world.client.get(path, headers=H, params={"include_gaps": "true"})
    _plain(r.text)
    first, second = r.json()["gaps"]
    assert first["reason"].startswith("prose about gap") and first["speaker"] == "Ann" and second["reason"] == "unspecified"


#: What the bot's report puts on the row as it is, and why it is shown as it is.
AS_REPORTED = {"speaker_events": "names and times of who spoke", "bot_resources": "two numbers"}


def test_whatever_text_a_bot_reports_lands_under_a_masked_key():
    """Every field of lifecycle.v1's event, read from the contract, and one the contract does not know, with a text in it at
    any depth: a key of the row that comes to hold one is in ``TEXT_KEYS``, or is named in ``AS_REPORTED``."""
    schema = json.loads((next(p for p in Path(__file__).resolve().parents if (p / "shared" / "contracts" / "lifecycle.v1").is_dir())
                         / "shared" / "contracts" / "lifecycle.v1" / "lifecycle.schema.json").read_text())
    event = {}
    for name, field in schema["$defs"]["LifecycleEvent"]["properties"].items():
        event[name] = {"string": f"planted {name}", "integer": 1, "array": [f"planted {name}"] if "items" in field else [{"a": f"planted {name}"}],
                       "object": {"a": f"planted {name}"}}.get(field.get("type"))
    text = {"a": ["planted extra"]}
    event.update(connection_id="sess-x", status="failed", completion_reason="join_failure", failure_stage="joining",
                 timestamp="2026-11-02T10:00:00.000Z", extra=text, join_evidence=text, stt_fault=text, last_error=text,
                 recording_fault={"kind": "start_failed", "detail": "planted fault"},
                 transcript_gaps=[{"start": 1, "end": 2, "reason": "planted gap", "speaker": "planted gap"}])
    repo = InMemoryMeetingRepo()
    repo._meetings[LIVE] = {"id": LIVE, "user_id": USER, "platform": P, "native_meeting_id": NATIVE[LIVE], "status": "joining",
                            "data": {}, "bot_container_id": "mtg-x"}
    repo.sessions.append({"meeting_id": LIVE, "session_uid": "sess-x"})
    client = TestClient(create_app(meeting_repo=repo, runtime=FakeRuntimeClient(), open_callbacks=True))
    r = client.post("/bots/internal/callback/lifecycle", json={k: v for k, v in event.items() if v is not None})
    assert r.status_code == 200, r.text
    held = {k for k, v in repo._meetings[LIVE]["data"].items() if "planted" in json.dumps(v)}
    assert {"failure_reason", "bot_logs"} <= held | {"failure_reason"}, held
    new = held - set(st.TEXT_KEYS) - set(AS_REPORTED) - {"transcript_gaps"}      # masked where it is read: transcripts/gaps.py
    assert not new, f"mask each new free-text key (TEXT_KEYS), or say in AS_REPORTED why it is shown as it is: {sorted(new)}"
