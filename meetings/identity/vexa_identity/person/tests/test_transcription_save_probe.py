"""`PUT /user/transcription` judges the endpoint before storing it (#1924 s1).

A stub STT server answers a chosen status. A config fault (401/403/402/404) is a typed 422 and the
stored prefs are unchanged; 200 stores; a refused connection saves with `probe.kind=unreachable`.
Neither the URL nor the token appears in the 422 body or in logs. Same testcontainers-PG harness as
test_user_webhook_response (skips without docker)."""
import json
import logging
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from vexa_identity import db as app_db
from vexa_identity.person import calendars as _calendars  # noqa: F401 — binds its real guard before any patch
from vexa_shared.outbound_url import check as url_check
from vexa_identity.person import transcription_doors as doors
from vexa_identity.person import transcription_probe as probe_mod
from vexa_identity.app import create_app
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync

from conftest import requires_docker
from test_stack_admin_api import ADMIN_TOKEN, INTERNAL_SECRET, _admin, _dispose_async_engine

pytestmark = requires_docker

TOKEN = "stt-token-never-echo-5d2e"


@pytest.fixture()
def stub():
    # `gate`: when set to a threading.Event, the stub stalls (after counting the hit) until it is set.
    # `body_s`: how many seconds the answer's body takes.
    state = {"status": 200, "hits": 0, "location": None, "gate": None, "body_s": 0, "requests": []}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            state["hits"] += 1
            if state["gate"] is not None:
                state["gate"].wait(timeout=30)
            self.send_response(state["status"])
            if state["location"]:
                self.send_header("Location", state["location"])
            self.send_header("Content-Length", str(state["body_s"] * 10))
            self.end_headers()
            try:
                for _ in range(state["body_s"] * 10):
                    time.sleep(0.1)
                    self.wfile.write(b"x")
            except OSError:
                pass  # the caller has gone

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{srv.server_port}/secret-path-7"
    yield state
    srv.shutdown()


@pytest.fixture()
def client(pg_url, pg_async_url, monkeypatch):
    sync_engine = create_engine(pg_url)
    Base.metadata.drop_all(sync_engine)
    ensure_schema_sync(sync_engine, Base)
    sync_engine.dispose()
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL_SECRET)
    # The stub lives on loopback, which the guard (rightly) never lets an operator allow. Only the
    # loopback verdict is lifted; the guard stays on, so any other private address is still refused
    # (see the guard tests below).
    real_blocked = url_check.is_blocked_ip
    monkeypatch.setattr(url_check, "is_blocked_ip",
                        lambda a: False if str(a).startswith("127.") else real_blocked(a))
    app_db.configure(pg_async_url)
    with TestClient(create_app()) as c:
        yield c
    _dispose_async_engine()


def _key(client, email):
    uid = client.post("/admin/users", headers=_admin(), json={"email": email}).json()["id"]
    tok = client.post(f"/admin/users/{uid}/tokens", headers=_admin()).json()["token"]  # the default key
    return {"X-API-Key": tok}


@pytest.mark.parametrize("status,kind", [(401, "unauthorized"), (403, "unauthorized"),
                                         (402, "exhausted"), (404, "invalid_endpoint")])
def test_a_config_fault_is_a_typed_422_and_nothing_is_stored(client, stub, caplog, status, kind):
    h = _key(client, f"fault-{status}@vexa.ai")
    stub["status"] = status
    with caplog.at_level(logging.DEBUG):
        r = client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN})
    assert r.status_code == 422, r.text
    body = r.json()
    # One body shape: `detail` is the sentence (a string every client renders), the typed fields beside it.
    assert isinstance(body["detail"], str) and body["detail"] == probe_mod.REASONS[kind]
    assert body["error"] == "transcription_endpoint_rejected" and body["kind"] == kind
    assert body["status"] == status
    for secret in (TOKEN, stub["url"], "secret-path-7", "127.0.0.1"):
        assert secret not in r.text
        assert secret not in caplog.text
    got = client.get("/user/transcription", headers=h).json()
    assert got["url"] is None and got["token_set"] is False


