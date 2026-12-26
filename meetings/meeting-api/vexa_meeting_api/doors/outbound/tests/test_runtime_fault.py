"""What is told, logged and stored when a runtime call fails (runtime_fault.py), and how free text is
masked when it is shown (text_mask.py).

OFFLINE: the shipped routes, sweeps and webhooks over the real ``HttpRuntimeClient``, against a runtime
whose answers echo the whole request.
"""
from __future__ import annotations

import asyncio
import base64
import json
import ast
import random
import re
import string
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from doubles.places import source_files
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.doors.outbound import runtime_fault as rf
from vexa_meeting_api.doors.outbound import stored_text as st
from vexa_meeting_api.doors.outbound import credential_names, text_mask
from vexa_meeting_api.bots.spawn import SpawnFailed, build_router, request_bot
from vexa_meeting_api.bots.workloads.http import HttpRuntimeClient
from vexa_meeting_api.bots.spawn.auto_join.sweep import auto_join_tick
from vexa_meeting_api.bots.spawn.ports import ENDED_BY_START, MaxBotsExceeded
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.schedule.calendar_sync import parse_ics, sync_user
from vexa_meeting_api.meeting.record.projection import project_list_data, project_response_data
from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.spawn.respawn_sweep import respawn_due
from vexa_meeting_api.bots.lifecycle.reconcile.workload_probe import workload_evidence
from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher
from vexa_meeting_api.bots.lifecycle.system_status import announce_failures
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data

from tests.postgres import test_seat_count as seats
from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import _SharedStore

SECRET, USER = "test-admin-token", 7
HEADERS = {"x-user-id": str(USER)}
STT, REDIS_PW = "planted-stt", "planted-redis-pw"
REDIS_URL = f"redis://bot:{REDIS_PW}@redis:6379/0"
MARK = "kernel words"                                    # the runtime's own text
BODY = {"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}


class Runtime:
    """A runtime behind the real HTTP adapter, answering each create with ``answer(spec)``."""

    def __init__(self, answer):
        self.specs = []

        def handle(request):
            if request.method != "POST":
                return httpx.Response(500, text=f"{MARK} {json.dumps(self.specs)}")
            self.specs.append(json.loads(request.content))
            return answer(self.specs[-1])

        self.client = HttpRuntimeClient(
            httpx.AsyncClient(transport=httpx.MockTransport(handle)), "http://runtime")

    def secrets(self):
        out = {STT, REDIS_PW}
        for spec in self.specs:
            for value in spec["env"].values():
                try:
                    inv = json.loads(value)
                except ValueError:
                    continue
                if isinstance(inv, dict):
                    out |= {str(v) for k, v in inv.items()
                            if v and k in ("token", "redisUrl", "transcriptionServiceToken",
                                           "session_token", "vnc_password")}
        return out


def _echo(spec):
    return httpx.Response(502, json={"detail": f"{MARK}\n{json.dumps(spec['env'])}"})


ANSWERS = {
    "502 echoing the request": _echo,
    "400 as text": lambda s: httpx.Response(400, text=f"{MARK}\n{s}"),
    "422 echoing the body": lambda s: httpx.Response(
        422, json={"detail": [{"msg": MARK, "loc": ["body"], "input": s}]}),
    "502 in base64": lambda s: httpx.Response(502, json={"detail": MARK + " " + " ".join(
        base64.b64encode(v.encode()).decode() for v in s["env"].values())}),
    "201 dead": lambda s: httpx.Response(201, json={
        "workloadId": s["workloadId"], "state": "stopped", "stopReason": f"{MARK}\n{json.dumps(s)}"}),
}


@pytest.fixture(params=list(ANSWERS))
def runtime(request):
    return Runtime(ANSWERS[request.param])


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", STT)
    monkeypatch.setenv("REDIS_URL", REDIS_URL)


def _clean(runtime, *outlets):
    """None of these holds the runtime's words or a value of the request, in any spelling."""
    assert runtime.specs
    for outlet in outlets:
        text = outlet if isinstance(outlet, str) else json.dumps(outlet, default=str)
        assert MARK not in text, text[:300]
        for secret in runtime.secrets():
            for spelling in (secret, quote(secret, safe=""), base64.b64encode(secret.encode()).decode()):
                assert spelling not in text


def _logs(runtime, capsys, event):
    """Every log line is clean, and ``event`` is one that says what failed."""
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    _clean(runtime, *lines)
    said = next(x for x in lines if x["event"] == event)
    assert said["audience"] == "system" and said["trace_id"]
    assert said["fields"]["workload_id"] == runtime.specs[0]["workloadId"]
    assert set(said["fields"]) <= {"workload_id", "kind", "status", "error", "text_length"}
    return lines, said


# ── every outlet ────────────────────────────────────────────────────────────────────────────────

def test_post_bots_the_row_its_readers_and_the_webhook(runtime, capsys):
    repo, sent = InMemoryMeetingRepo(), []

    class Sink:
        def takes(self, envelope):
            sent.append(envelope)
            return False

    app = FastAPI()
    app.include_router(build_router(announce_failures(repo, Sink()), runtime.client))
    r = TestClient(app).post("/bots", headers=HEADERS, json=BODY)
    assert r.status_code == 502
    (row,) = repo._meetings.values()
    reference = runtime.specs[0]["workloadId"]
    assert reference in r.json()["detail"] and reference in row["data"]["failure_reason"]
    assert len(sent) == 1
    _clean(runtime, r.text, row, sent, clean_meeting_data(row["data"]),
           *(p(row["data"], viewer_is_owner=o) for p in (project_response_data, project_list_data)
             for o in (True, False)))
    _, said = _logs(runtime, capsys, "bot_spawn_failed")
    assert said["fields"]["error"] == "SpawnFailed" and said["fields"]["status"] in (201, 400, 422, 502)
    assert said["fields"]["kind"] in rf.SENTENCES and said["fields"]["text_length"] > len(MARK)


async def test_auto_join_error_its_log_and_the_row_calendar_sync_copies_it_to(runtime, capsys):
    from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import START, _event, _ics, _storm_rig

    store, repo, _ = _storm_rig()
    ics = _ics(_event(start="20260708T150000Z"))
    await sync_user(store, USER, parse_ics(ics, now=START))
    published = []

    async def publish(*a, **kw):
        published.append([a, kw])

    counters = await auto_join_tick(repo, runtime.client, now=START,
                                    token_secret=SECRET, redis_url=REDIS_URL, allow_uncapped=True,
                                    publish_status=publish)
    assert counters["errors"] == 1
    (first,) = store._meetings.values()
    assert runtime.specs[0]["workloadId"] in first["data"]["auto_join_error"]
    await sync_user(store, USER, parse_ics(ics, now=START + timedelta(seconds=10)))
    assert len([m for m in store._meetings.values() if "Reference" in m["data"].get("auto_join_error", "")]) == 2
    _clean(runtime, published, *store._meetings.values())
    lines, _ = _logs(runtime, capsys, "bot_spawn_failed")
    assert [x["audience"] for x in lines if x["event"] == "auto_join_failed"] == ["user"]


async def test_the_next_pod_of_a_refused_meet_bot(runtime, capsys):
    repo = InMemoryMeetingRepo()
    meeting = await request_bot(repo, FakeRuntimeClient(), user_id=USER, platform="google_meet",
                                native_meeting_id="abc-defg-hij", redis_url=REDIS_URL, token_secret=SECRET)
    sid = repo.sessions[-1]["session_uid"]
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo, runtime=runtime.client,
                                   command_publisher=InMemoryCommandPublisher()))
    reason = "google_meet_join_refused: CreateMeetingDevice answered HTTP 403"
    for event in ({"status": "joining"},
                  {"status": "failed", "exit_code": 1, "failure_stage": "joining", "reason": reason,
                   "completion_reason": "awaiting_admission_rejected",
                   "join_evidence": {"reason": "awaiting_admission_rejected", "source": "bot",
                                     "attribution": "platform_policy", "stage": "joining",
                                     "detail": reason, "node": "node-a"}}):
        client.post("/bots/internal/callback/lifecycle",
                    json={"connection_id": sid, "timestamp": "2026-11-02T10:00:00.000Z", **event})
    await respawn_due(repo, runtime.client, token_secret=SECRET, redis_url=REDIS_URL,
                                   now=datetime.now(timezone.utc) + timedelta(seconds=120))
    row = repo._meetings[meeting["id"]]
    assert row["status"] == "failed"
    _clean(runtime, row)
    lines, _ = _logs(runtime, capsys, "bot_spawn_failed")
    assert [x["audience"] for x in lines if x["event"] == "meet_respawn_spawn_failed"] == ["user"]