def test_a_missing_token_against_an_endpoint_that_needs_one_is_refused(client, stub):
    h = _key(client, "notoken@vexa.ai")
    stub["status"] = 401
    r = client.put("/user/transcription", headers=h, json={"url": stub["url"]})
    assert r.status_code == 422 and r.json()["kind"] == "unauthorized"
    assert client.get("/user/transcription", headers=h).json()["url"] is None


def test_a_rejected_change_leaves_the_previous_value(client, stub):
    h = _key(client, "keep@vexa.ai")
    assert client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN}).status_code == 200
    before = client.get("/user/transcription", headers=h).json()
    stub["status"] = 401
    assert client.put("/user/transcription", headers=h, json={"token": "bad"}).status_code == 422
    assert client.get("/user/transcription", headers=h).json() == before


def test_a_working_endpoint_is_stored(client, stub):
    h = _key(client, "ok@vexa.ai")
    r = client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN})
    assert r.status_code == 200 and r.json()["probe"] == {"ok": True}
    assert "probe" not in client.get("/user/transcription", headers=h).json()  # the write's response only
    got = client.get("/user/transcription", headers=h).json()
    assert got["url"] == stub["url"] and got["token_set"] is True
    assert stub["hits"] == 1


def test_a_save_does_not_wait_for_the_body_of_the_answer(client, stub):
    h = _key(client, "body@vexa.ai")
    stub["body_s"] = 5
    started = time.monotonic()
    r = client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN})
    assert r.status_code == 200 and r.json()["probe"] == {"ok": True}
    assert time.monotonic() - started < 3


def test_an_unreachable_endpoint_saves_and_says_so(client, caplog):
    h = _key(client, "down@vexa.ai")
    s = socket.socket(); s.bind(("127.0.0.1", 0)); closed = s.getsockname()[1]; s.close()  # refused connection
    url = f"http://127.0.0.1:{closed}"
    with caplog.at_level(logging.DEBUG):
        r = client.put("/user/transcription", headers=h, json={"url": url, "token": TOKEN})
    assert r.status_code == 200, r.text
    assert r.json()["probe"] == {"ok": False, "kind": "unreachable"}
    # the refused connection's exception text names the address; it must reach neither the body nor
    # the logs (the body's `url` is the saved url itself, so the port is checked in the logs only)
    for secret in (TOKEN, "refused", "ConnectError", "Errno"):
        assert secret not in r.text
    for secret in (TOKEN, str(closed), "refused", "ConnectError", "Errno"):
        assert secret not in caplog.text
    assert client.get("/user/transcription", headers=h).json()["url"] == url


def test_a_name_resolving_to_a_private_address_is_refused_without_a_connection(client, monkeypatch):
    h = _key(client, "rebind@vexa.ai")
    monkeypatch.setattr(url_check, "resolve_host", lambda host: ["10.1.2.3"])
    import httpx
    dialled = []
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", lambda self, req: dialled.append(req))
    r = client.put("/user/transcription", headers=h, json={"url": "http://stt.public-looking.example", "token": TOKEN})
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["error"] == "transcription_endpoint_rejected"
    assert body["kind"] == "internal_address" and body["status"] is None
    assert isinstance(body["detail"], str) and "internal or private" in body["detail"]
    assert TOKEN not in r.text
    assert dialled == []
    assert client.get("/user/transcription", headers=h).json()["url"] is None