async def test_a_next_pod_stopped_by_an_error_of_ours_says_an_internal_error(monkeypatch, capsys):
    from vexa_meeting_api.bots.spawn import respawn_sweep

    async def broken(*a, **kw):
        raise RuntimeError(f"INSERT ... {REDIS_URL}")

    repo = InMemoryMeetingRepo()
    meeting = await request_bot(repo, FakeRuntimeClient(), user_id=USER, platform="google_meet",
                                native_meeting_id="abc-defg-hij", redis_url=REDIS_URL, token_secret=SECRET)
    row = repo._meetings[meeting["id"]]
    row["data"][meet_respawn.KEY] = {
        **(row["data"].get(meet_respawn.KEY) or {}), "state": meet_respawn.PENDING,
        "next_at": "2026-01-01T00:00:00Z", "attempts": [{"refused": True}], "spawn": {}}
    monkeypatch.setattr(respawn_sweep, "request_bot", broken)
    await respawn_due(repo, FakeRuntimeClient(), token_secret=SECRET, redis_url=REDIS_URL)
    assert "an internal error" in row["data"]["failure_reason"]
    assert REDIS_PW not in json.dumps(row, default=str) + capsys.readouterr().out


def test_the_bot_accounts_502(runtime, capsys, monkeypatch):
    from vexa_meeting_api.bots.bot_accounts.tests.test_bot_accounts import OWNER, Rig

    rig = Rig()
    rig.ba.runtime = runtime.client
    r = rig.open(uid=OWNER)
    assert r.status_code == 502
    assert runtime.specs[0]["workloadId"] in r.json()["detail"]
    assert json.loads(runtime.specs[0]["env"]["VEXA_BROWSER_SESSION"])
    _clean(runtime, r.text)
    _logs(runtime, capsys, "browser_workload_start_failed")


async def test_no_answer_at_all_is_logged_without_the_spec(capsys):
    def answer(spec):
        raise httpx.ReadTimeout(f"{MARK}\n{spec}")

    runtime = Runtime(answer)
    repo = InMemoryMeetingRepo()
    await request_bot(repo, runtime.client, user_id=USER, platform="google_meet",
                      native_meeting_id="abc-defg-hij", redis_url=REDIS_URL, token_secret=SECRET)
    _clean(runtime, *repo._meetings.values())
    _logs(runtime, capsys, "bot_spawn_outcome_unknown")


async def test_the_teardown_and_probe_errors_hold_no_body(runtime):
    for call in (runtime.client.delete_workload, runtime.client.get_workload):
        with pytest.raises(SpawnFailed) as e:
            await call("mtg-1-abc")
        assert MARK not in str(e.value) + repr(e.value) + repr(vars(e.value))
        logged = rf.for_log(e.value)
        assert logged.pop("text_length") >= len(MARK)
        assert logged == {"error": "SpawnFailed", "kind": rf.RUNTIME_ERROR, "status": 500}


async def test_each_line_about_a_failed_teardown_or_write_is_written_and_clean(runtime, capsys, monkeypatch):
    """The stop's, the sweep's, and the spawn's two after its row could not be written."""
    from vexa_meeting_api.bots.lifecycle.reconcile import workload_probe
    from vexa_meeting_api.bots.lifecycle.stop.teardown import log_teardown_failed

    err = SpawnFailed(kind=rf.RUNTIME_ERROR, reference="mtg-1-abc", status=500, text_length=len(MARK))
    log_teardown_failed(1, "mtg-1-abc", err)
    workload_probe.log_orphan_kill_failed(1, "mtg-1-abc", err)
    log_teardown_failed(1, "mtg-1-abc", RuntimeError(f"{MARK} {REDIS_URL}"))
    workload_probe.log_orphan_kill_failed(1, "mtg-1-abc", RuntimeError(f"{MARK} {REDIS_URL}"), unconfirmed=True)

    class Broken(InMemoryMeetingRepo):
        written = 0

        async def set_bot_container(self, **kw):
            self.written += 1
            if self.written > 1:
                raise RuntimeError(f"UPDATE ... {REDIS_URL}")
            return await super().set_bot_container(**kw)

        async def fail_meeting(self, **kw):
            raise RuntimeError(f"UPDATE ... {REDIS_URL}")

    def started(spec):
        return httpx.Response(201, json={"workloadId": "kernel-" + spec["workloadId"], "state": "starting"})

    for answer in (started, ANSWERS["502 echoing the request"]):
        rig = Runtime(answer)
        app = FastAPI()
        app.include_router(build_router(Broken(), rig.client))
        r = TestClient(app).post("/bots", headers=HEADERS, json=BODY)
        assert r.status_code == 502 and rig.specs[0]["workloadId"] in r.json()["detail"]
        _clean(rig, r.text)
    out = capsys.readouterr().out
    assert MARK not in out and REDIS_PW not in out
    fields = {}
    for line in map(json.loads, out.splitlines()):
        fields.setdefault(line["event"], []).append(line["fields"])
    failed = {"error": "SpawnFailed", "kind": rf.RUNTIME_ERROR, "status": 500, "text_length": len(MARK)}
    at = {"meeting_id": 1, "workload_id": "mtg-1-abc"}
    assert fields["stop_workload_teardown_failed"] == [{**at, **failed}, {**at, "error": "RuntimeError"}]
    assert fields["stop_reconcile_orphan_kill_failed"] == [{**at, **failed}]
    assert fields["stop_reconcile_orphan_kill_unconfirmed"] == [{**at, "error": "RuntimeError"}]
    assert [f["error"] for f in fields["bot_spawn_post_spawn_db_failed"]] == ["RuntimeError"]
    assert [f["error"] for f in fields["bot_spawn_orphan_teardown_failed"]] == ["SpawnFailed"]
    assert fields["bot_spawn_fail_row_error"] == [{"error": "RuntimeError"}]


class _NotWritten(InMemoryMeetingRepo):
    async def set_bot_container(self, **kw):
        raise RuntimeError(f"UPDATE ... {REDIS_URL}")


class _RefusedLate(InMemoryMeetingRepo):
    """The runtime's report that the workload did not start came before its create call timed out."""

    async def note_start(self, **kw):
        return {"both": True}


def _times_out(spec):
    raise httpx.ReadTimeout(f"{MARK} {REDIS_URL}")


@pytest.mark.parametrize("repo,answer,kind,started", [
    (_NotWritten, None, rf.NOT_WRITTEN, 0), (_RefusedLate, _times_out, rf.NOT_STARTED, 1)], ids=["not written", "refused late"])