def test_a_redirect_is_not_followed(client, stub):
    h = _key(client, "redirect@vexa.ai")
    target_hits = []

    class T(BaseHTTPRequestHandler):
        def _hit(self):
            target_hits.append(self.command)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_POST = do_GET = _hit

        def log_message(self, *a):
            pass

    target = HTTPServer(("127.0.0.1", 0), T)
    threading.Thread(target=target.serve_forever, daemon=True).start()
    try:
        stub["status"] = 302
        stub["location"] = f"http://127.0.0.1:{target.server_port}/internal"
        r = client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN})
        assert r.status_code == 200, r.text
        assert stub["hits"] == 1 and target_hits == []   # the Location was never dialled
    finally:
        target.shutdown()


def test_the_probe_spec_is_the_one_meeting_api_declares():
    decl = Path(__file__).resolve().parents[5] / "meetings/meeting-api/vexa_meeting_api/machinery/infra/config.v1.json"
    if not decl.is_file():
        pytest.skip(f"meeting-api's declaration is not in this checkout ({decl}); the pin needs the monorepo")
    probe_decl = json.loads(decl.read_text())["capabilities"]["stt"]["probe"]
    declared = probe_decl["http"]
    assert probe_mod.PROBE_TIMEOUT_S == float(probe_decl["timeout_s"])
    # Every field the probe uses matches the declaration; the only declared fields it leaves out are
    # the env-key names (the person's URL, token and model are passed in, never read from env) and
    # how the routine check repeats itself (a save probes once, always with audio).
    assert probe_mod.STT_PROBE_SPEC == {k: declared[k] for k in probe_mod.STT_PROBE_SPEC}
    assert set(declared) - set(probe_mod.STT_PROBE_SPEC) == {"url_key", "auth_key", "payload_model_key", "model_refresh"}


def test_clearing_the_url_does_not_probe(client, stub):
    h = _key(client, "clear@vexa.ai")
    client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN})
    hits = stub["hits"]
    stub["status"] = 401
    assert client.put("/user/transcription", headers=h, json={"url": ""}).status_code == 200
    assert stub["hits"] == hits


def test_a_model_validating_vendor_400_is_stored_as_ok(client, stub):
    """A vendor that checks the model name answers the probe's model with 400: the token got in, so
    it is not a config fault (A2) and the write saves."""
    h = _key(client, "vendor400@vexa.ai")
    stub["status"] = 400
    r = client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN})
    assert r.status_code == 200, r.text
    assert r.json()["probe"] == {"ok": True}
    got = client.get("/user/transcription", headers=h).json()
    assert got["url"] == stub["url"] and got["token_set"] is True


def test_the_probe_is_a_real_audio_transcription_request(client, stub):
    h = _key(client, "wire@vexa.ai")
    assert client.put("/user/transcription", headers=h,
                      json={"url": stub["url"], "token": TOKEN}).status_code == 200
    assert len(stub["requests"]) == 1
    req = stub["requests"][0]
    headers = {k.lower(): v for k, v in req["headers"].items()}
    assert req["path"] == "/secret-path-7" + probe_mod.STT_PROBE_SPEC["path"]
    assert headers["authorization"] == f"Bearer {TOKEN}"
    assert headers["content-type"].startswith("multipart/form-data; boundary=")
    body = req["body"]
    assert b"RIFF" in body and b'filename="probe.wav"' in body
    assert b'name="model"' in body and b"whisper-1" in body


def test_the_probe_asks_for_the_saved_model(client, stub):
    h = _key(client, "model@vexa.ai")
    r = client.put("/user/transcription", headers=h,
                   json={"url": stub["url"], "token": TOKEN, "model": "whisper-large-v3-turbo"})
    assert r.status_code == 200, r.text
    assert b"whisper-large-v3-turbo" in stub["requests"][-1]["body"]
    # A model change alone is a change of endpoint: it is judged, and a refusal keeps the old one.
    stub["status"] = 404
    assert client.put("/user/transcription", headers=h, json={"model": "not-served"}).status_code == 422
    assert b"not-served" in stub["requests"][-1]["body"]
    assert client.get("/user/transcription", headers=h).json()["model"] == "whisper-large-v3-turbo"