def test_a_start_that_ends_before_or_without_an_answer_is_a_502_with_its_sentence(runtime, capsys, repo, answer, kind, started):
    rig, rows = Runtime(answer), repo()
    app = FastAPI()
    app.include_router(build_router(rows, rig.client))
    r = TestClient(app).post("/bots", headers=HEADERS, json=BODY)
    assert r.status_code == 502 and len(rig.specs) == started, r.text
    (row,) = rows._meetings.values()
    said = r.json()["detail"]
    assert said.startswith(f"{rf.SENTENCES[kind]} Reference: mtg-{row['id']}-")
    assert row["status"] == "failed" and row["data"]["failure_reason"] == said == st.safe_text(said)
    out = capsys.readouterr().out
    assert "bot_spawn_failed" in out and MARK not in out and REDIS_PW not in out


def _calls(*names):
    for path in source_files():
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) in names:
                yield f"{path.name}:{node.lineno}", node


def test_a_failed_start_is_always_raised_by_its_kind():
    """``SpawnFailed`` takes no text: one given as its only argument would be answered as a 500."""
    found = list(_calls("SpawnFailed"))
    assert len(found) > 8
    for where, node in found:
        assert not node.args and {k.arg for k in node.keywords} <= {"kind", "reference", "status", "text_length"}, where