def test_a_language_only_update_does_not_probe(client, stub):
    h = _key(client, "lang@vexa.ai")
    assert client.put("/user/transcription", headers=h,
                      json={"url": stub["url"], "token": TOKEN}).status_code == 200
    hits = stub["hits"]
    stub["status"] = 401  # a probe now would refuse; none is sent
    r = client.put("/user/transcription", headers=h, json={"language": "de"})
    assert r.status_code == 200, r.text
    assert "probe" not in r.json()
    assert stub["hits"] == hits
    assert client.get("/user/transcription", headers=h).json()["url"] == stub["url"]


def test_the_probe_does_not_hold_the_row_lock(client, stub):
    """While the endpoint stalls, another write by the same person (it takes the row lock) finishes."""
    h = _key(client, "lock@vexa.ai")
    stub["gate"] = threading.Event()
    first, second = {}, {}

    def _slow_write():
        first["r"] = client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": TOKEN})

    def _language_write():
        second["r"] = client.put("/user/transcription", headers=h, json={"language": "fr"})

    t1 = threading.Thread(target=_slow_write, daemon=True)
    try:
        t1.start()
        for _ in range(200):  # wait until the probe has reached the stub and is stalled there
            if stub["hits"]:
                break
            time.sleep(0.05)
        assert stub["hits"] == 1
        t2 = threading.Thread(target=_language_write, daemon=True)
        t2.start()
        t2.join(timeout=10)
        assert not t2.is_alive(), "a same-user write waited on the stalled probe"
        assert second["r"].status_code == 200, second["r"].text
        assert "r" not in first  # the probed write is still waiting on the endpoint
    finally:
        stub["gate"].set()
    t1.join(timeout=20)
    assert first["r"].status_code == 200, first["r"].text
    got = client.get("/user/transcription", headers=h).json()
    assert got["url"] == stub["url"] and got["token_set"] is True


@contextmanager
def _a_save_that_waits_for_its_endpoint(client, stub, headers, change=None):
    """A save whose endpoint does not answer until the block ends; its answer comes under "r"."""
    before, saved, answers = stub["hits"], {}, threading.Event()
    stub["gate"] = answers

    def save():
        saved["r"] = client.put("/user/transcription", headers=headers,
                                json=change or {"url": stub["url"], "token": TOKEN})

    thread = threading.Thread(target=save, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if stub["hits"] > before:
                break
            time.sleep(0.05)
        assert stub["hits"] == before + 1 and "r" not in saved
        yield saved
    finally:
        answers.set()
        thread.join(timeout=20)


def test_a_check_under_way_holds_no_database_connection(client, stub, pg_async_url):
    app_db.configure(pg_async_url, pool_size=1, max_overflow=0)   # the whole service has one
    h = _key(client, "one-connection@vexa.ai")
    with _a_save_that_waits_for_its_endpoint(client, stub, h) as saved:
        started = time.monotonic()
        assert client.get("/user/transcription", headers=h).status_code == 200
        assert time.monotonic() - started < 5
    assert saved["r"].status_code == 200, saved["r"].text
    assert client.get("/user/transcription", headers=h).json()["url"] == stub["url"]


def test_saves_sent_at_the_same_time_are_all_stored(client, stub):
    h = _key(client, "at-once@vexa.ai")
    assert client.put("/user/transcription", headers=h, json={"url": stub["url"]}).status_code == 200
    url = stub["url"] + "-2"
    with _a_save_that_waits_for_its_endpoint(client, stub, h, {"url": url}) as first:
        with _a_save_that_waits_for_its_endpoint(client, stub, h, {"token": TOKEN}) as second:
            with _a_save_that_waits_for_its_endpoint(client, stub, h, {"model": "m"}) as third:
                hits = stub["hits"]
                fourth = client.put("/user/transcription", headers=h, json={"token": "another"})
                assert fourth.status_code == 429 and fourth.headers["Retry-After"]
                assert stub["hits"] == hits
    assert [save["r"].status_code for save in (first, second, third)] == [200, 200, 200]
    got = client.get("/user/transcription", headers=h).json()
    assert (got["url"], got["token_set"], got["model"]) == (url, True, "m")
    last = stub["requests"][-1]      # what is stored was checked whole
    assert last["path"].startswith("/secret-path-7-2/") and last["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert b"\r\nm\r\n" in last["body"]


def test_the_checks_at_once_are_bounded_for_a_person(client, stub, monkeypatch):
    monkeypatch.setattr(doors, "CHECKS_FOR_A_PERSON", 1)
    h = _key(client, "one-check@vexa.ai")
    other = _key(client, "somebody-else@vexa.ai")
    with _a_save_that_waits_for_its_endpoint(client, stub, h) as saved:
        second = client.put("/user/transcription", headers=h, json={"url": stub["url"], "token": "another"})
        assert second.status_code == 429 and second.headers["Retry-After"]
        assert stub["hits"] == 1
        # what asks nobody is written meanwhile, and another person's check goes on beside this one
        assert client.put("/user/transcription", headers=h, json={"language": "fr"}).status_code == 200
        with _a_save_that_waits_for_its_endpoint(client, stub, other) as others:
            pass
    assert saved["r"].status_code == others["r"].status_code == 200
    assert client.put("/user/transcription", headers=h, json={"token": "another"}).status_code == 200


def test_the_checks_at_once_are_bounded_over_all_people(client, stub, monkeypatch):
    monkeypatch.setattr(doors, "CHECKS_AT_ONCE", 1)
    first, other = _key(client, "bound-1@vexa.ai"), _key(client, "bound-2@vexa.ai")
    with _a_save_that_waits_for_its_endpoint(client, stub, first):
        assert client.put("/user/transcription", headers=other, json={"url": stub["url"]}).status_code == 429
        assert client.put("/user/transcription", headers=other, json={"url": ""}).status_code == 200  # asks nobody
    assert client.put("/user/transcription", headers=other, json={"url": stub["url"]}).status_code == 200


def _store_token(pg_url, email, token):
    """What another process of the service writes while a check is under way here. It fails when the check
    holds the row."""
    engine = create_engine(pg_url)
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '2s'"))
        conn.execute(text("UPDATE users SET data = jsonb_build_object('transcription_prefs', "
                          "jsonb_build_object('token', CAST(:token AS text))) WHERE email = :email"),
                     {"token": token, "email": email})
    engine.dispose()


def test_an_endpoint_changed_during_its_check_is_checked_again(client, stub, pg_url):
    h = _key(client, "changed@vexa.ai")
    stub["gate"] = threading.Event()
    saved = {}

    def save():
        saved["r"] = client.put("/user/transcription", headers=h, json={"url": stub["url"]})

    thread = threading.Thread(target=save, daemon=True)
    thread.start()
    for _ in range(200):
        if stub["hits"]:
            break
        time.sleep(0.05)
    _store_token(pg_url, "changed@vexa.ai", "from-elsewhere")
    stub["gate"].set()
    thread.join(timeout=20)
    assert saved["r"].status_code == 200, saved["r"].text
    assert [r["headers"].get("Authorization") for r in stub["requests"]] == [None, "Bearer from-elsewhere"]


def test_an_endpoint_that_changes_at_every_check_is_not_saved(client, stub, pg_url, monkeypatch):
    h = _key(client, "restless@vexa.ai")
    checks = []

    async def changes_meanwhile(url, token, model=""):
        checks.append(token)
        _store_token(pg_url, "restless@vexa.ai", f"token-{len(checks)}")
        return {"ok": True}

    monkeypatch.setattr(probe_mod, "probe_endpoint", changes_meanwhile)
    assert client.put("/user/transcription", headers=h, json={"url": stub["url"]}).status_code == 409
    assert len(checks) == 3
    assert client.get("/user/transcription", headers=h).json()["url"] is None