def test_every_reason_written_out_in_the_source_is_shown_as_it_is():
    reasons = {ENDED_BY_START}
    for _, node in _calls("fail_meeting", "_write_failed"):
        for k in node.keywords:
            if k.arg == "reason" and not isinstance(k.value, ast.JoinedStr):
                reasons |= {n.value for n in ast.walk(k.value) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert len(reasons) >= 7
    for reason in reasons:
        assert st.safe_text(reason) == reason


# ── the sentences ───────────────────────────────────────────────────────────────────────────────

def _detail(text):
    return json.dumps({"detail": text}, separators=(",", ":")).encode()


GONE = "No such image: vexaai/vexa-bot:dev"
POD = "k8s API POST /api/v1/namespaces/vexa-bots/pods: 403 Forbidden: "
CTL = "kubectl create -f - -n vexa-bots failed: Error from server (Forbidden): "


@pytest.mark.parametrize("status,body,kind", [
    (502, _detail(GONE), rf.IMAGE_MISSING),
    (502, _detail(f"docker create vexa-mtg-1-abc failed (404): {GONE}"), rf.IMAGE_MISSING),
    (502, _detail("docker create vexa-mtg-1-abc failed (404): " + json.dumps({"message": GONE}, separators=(",", ":"))),
     rf.IMAGE_MISSING),
    (502, _detail(f'{POD}pods "vexa-mtg-1-abc" is forbidden: exceeded quota: bots, requested: cpu=2'), rf.NO_CAPACITY),
    (502, _detail(f'{POD}pods "vexa-mtg-1-abc" is forbidden: exceeded quota: '), rf.NO_CAPACITY),
    (502, _detail(f'{CTL}pods "vexa-mtg-1-abc" is forbidden: exceeded quota: bots, requested: cpu=2'), rf.NO_CAPACITY),
    (502, _detail(f'{CTL}error when creating "STDIN": pods "vexa-mtg-1-abc" is forbidden: exceeded quota: bots'),
     rf.NO_CAPACITY),
    (502, _detail('kubectl create -f - -o json failed: Error from server (Forbidden): '
                  'pods "vexa-mtg-1-abc" is forbidden: exceeded quota: bots'), rf.NO_CAPACITY),
    # what the runtime says of any other failure
    *((502, _detail(said), rf.NOT_STARTED) for said in (
        "the backend's quota for workloads is full", "the backend did not permit the runtime to start the workload",
        "the backend refused the workload's definition", "the backend did not answer",
        "the workload was created but did not start", "a workload with this name already exists on the backend",
        "the backend could not start the workload")),
    (502, _detail(f'{CTL}admission webhook "w" denied: {{"botName":"exceeded quota: "}}'), rf.NOT_STARTED),
    (400, _detail("unknown profile: 'meeting-bot'"), rf.REFUSED),
    (422, _detail(GONE), rf.REFUSED),
    (502, _detail(f"docker create x failed (400): env VEXA_BOT_CONFIG={GONE}"), rf.NOT_STARTED),
    (502, _detail(f'{POD}admission webhook "w" denied: {{"botName":"exceeded quota: "}}'), rf.NOT_STARTED),
    (502, GONE.encode(), rf.NOT_STARTED),
    (502, b"", rf.NOT_STARTED),
])
def test_a_cause_is_recognised_at_the_start_of_the_answer_only(status, body, kind):
    assert rf.kind_of(status, body) == kind
    assert str(SpawnFailed(kind=kind, reference="mtg-1-abc")) == f"{rf.SENTENCES[kind]} Reference: mtg-1-abc"


def test_workload_evidence_takes_only_the_runtimes_enum_values():
    assert workload_evidence("w", {"state": "stopped", "exitCode": 137, "stopReason": "oom"}) == (
        "workload w state=stopped exitCode=137 stopReason=oom")
    assert workload_evidence("w", {"state": MARK, "exitCode": MARK, "stopReason": MARK}) == (
        "workload w state=unknown")


# ── what a caller can put in the spec ───────────────────────────────────────────────────────────

BAD_NAME, BAD_PASSCODE = {"bot_name": "Note\ud800taker"}, {"passcode": "12\ud80034"}


@pytest.mark.parametrize("bad", [BAD_NAME, BAD_PASSCODE])
@pytest.mark.parametrize("answer", [ANSWERS["502 echoing the request"], ANSWERS["400 as text"]])
def test_a_lone_surrogate_in_the_spec_is_still_a_502_and_a_failed_row(answer, bad, capsys):
    runtime, repo = Runtime(answer), InMemoryMeetingRepo()
    app = FastAPI()
    app.include_router(build_router(repo, runtime.client))
    r = TestClient(app).post("/bots", headers={**HEADERS, "content-type": "application/json"},
                             content=json.dumps({**BODY, **bad}))
    assert r.status_code == 502
    (row,) = repo._meetings.values()
    assert (row["status"], row["data"]["completion_reason"]) == ("failed", "start_failed")
    _clean(runtime, r.text, row)
    _logs(runtime, capsys, "bot_spawn_failed")


@pytest.mark.parametrize("bad,status", [(BAD_PASSCODE, 201),
                                        (BAD_NAME, 201)])  # the answer does not repeat the name
def test_a_lone_surrogate_and_no_answer_keeps_the_container_id(bad, status, capsys):
    def answer(spec):
        raise httpx.ReadTimeout(f"{MARK}\n{spec}")

    runtime, repo = Runtime(answer), InMemoryMeetingRepo()
    app = FastAPI()
    app.include_router(build_router(repo, runtime.client))
    r = TestClient(app, raise_server_exceptions=False).post("/bots", headers={**HEADERS, "content-type": "application/json"},
                             content=json.dumps({**BODY, **bad}))
    assert r.status_code == status
    (row,) = repo._meetings.values()
    assert (row["status"], row["bot_container_id"]) == ("requested", runtime.specs[0]["workloadId"])
    _logs(runtime, capsys, "bot_spawn_outcome_unknown")


@pytest.mark.parametrize("name", ["No such image: ", "exceeded quota: ", '{"detail":"No such image: ',
                                  '"}{"detail":"docker create x failed (404): No such image: '])
@pytest.mark.parametrize("answer", list(ANSWERS))
def test_a_bots_name_does_not_choose_the_cause(name, answer):
    said = []
    for bot_name in (name, "Notetaker"):
        runtime = Runtime(ANSWERS[answer])
        app = FastAPI()
        app.include_router(build_router(InMemoryMeetingRepo(), runtime.client))
        r = TestClient(app).post("/bots", headers=HEADERS, json={**BODY, "bot_name": bot_name})
        said.append(r.json()["detail"].split(" Reference")[0])
    assert said[0] == said[1] in (rf.SENTENCES[rf.NOT_STARTED], rf.SENTENCES[rf.REFUSED])


def _post(body, answer=ANSWERS["502 echoing the request"]):
    runtime = Runtime(answer)
    app = FastAPI()
    app.include_router(build_router(InMemoryMeetingRepo(), runtime.client))
    return runtime, TestClient(app).post("/bots", headers=HEADERS, json=body)


ZOOM = "https://us02web.zoom.us/j/84000000051"


@pytest.mark.parametrize("passcode", ["1234567890", "TESTZOOMPASSCODE.1", "TESTTEAMSPASSCODE4",
                                      "p" * 128, "", None])
def test_a_passcode_a_platform_gives_reaches_the_runtime(passcode):
    runtime, r = _post({"platform": "zoom", "native_meeting_id": "84000000051", "meeting_url": ZOOM,
                        "passcode": passcode})
    assert r.status_code == 502 and len(runtime.specs) == 1


@pytest.mark.parametrize("body", [
    {**BODY, "passcode": "p" * 129}, {**BODY, "passcode": ["p"]}, {**BODY, "passcode": 1234},
    {"platform": "zoom", "meeting_url": f"{ZOOM}?pwd=" + "p" * 129}])
def test_a_longer_passcode_or_one_that_is_no_text_is_a_422(body):
    runtime, r = _post(body)
    assert r.status_code == 422 and "passcode" in r.json()["detail"] and "ppp" not in r.text
    assert runtime.specs == []


_RANDOM = random.Random(1)                              # no piece repeats: the worst case for a search
BIG = {"ascii": "".join(_RANDOM.choices(string.ascii_letters + string.digits, k=1_000_000)),
       "not ascii": "".join(_RANDOM.choices([chr(c) for c in range(0x4E00, 0x9000)], k=330_000)),
       "quotes": "".join(_RANDOM.choices('ab"\\{}[]:', k=800_000))}
FIELDS = {
    "passcode": lambda v: {**BODY, "passcode": v},
    "passcode in the link": lambda v: {"platform": "zoom", "meeting_url": f"{ZOOM}?pwd={quote(v)}"},
    "meeting_url": lambda v: {"platform": "zoom", "native_meeting_id": "84000000051",
                              "meeting_url": f"{ZOOM}?x={quote(v)}"},
    "bot_name": lambda v: {**BODY, "bot_name": v},
    "language": lambda v: {**BODY, "language": v},
    "unknown": lambda v: {**BODY, "note": v},
}


@pytest.mark.parametrize("field", list(FIELDS))
@pytest.mark.parametrize("value", list(BIG))
async def test_a_megabyte_in_a_request_does_not_hold_the_event_loop(field, value):
    """While the big request runs on this loop against a runtime that echoes all of it, a small
    request to the same app is asked again and again: none may wait long."""
    runtime = Runtime(ANSWERS["502 echoing the request"])
    app = FastAPI()
    app.include_router(build_router(InMemoryMeetingRepo(), runtime.client))

    @app.get("/ping")
    async def ping():
        return "ok"

    content = json.dumps(FIELDS[field](BIG[value]), ensure_ascii=False).encode()
    assert len(content) > 900_000
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        big = asyncio.create_task(client.post("/bots", content=content,
                                              headers={**HEADERS, "content-type": "application/json"}))
        worst = 0.0
        while not big.done():
            began = time.perf_counter()
            await asyncio.sleep(0)               # the big one's turn: what it holds the loop for counts
            assert (await client.get("/ping")).status_code == 200
            worst = max(worst, time.perf_counter() - began)
        assert big.result().status_code in (422, 502)
    print(f"LOOP {field} / {value}: {big.result().status_code} worst {worst * 1000:.0f} ms")
    assert worst < 1


# ── stored texts, as they are shown ─────────────────────────────────────────────────────────────

TECHNICAL = [f"runtime kernel returned 502: {MARK}", f"workload dead on spawn: {MARK}",
             f"runtime kernel returned 502: docker create x failed (404): No such image: {MARK}"]


@pytest.mark.parametrize("stored", TECHNICAL)
def test_a_technical_text_is_shown_as_the_plain_sentence(stored):
    data = {"failure_reason": stored, "auto_join_error": stored, "title": "t",
            "completion_history": [{"failure_reason": stored, "failure_stage": "requested"}]}
    before = json.dumps(data)
    for shown in (project_response_data(data, viewer_is_owner=True), project_list_data(data),
                  clean_meeting_data(data)):
        assert MARK not in json.dumps(shown)
        assert shown["title"] == "t" and shown["failure_reason"] == rf.PLAIN
    assert json.dumps(data) == before


HEAD = "Google Meet refused the join; the next bot could not start: "


@pytest.mark.parametrize("rest", [f"runtime kernel returned 400: {MARK}", f"{MARK} {STT}", f"a\n{MARK} {STT}",
                                  f"{rf.SENTENCES[rf.NOT_STARTED]} {STT}"])
def test_a_respawn_text_keeps_its_first_half(rest):
    for head in st.RESPAWN_HEADS:
        phrase = f"{head}; the next bot could not start: "
        assert st.safe_text(phrase + rest) == phrase + rf.PLAIN
    assert STT not in st.safe_text(f"{STT}; the next bot could not start: {rest}")


@pytest.mark.parametrize("rest", [
    str(SpawnFailed(kind=rf.IMAGE_MISSING, reference="mtg-1-abc")), "an internal error",
    str(MaxBotsExceeded(7, 3)), "runtime kernel: owner quota exceeded"])
def test_a_respawn_text_with_a_known_second_half_is_left_alone(rest):
    assert st.safe_text(HEAD + rest) == HEAD + rest


@pytest.mark.parametrize("text", [
    "auto-join blocked: HeyJude@example.com is on this account's block list",
    "auto-join refused: this account's block list could not be read",
    "stopped by the user", "no meeting link", "the bot's Redis credential could not be issued",
    "google_meet_join_refused: CreateMeetingDevice answered HTTP 403",
    "workload mtg-1-abc state=stopped exitCode=137 stopReason=oom",
    "a bot is already in this meeting (meeting 12) — auto-join skipped so a second bot never joins",
    "STT not configured (capability 'stt' is off: TRANSCRIPTION_SERVICE_URL unset)",
    "service not allowed (no_credit; decision d-1)",
    "https://teams.microsoft.com/l/meetup-join/19:meeting_NzY0ZjQ5@thread.v2/0?context=%7b%22Tid%22%3a%22a%22%7d",
    "http://10.0.0.1:8080/a@b", "the room needs a passcode: wrong or missing", "token: expired", "max_tokens=5",
    "basic authentication is off", "task-force and risk-based checks", "15:04:05 [Bot] joined as Bob@host key=Enter",
    "see https://docs.vexa.ai/bots?x=1#eyJhbGci", "signature: missing", "a token, 'abc' and more", "Token::parse failed",
    "config = big, msig = 2, design: final9draft", "name: LOG_LEVEL, value: info", "name=Ann key=Enter value=3",
    '{"type": "token", "id": "a"}', "- name: LOG_LEVEL\n  value: info1234\n- name: ADMIN_TOKEN\n", "a desk-sized room", "password = ", "key: 'a', 'b'",
    '{"name": "ADMIN_TOKEN", "valueFrom": {"secretKeyRef": {"name": "vexa", "optional": false}}}',
    "\u0431\u043e\u0442 \u043d\u0435 \u0441\u043c\u043e\u0433 \u0432\u043e\u0439\u0442\u0438", "", str(MaxBotsExceeded(7, 3)),
    rf.PLAIN, *rf.SENTENCES.values(), str(SpawnFailed(kind=rf.CREDENTIAL, reference="mtg-1-abc")), None, 7])
def test_any_other_text_is_left_alone(text):
    data = {"failure_reason": text, "auto_join_error": text, "completion_history": [{"failure_reason": text}]}
    assert st.safe_row_data(data) is data


@pytest.mark.parametrize("text", [
    "eyJ" * 350_000, "; the next bot could not start: " * 33_000, "the next bot could not start" * 38_000,
    HEAD + "The bot could not be started." * 36_000, HEAD + "x" * 1_000_000, "runtime kernel returned" * 45_000,
    "runtime kernel returned 5" * 42_000, "://a:b@" * 150_000, "\u0416\ud800" * 500_000, "\n" * 1_000_000,
    "://a:b" * 170_000, "token=" * 170_000, "'" * 1_000_000, "bearer " * 140_000, "http://a" * 120_000,
    "a-" * 500_000 + "=", "://a:" + "b" * 1_000_000], ids=range(17))
def test_a_megabyte_of_any_text_is_cut_first(text):
    began = time.perf_counter()
    for _ in range(100):
        shown = st.safe_text(text)
    assert time.perf_counter() - began < 0.5
    assert len(shown) <= st.MAX_TEXT


@pytest.mark.parametrize("stored", TECHNICAL)
async def test_calendar_sync_copies_the_text_as_it_is_shown(stored):
    from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import START, _event, _ics, _storm_rig, _sweep

    store, repo, runtime = _storm_rig()
    feed = _ics(_event(start="20260708T150000Z"))
    await sync_user(store, USER, parse_ics(feed, now=START))
    await _sweep(repo, runtime, START)
    (first,) = store._meetings.values()
    first["status"] = "failed"
    first["data"]["auto_join_error"] = stored
    first_id = first["id"]
    await sync_user(store, first["user_id"], parse_ics(feed, now=START + timedelta(seconds=10)))
    (fresh,) = [m for m in store._meetings.values() if m["id"] != first_id]
    assert fresh["data"]["auto_join_error"] == rf.PLAIN


# ── the mask ────────────────────────────────────────────────────────────────────────────────────

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiI3In0.c2lnbmF0dXJl"


@pytest.mark.parametrize("text,shown", [
    (f"a {JWT} b", "a *** b"), (f"a {JWT}.", "a ***."), (f"a {JWT[:18]}", "a ***"), (f"%22{JWT}%22", "%22***%22"),
    (f"https://{JWT}@h.test/a b", "https://***@h.test/a b"), (f"wss://h.test/a?x={JWT}&y=1", "wss://h.test/a?x=***&y=1"),
    ("redis://bot:pw@redis:6379/0", "redis://***@redis:6379/0"), ("postgres://u:p/w@db/x", "postgres://***@db/x"),
    ("https://u:p@h.test/l/19:m@thread.v2/0", "https://***@h.test/l/19:m@thread.v2/0"),
    ("redis://h/0?password=pw1&db=2", "redis://h/0?password=***&db=2"),
    ('{"session_token": "a b", "n": 1}', '{"session_token": "***", "n": 1}'),
    ('{\\"vnc_password\\": \\"x\\"}', '{\\"vnc_password\\": \\"***"}'),
    ("ADMIN_TOKEN=abc X=1", "ADMIN_TOKEN=*** X=1"), ("api-key: a1b2c3d4e5", "api-key: ***"),
    ("Authorization: Bearer a1b2c3d4e5 x", "Authorization: Bearer *** x"), ("vxa_bot_a1b2c3d4e5!", "***!"),
    ("https://s3.test/b/k?X-Amz-Date=1&X-Amz-Signature=ab&y=2", "https://s3.test/b/k?X-Amz-Date=1&X-Amz-Signature=***&y=2"),
    ("wss://h.test/a?se=1&sig=ab", "wss://h.test/a?se=1&sig=***"), ("X-Signature=ab", "X-Signature=***"),
    ("password = x y", "password = *** y"), ("password\t=\t'x y' z", "password\t=\t'***' z"), ("password := x", "password := ***"),
    ('"password" : "x"', '"password" : "***"'), ('"password" => "x"', '"password" => "***"'), ("token=/basic a1b2c3d4e5", "token=*** ***"),
    ("Authorization=Bearer x y", "Authorization=Bearer *** y"),
    ("password = basic x", "password = basic ***"), ("password == x", "password == ***"),
    ("[('accept', '*/*'), ('x-api-key', 'x')]", "[('accept', '*/*'), ('x-api-key', '***')]"),
    ('["x-api-key","x"]', '["x-api-key","***"]'), ("(b'authorization', b'Basic x')", "(b'authorization', b'***')"),
    ("{b'x-api-key': b'x'}", "{b'x-api-key': b'***'}"),
    ('{"name": "ADMIN_TOKEN", "value": "x"}', '{"name": "ADMIN_TOKEN", "value": "***"}'),
    ('{\\"name\\":\\"ADMIN_TOKEN\\",\\"value\\":\\"x\\"}', '{\\"name\\":\\"ADMIN_TOKEN\\",\\"value\\":\\"***"}'),
    ("{'value': 'x', 'name': 'ADMIN_TOKEN'}", "{'value': '***', 'name': 'ADMIN_TOKEN'}"),
    ("EnvVar{Name:ADMIN_TOKEN,Value:x,ValueFrom:nil}", "EnvVar{Name:ADMIN_TOKEN,Value:***,ValueFrom:nil}"),
    ("- name: ADMIN_TOKEN\n  value: x\n- name: A\n  value: b", "- name: ADMIN_TOKEN\n  value: ***\n- name: A\n  value: b"),
    ('{"key": "password", "type": "text", "value": "x"}', '{"key": "password", "type": "text", "value": "***"}'),
    ('{"password": "a\\"b", "n": 1}', '{"password": "***", "n": 1}'), ("task-sk-a1b2c3d4e5f6g7 b", "task-*** b"),
    ("disk-sk-ask/sk-a1b2c3d4e5f6g7", "disk-sk-ask/***"), ("token:" + "a" * 300 + "1 b", "token:*** b"),
    ("token:" + "a1" * 300 + " b", "token:*** b"),
    # a run longer than any word is masked to its end, whatever it begins with
    ("zak:" + "a" * 257 + " b", "zak:*** b"), ("zak:" + "a" * 256, "zak:" + "a" * 256), ("Bearer " + "a" * 300 + "1 b", "Bearer *** b"),
    # a name in quotes is a field: its value need not look generated
    ('{"token" : "x"}', '{"token" : "***"}'), ('{"token":\n  "x y"}', '{"token":\n  "***"}'), ('"token"\n:\n"x"', '"token"\n:\n"***"'),
    ('{\\"token\\":\\n \\"x\\"}', '{\\"token\\":\\n \\"***"}'), ('{"passcode": 1234, "n": 1}', '{"passcode": ***, "n": 1}'),
    ('{"secrets": ["x", {"a": "y"}], "n": 1}', '{"secrets": ***, "n": 1}'), ("{'password': {'a': 'x'", "{'password': ***"),
    # headers
    ("Cookie: a=b; c=d\nnext", "Cookie: ***\nnext"), ("Set-Cookie: s=1; Path=/", "Set-Cookie: ***"),
    ('{"Cookie": "a=b; c=d", "n": 1}', '{"Cookie": "***", "n": 1}'), ("Authorization: Token x y", "Authorization: Token *** y"),
    ("Proxy-Authorization: Basic x y", "Proxy-Authorization: Basic *** y"), ('"Authorization": "Token x"', '"Authorization": "***"'),
    ('Authorization: Digest username="a", response="b"\nc', "Authorization: Digest ***\nc"),
    # links
    ("https://h.test/o?X-Goog-Credential=ab&X-Goog-Signature=cd&y=1", "https://h.test/o?X-Goog-Credential=***&X-Goog-Signature=***&y=1"),
    ("https://teams.microsoft.com/meet/1?p=AbC&y=1", "https://teams.microsoft.com/meet/1?p=***&y=1"),
    ("https://zoom.us/w/1?tk=ab&uname=A", "https://zoom.us/w/1?tk=***&uname=A"),
    ("https://t.test/launcher.html?url=%2F_%23%2Fl%2Fmeetup-join%2F19%3Fp%3DAbC%26anon%3Dtrue&type=m",
     "https://t.test/launcher.html?url=%2F_%23%2Fl%2Fmeetup-join%2F19%3Fp%3D***%26anon%3Dtrue&type=m"),
    ("u=https%253A%252F%252Fh%253Fpwd%253Dabc%2526y%253D1 b", "u=https%253A%252F%252Fh%253Fpwd%253D***%2526y%253D1 b"),
    ("u=redis%3A%2F%2Fbot%3Apw%40h%2F0", "u=redis%3A%2F%2F***%40h%2F0"), ("u=redis%3A//bot%3Apw%40h/0", "u=redis%3A//***%40h/0"),
    ("%7B%22token%22%3A%22x%22%2C%22n%22%3A1%7D", "%7B%22token%22%3A%22***%22%2C%22n%22%3A1%7D"),
    ("redis://bot:p//w@redis/0", "redis://***@redis/0"), ("redis://bot:p w@redis/0", "redis://***@redis/0"),
    ('redis://bot:p"w@redis/0', "redis://***@redis/0"), ("redis://bot:p/w@x@redis/0", "redis://***@redis/0"),
    ("redis://bot:a/" + "b" * 400 + "@redis/0", "redis://***@redis/0"),
])
def test_a_credential_is_masked_and_the_rest_is_kept(text, shown):
    assert st.safe_text(text) == shown


#: Written out here too: one that leaves the mask's lists is missed.
NAMES = ("token", "secret", "password", "passwd", "pwd", "passcode", "passphrase", "apikey", "accesskey", "secretkey", "privatekey",
         "signingkey", "credential", "jwt", "zak", "authorization", "signature", "cookie", "tokens", "secrets", "passwords",
         "credentials", "cookies", "sig")
PREFIXES = {"eyJ": 13, "vxa_": 8, "sk-": 12, "sk_live_": 8, "sk_test_": 8, "whsec_": 8, "ghp_": 12, "github_pat_": 12, "glpat-": 12,
            "xoxb-": 12, "xoxp-": 12, "AKIA": 16, "AIza": 20, "ya29.": 12}


def test_the_lists_of_the_mask_are_the_ones_tested():
    assert set(NAMES) == {*credential_names.NAMES, *credential_names.WORDS} and PREFIXES == text_mask.PREFIXES


@pytest.mark.parametrize("name", [*NAMES, "access_key", "secret-key", "private_key", "signingKey",
                                  "api_key", "API-KEY", "s3AccessKey", "s3SecretKey", "BOT_S3_SECRET_KEY", "Set-Cookie"])
def test_every_name_is_a_credentials(name):
    for text in (f"{name}=x", f'{{"{name}": "x"}}', f"{{'{name}': 'x'}}", f"('{name}', 'x')", f'{{\\"{name}\\":\\"x\\"}}',
                 f"{name.upper()} = x", f"a_{name}=x"):
        shown = st.safe_text(text)
        assert "***" in shown and "x" not in shown.replace(name, "").replace(name.upper(), ""), shown
    assert st.safe_row_data({"error_details": {name: "x"}})["error_details"] == {name: "***"}


@pytest.mark.parametrize("prefix,more", list(PREFIXES.items()))
def test_every_prefix_of_a_key(prefix, more):
    assert st.safe_text(f"a {prefix}{'a' * more} b") == "a *** b"
    short = f"a {prefix}{'a' * (more - 1)} b"
    assert st.safe_text(short) == short


#: The invocation's texts that hold no credential of their own; a link among them is masked as a link.
NO_CREDENTIAL = {
    "VoiceNote.audioStream", "VoiceNote.speakerName", "Call.url", "Call.room", "Invocation.meetingUrl", "Invocation.botName",
    "Invocation.nativeMeetingId", "Invocation.connectionId", "Invocation.container_name", "Invocation.meetingApiCallbackUrl",
    "Invocation.language", "Invocation.task", "Invocation.transcriptionServiceUrl", "Invocation.transcriptionModel",
    "Invocation.recordingUploadUrl", "Invocation.defaultAvatarUrl", "Invocation.userdataS3Path", "Invocation.sessionWritebackUrl",
    "Invocation.sessionRestoreUrl", "Invocation.s3Endpoint", "Invocation.s3Bucket",
    "Invocation.chatNotice", "Source.kind",
    # a browser session's id opens nothing: each route asks for its owner, its token or a ticket as well
    "BrowserSignin.session_id", "BrowserSignin.save_url", "BrowserVerify.session_id", "BrowserVerify.restore_url",
    "BrowserVerify.result_url", "BrowserVerdict.detail"}


def _invocation_texts():
    from vexa_meeting_api.bots.spawn.invocation import _load_schema

    schema = _load_schema(Path("meetings") / "shared" / "contracts" / "invocation.v1" / "invocation.schema.json")
    return [(f"{shape}.{name}", name) for shape, d in schema["$defs"].items()
            for name, field in (d.get("properties") or {}).items()
            if "string" in (field["type"] if isinstance(field.get("type"), list) else [field.get("type")]) and "enum" not in field]


def test_every_credential_of_a_bots_configuration_is_masked():
    """Read from the contract: a new text field is masked, or is named in ``NO_CREDENTIAL``."""
    fields = _invocation_texts()
    assert NO_CREDENTIAL < {where for where, _ in fields}
    for where, name in fields:
        if where in NO_CREDENTIAL:
            continue
        held = "redis://bot:planted@redis:6379/0" if name == "redisUrl" else "planted"
        env = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).upper()
        for text in (json.dumps({name: held, "n": 1}), str({name: held}), json.dumps(json.dumps({name: held})),
                     f"{name}={held}", f"BOT_{env}={held} n=1", f"('{name}', '{held}')", quote(json.dumps({name: held}))):
            assert "planted" not in st.safe_text(text), (where, text)
        assert "planted" not in json.dumps(st.safe_row_data({"error_details": {name: held}}))


def test_a_name_that_holds_a_credential_is_masked_too():
    shown = st.safe_row_data({"error_details": {JWT: 1, f"{JWT} ": 2, "token=planted": {"a": "b"}, "n": 3}})["error_details"]
    assert sorted(shown.values(), key=str) == [1, 2, 3, {"a": "b"}] and "eyJ" not in str(shown) and "planted" not in str(shown)


QUOTED_ADDRESSES = [
    "http://u:planted@h.test:9/v1", "http://u:planted@[::1/v1", "http://u:p/planted@h.test/v1", "http://u:p planted@h.test/v1",
    "//u:planted@h.test/v1", "u:planted@h.test/v1", "planted.h.test/v1", "/v1/planted", "\"http://u:planted@h.test/v1\"",
    "http://h.test:99999/planted", "ftp://h.test/planted", "http://u:\nplanted@h.test/v1"]
#: How ``fetch`` (Node 20 and 22) words the errors that quote what it was given.
QUOTES_AN_ADDRESS = ["Failed to parse URL from ", "Request cannot be constructed from a URL that includes credentials: ", "Invalid URL: "]
QUOTED_HEADERS = ["Bearer planted\n1", "Bearer \nplanted", "Bearer a\nplanted\nplanted", "Bearer a\"planted\nplanted"]


@pytest.mark.parametrize("url", QUOTED_ADDRESSES)
@pytest.mark.parametrize("words", QUOTES_AN_ADDRESS)
def test_an_error_that_quotes_an_address_shows_none_of_it(words, url):
    shown = st.safe_text(f"it failed: {words}{url}")
    assert shown == f"it failed: {words}***" == st.safe_text(shown)
    assert st.safe_text((words + url)[:len(words) + 14]) == words + "***"          # cut where it was stored


@pytest.mark.parametrize("value", QUOTED_HEADERS)
def test_an_error_that_quotes_a_header_shows_none_of_it(value):
    text = f'Headers.append: "{value}" is an invalid header value.'
    assert st.safe_text(f"a {text} b") == 'a Headers.append: "***" is an invalid header value. b'
    assert st.safe_text(text[:-25]) == 'Headers.append: "***'
    assert "planted" not in st.safe_text(json.dumps({"detail": text}))


def test_half_a_credential_at_the_end_of_a_long_text_is_not_shown():
    for pad in range(0, 3200, 7):
        text = "x " * (pad // 2) + "redis://bot:" + "planted" * 20 + "@h/0 " + "y " * 5000
        assert "planted" not in st.safe_text(text)


def test_a_value_is_masked_by_its_name_and_a_deep_one_by_its_depth():
    deep = leaf = {}
    for _ in range(60):
        leaf["a"] = leaf = {}
    leaf["a"] = JWT
    shown = st.safe_row_data({"last_error": {"api_key": "plain words", "n": 3}, "error_details": deep, "title": JWT})
    assert shown["last_error"] == {"api_key": "***", "n": 3} and JWT not in json.dumps(shown["error_details"])
    assert shown["title"] == JWT                           # not a free-text key of ours


@pytest.mark.parametrize("held", ["x", 7, 1.5, ["x"], {"a": "x"}, [{"a": ["x"]}]])
@pytest.mark.parametrize("name", ["password", "x-api-key", "ADMIN_TOKEN", "X-Amz-Signature", "sig", "url_sig"])
def test_whatever_a_credentials_name_holds_is_masked(name, held):
    inner = {name: held, "n": 3}
    assert st.safe_row_data({"error_details": [inner]})["error_details"] == [{name: "***", "n": 3}]
    for pair in ({"name": name, "value": held}, {"Value": held, "Key": name}, {"header": name, "value": held, "n": 1}):
        (shown,) = st.safe_row_data({"last_error": {"env": [pair]}})["last_error"]["env"]
        assert shown == {k: "***" if k.lower() == "value" else v for k, v in pair.items()}


def test_a_header_as_a_pair_is_masked():
    data = {"error_details": {"headers": [["accept", "*/*"], ["x-api-key", "x"]]}}
    assert st.safe_row_data(data)["error_details"] == {"headers": [["accept", "*/*"], ["x-api-key", "***"]]}


@pytest.mark.parametrize("held", [
    {"token": None, "has_password": True, "password": "", "secret": [], "credential": {}, "token_count": 5, "design": "a",
     "msig": "b", "screenshot_key": "k/1.png", "reason": "r", "tokens": 4},
    {"name": "LOG_LEVEL", "value": "info"}, {"name": "ADMIN_TOKEN", "n": 1}, {"key": "Enter", "value": 3},
    [["accept", "*/*"], ["waiting for a token", "joined"], ["a", "token"]], ["***"], {"token": "***"}])
def test_any_other_field_is_left_alone(held):
    data = {"error_details": held, "bot_logs": [held]}
    assert st.safe_row_data(data) is data


#: One text per step of the mask that makes it start over at every turn.
HOSTILE = {
    "a name": "token:", "a name and spaces": "token : ", "a name, not quoted": "token,", "a quoted name": "'token','a',",
    "an open quote": "token:\"token:'", "escaped quotes": 'token:\\"', "a name of a pair": "name:", "a pair": "name:token ",
    "a pair the other way": "value:", "a quoted pair the other way": 'value:"', "commas": ",", "quotes": "'", "backslashes": "\\",
    "spaces": " ", "a scheme": "bearer", "a scheme and a space": "bearer ", "two schemes": "basicbearer ",
    "a link": "://", "a link with a port": "://a:b", "a link with a user": "://a:b@", "a web link": "https://a?token=b&",
    "one web link": "a=b&", "a web link's end": "http://a)", "a prefix": "eyJ", "a prefix in a word": "ask-", "a key": "sk-",
    "a host's name": "zak:zak", "an encoded sign": "p%3D", "an encoded link": "%3A%2F%2F", "half an encoded link": "%3A//a%3A", "an encoded field": "%22token%22%3A",
    "percent signs": "%25", "an encoded end": "%3Ap%40", "a cookie": "cookie: ", "a cookie's line": "cookie: =", "a list": '"token":[',
    "an authorization": "authorization: token ", "a gap": '"token"\n', "a link with a space": "://a:b c", "a link and an end": "://a:b/ @",
    "a cut link": "://a:b/\n@", "an open object": '"token":{"token":', "quoted names": '"token":', "a digest": "authorization: digest",
    "quoted headers": 'Headers.append: "', "quoted ends": 'Headers.a: "" ', "quoted addresses": "Failed to parse URL from ",
    "a speech fault's line": "STT DEGRADED (", "a speech fault's reason": "stt_degraded: a, ", "dots": "eyJaaaaaaaaaaaaaaaa...", "a long name": "a-", "lines": "\n",
}


@pytest.mark.parametrize("unit", list(HOSTILE.values()), ids=list(HOSTILE))
@pytest.mark.parametrize("head", ["", "https://", "token:"])
def test_twice_the_text_is_about_twice_the_work(unit, head):
    """Processor time, not the clock; a step that starts over takes four times as long."""
    def work(size):
        text, took = head + unit * (size // len(unit)), []
        for _ in range(3):
            began = time.process_time()
            text_mask.mask(text)
            took.append(time.process_time() - began)
        return min(took)

    for _ in range(3):                                     # the machine may be busy with something else
        once, twice = work(8_000), work(16_000)
        if twice < 2.8 * once + 0.002:
            return
    raise AssertionError(f"{once * 1000:.1f} ms, then {twice * 1000:.1f} ms")


def _rows_of(reason, n=100):
    return [{"title": f"meeting {i}", "failure_reason": reason} for i in range(n)]


def _list(rows):
    budget = st.Budget.of_a_list()
    return [project_list_data(row, viewer_is_owner=True, budget=budget) for row in rows]


@pytest.mark.parametrize("unit", list(HOSTILE.values()), ids=list(HOSTILE))
def test_a_list_of_rows_is_read_within_one_budget(unit, monkeypatch):
    """100 rows, each with its texts as long as they are read: characters are counted, and the time is printed."""
    read, masked = [], st.mask
    monkeypatch.setattr(st, "mask", lambda text: read.append(len(text)) or masked(text))
    text = (unit * 3072)[:3072]
    rows = [{**row, "auto_join_error": text, "join_evidence": {"detail": text}, "completion_history": [{"reason": text}] * 3}
            for row in _rows_of(text)]
    began = time.process_time()
    shown = _list(rows)
    print(f"LIST {(time.process_time() - began) * 1000:.0f} ms")
    assert sum(read) <= st.LIST_BUDGET + 100 * st.ROW_SHARE
    assert shown[-1]["failure_reason"] == "***" and shown[-1]["title"] == "meeting 99"


ORDINARY = {
    "failure_reason": "The bot was not let in from the waiting room within 10 minutes.", "completion_reason": "awaiting_admission_timeout",
    "join_evidence": {"reason": "awaiting_admission_timeout", "source": "bot", "attribution": "host", "stage": "awaiting_admission",
                      "detail": "still in the lobby after 600 s", "node": "node-a"},
    "meet_respawn": {"state": "exhausted", "attempts": [{"refused": True, "detail": "CreateMeetingDevice answered HTTP 403",
                                                         "at": "2026-11-02T10:00:00Z", "node": "node-a"}] * 2},
    "completion_history": [{"failure_reason": "The bot was not let in from the waiting room within 10 minutes.",
                            "failure_stage": "awaiting_admission", "completion_reason": "awaiting_admission_timeout"}]}


def test_a_hundred_ordinary_rows_are_within_the_budget():
    rows = [{"title": f"meeting {i}", **ORDINARY} for i in range(100)]
    budget = st.Budget.of_a_list()
    began = time.process_time()
    shown = [project_list_data(row, viewer_is_owner=True, budget=budget) for row in rows]
    print(f"ORDINARY {(time.process_time() - began) * 1000:.0f} ms, {st.LIST_BUDGET - budget.left} of {st.LIST_BUDGET} taken")
    assert shown == [{k: v for k, v in row.items() if k != "meet_respawn"} for row in rows]
    assert budget.left > st.LIST_BUDGET // 2


def test_a_late_row_shows_its_ordinary_reason_whatever_the_rows_before_it_hold():
    heavy = {"failure_reason": "x " * 1500, "join_evidence": {f"k{n}": "y " * 1500 for n in range(400)}}
    reason = "The bot could not be started. " + "Why: ordinary words. " * 30
    shown = _list([heavy] * 99 + [{"failure_reason": reason, "auto_join_error": "no meeting link", "title": "t",
                                   "join_evidence": {"detail": "z " * 800}}])
    assert shown[-1] == {"failure_reason": reason, "auto_join_error": "no meeting link", "title": "t", "join_evidence": {"detail": "***"}}


async def test_rows_that_quote_a_long_link_hold_no_other_request(monkeypatch):
    """50 meetings whose browser error quotes the link they were started with; a second request beside the list."""
    link = "https://zoom.us/j/84000000051?x=" + "zak:" * 2500
    repo = InMemoryMeetingRepo()
    store = _SharedStore()
    for i in range(50):
        store.seed_meeting(user_id=USER, platform="zoom", native_meeting_id=str(84000000051 + i), meeting_id=i + 1, status="failed",
                           data={"failure_reason": f"page.goto: net::ERR_FAILED at {link}", "last_error": {"reason": link},
                                 "join_evidence": {"detail": f"navigation to {link} failed", "page": link}}, segments=[])
    app = create_app(transcript_store=store, meeting_repo=repo, runtime=FakeRuntimeClient())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        began = time.perf_counter()
        listed, other = await asyncio.gather(client.get("/meetings", headers=HEADERS), client.get("/health"))
        took = time.perf_counter() - began
    print(f"LINKS {took * 1000:.0f} ms")
    assert listed.status_code == 200 and len(listed.json()["meetings"]) == 50 and other.status_code < 600
    assert took < 2


async def _one_budget_a_list(store, user, monkeypatch):
    made, real = [], st.Budget.of_a_list
    monkeypatch.setattr(st.Budget, "of_a_list", classmethod(lambda cls: made.append(real()) or made[-1]))
    rows, _more = await store.list_meetings(user, list_view=True)
    (budget,) = made
    assert len(rows) == 3 and budget.left < st.LIST_BUDGET


async def test_the_rows_of_one_list_share_one_budget(monkeypatch):
    store = _SharedStore()
    for i in (1, 2, 3):
        store.seed_meeting(user_id=USER, platform="zoom", native_meeting_id=str(i), meeting_id=i, status="failed",
                           data={"failure_reason": "a " * 1000}, segments=[])
    await _one_budget_a_list(store, USER, monkeypatch)


@seats.pytestmark
def test_the_rows_of_one_list_share_one_budget_on_postgres(monkeypatch):
    async def body(c):
        for i in (1, 2, 3):
            await c.row(str(i), status="failed", data={"failure_reason": "a " * 1000})
        await _one_budget_a_list(c.store, seats.USER, monkeypatch)

    seats._run(body)


def _nested(depth, leaf):
    for _ in range(depth):
        leaf = {"a": [leaf, leaf]} if depth < 14 else [leaf]
    return leaf


_MEGABYTES = 3_000_000
ROWS = {
    **{f"texts of {name}": [(unit * 3072)[:3072]] * (_MEGABYTES // 3072) for name, unit in HOSTILE.items()},
    "one text": "token:" * (_MEGABYTES // 6), "very many short texts": ["a"] * (_MEGABYTES // 4), "empty texts": [""] * 1_000_000,
    "numbers": [1] * 1_000_000, "very many keys": {f"token{n}": "a" for n in range(200_000)}, "long keys": {"a" * 1_000_000: 1, "b": JWT},
    "very many lists": [[[]]] * 500_000, "very deep": _nested(900, JWT), "deep and wide": _nested(13, "token:" * 8),
    "pairs": [{"name": "ADMIN_TOKEN", "value": "planted"}] * 60_000,
}


@pytest.mark.parametrize("stored", list(ROWS.values()), ids=list(ROWS))
def test_a_row_of_any_size_is_read_within_one_budget(stored, monkeypatch):
    """Steps are counted: the characters masked and the values visited."""
    read = {"characters": 0, "values": 0}
    masked, safe = st.mask, st._Row.safe

    def mask(text):
        read["characters"] += len(text)
        return masked(text)

    def visit(self, value, depth=0):
        read["values"] += 1
        return safe(self, value, depth)

    monkeypatch.setattr(st, "mask", mask)
    monkeypatch.setattr(st._Row, "safe", visit)
    st.safe_row_data({"failure_reason": "first", "error_details": stored, "bot_logs": stored, "completion_history": [stored]})
    assert read["characters"] <= st.ROW_BUDGET
    assert read["values"] <= st.ROW_BUDGET // st._PER_ITEM + len(st.TEXT_KEYS)


def test_what_comes_after_the_budget_is_the_mask_and_never_raw():
    for step in (1, 7, 3000, 5000):
        line = ("a " * step)[:step] + "planted words"
        shown = st.safe_row_data({"error_details": {"lines": [line] * 400_000, "reason": "planted late"},
                                  "bot_logs": ["planted log"], "status_transition": [{"reason": "planted too"}],
                                  "failure_reason": "a reason", "stt_fault": {"message": "planted last"}})
        lines = shown["error_details"]["lines"]
        assert shown["failure_reason"] == "a reason" and lines[0] == line[:st.MAX_TEXT] and lines[-1] == "***"
        assert sum(len(x) for x in lines) <= st.ROW_BUDGET
        rest = json.dumps({**shown, "error_details": {k: v for k, v in shown["error_details"].items() if k != "lines"}})
        assert "planted" not in rest and shown["bot_logs"] == shown["stt_fault"] == "***"


def test_a_full_bot_log_is_within_the_budget():
    """50 KB is the most that is stored (bots/lifecycle/record.py)."""
    for line in ("a" * 40, "a" * 100, "a" * 2000):
        data = {"bot_logs": [line] * (50 * 1024 // len(line)), "status_transition": [{"reason": "r" * 500}] * 40}
        assert st.safe_row_data(data) is data


def test_a_row_with_full_logs_is_masked_quickly():
    line = "2026-11-02T10:00:00Z [join] state=lobby url=https://meet.google.com/abc-defg-hij?authuser=0 tries: 3"
    data = {"bot_logs": [line] * 500, "status_transition": [{"reason": line}] * 50}
    assert st.safe_row_data(data) is data
    began = time.perf_counter()
    for _ in range(5):
        st.safe_row_data(data)
    print(f"ROW {(time.perf_counter() - began) * 200:.1f} ms")
    assert time.perf_counter() - began < 1
