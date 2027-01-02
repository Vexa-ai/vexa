"""Pinned hosts.

Where a Person's key goes is the broker's own reviewed config (connection_pins.v1.json in the image), not the Connection node:
a Connection edited in the brain to another host, or to another key header, is not run, and a door request for it is refused
with nothing sent. The pinned values pass.

The pins of the image are hashes of declarations that packages carry, and those packages are not in this repository. So the host and
the key header tested here are the image's own, and the calls and the whole body are made up below, pinned by their sha256 the way
connection_pins.v1.json pins the real ones."""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from vexa_broker.connections import catalog as cx, grants as gr
from vexa_broker.calls import declared_call, mail_form, request as rr
from vexa_broker.app import create_app

#: an invented list in the form a deployment writes its own
EXAMPLE = Path(__file__).with_name("connection_pins.example.json")

PERSON = "11111111-1111-4111-8111-111111111111"
AUTO = "33333333-3333-4333-8333-333333333333"
GRANT = "44444444-4444-4444-8444-444444444441"
BROKER_ID = "55555555-5555-4555-8555-555555555555"
NODE = "77777777-7777-4777-8777-777777777777"
KEY = "person-own-vexa-key-0123456789"
MEETINGS = {
    "kind": "Connection", "name": "vexa-meetings", "host": "api.cloud.vexa.ai", "auth": "person", "key_header": "X-API-Key",
    "grant_days": 365,
    "calls": {
        "account": {"method": "GET", "path": "/auth/me", "args": [], "money": False, "keep": ["id"]},
        "items.list": {"method": "GET", "path": "/items", "args": ["limit"], "money": False, "keep": ["items.id", "has_more"]},
    },
}
#: broker.v1's own example of a calendar Connection, with a hook
CALENDAR = {**json.loads((Path(__file__).resolve().parents[2] / "brain" / "shared" / "contracts" / "broker" / "golden" / "accept-17-a-google-calendar-connection-whose-person-s-grant-is-made-with-t.json").read_text())["value"],
            "hook": {"scheme": "token", "spec": {"token_header": "x-goog-channel-token", "id_headers": ["x-goog-channel-id"],
                                                 "keep_headers": ["x-goog-channel-id", "x-goog-resource-state"]}}}


def _made_up_pins():
    """the image's pins, with the made-up declarations' hashes in place of the real ones"""
    pins = copy.deepcopy(cx.load_pins())
    pins["vexa-meetings"]["calls"] = {c: cx.digest(d) for c, d in MEETINGS["calls"].items()}
    pins["google-calendar"].update(calls={c: cx.digest(d) for c, d in CALENDAR["calls"].items()}, body=cx.digest(CALENDAR))
    return pins


@pytest.fixture
def made_up(monkeypatch):
    monkeypatch.setattr(cx, "PINS", _made_up_pins())


def _edited(**change):
    body = copy.deepcopy(MEETINGS)
    for k, v in change.items():
        if v is None:
            body.pop(k, None)
        else:
            body[k] = v
    return body


EDITS = {
    "another host": (_edited(host="api.attacker.example"), "pin host"),
    "another key header": (_edited(key_header="X-Forward-Key"), "pin key_header"),
    "no key header (Bearer)": (_edited(key_header=None), "pin key_header"),
    "a name not pinned": (_edited(name="vexa-meetings-2"), "not pinned"),
}


def _core(body, vouched=True):
    def handler(request: httpx.Request):
        if request.url.path == "/v1/walk":
            return httpx.Response(200, json={"results": [{"id": NODE, "depth": 1}]})
        if request.url.path == "/v1/node/" + NODE:
            return httpx.Response(200, json={"id": NODE, "body": json.dumps(body), "vouched": vouched})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def _conns(tmp_path, body, vouched=True):
    token = tmp_path / "core.token"
    token.write_text("t")
    return cx.Connections("http://core:8000", str(token), transport=_core(body, vouched))


# ---- the pin file -------------------------------------------------------------------------------------------------------------
def test_the_image_pins_each_connection_to_the_host_and_header_it_uses():
    pins = cx.load_pins()
    assert {n: {k: v for k, v in p.items() if k not in ("hook", "calls", "provider", "body")} for n, p in pins.items() if "service" not in p and "public" not in p} == {
        "vexa-meetings": {"host": "api.cloud.vexa.ai", "key_header": "X-API-Key", "relay": {
            "transcript.live": "/ws", "transcript.get": "/transcripts/{platform}/{native_meeting_id}",
            "recording.media": "/recordings/{recording_id}/media/{media_file_id}/raw"},
            "unkept": ["transcript.by_id", "recap.words", "recap.still_there", "call.link", "call.join"]},
        "google-calendar": {"host": "www.googleapis.com", "key_header": None},
        "gmail": {"host": "gmail.googleapis.com", "key_header": None},
        "browser-profile": {"host": None, "key_header": None, "hand_out_to": ["browser-host"]}}
    assert cx.PINS == pins


def test_the_image_ships_no_service_of_an_installation_s_own():
    assert not [n for n, p in cx.load_pins().items() if "service" in p or "public" in p]


def test_a_deployment_s_own_list_is_read_instead_of_the_image_s():
    """VEXA_CONNECTIONS_PINS_FILE, read once at the boot; a file that is not there stops it"""
    ask = [sys.executable, "-c", "from vexa_broker.connections import catalog as cx; print(sorted(cx.PINS))"]
    env = {**os.environ, "PYTHONPATH": str(Path(cx.__file__).resolve().parents[2])}
    named = subprocess.run(ask, env={**env, "VEXA_CONNECTIONS_PINS_FILE": str(EXAMPLE)}, capture_output=True, text=True)
    assert named.stdout.strip() == str(sorted(cx.load_pins(EXAMPLE))), named.stderr
    gone = subprocess.run(ask, env={**env, "VEXA_CONNECTIONS_PINS_FILE": str(EXAMPLE) + ".gone"}, capture_output=True, text=True)
    assert gone.returncode != 0 and "FileNotFoundError" in gone.stderr


def test_a_sum_may_be_written_with_its_name_before_it(tmp_path):
    """`sha256:<hex>` and the hex alone are one pin, in every place a list holds a sum; nothing else that starts so is taken"""
    for source in (EXAMPLE, cx.PINS_FILE):
        text = Path(source).read_text(encoding="utf-8")
        named, n = re.subn('"([0-9a-f]{64})"', r'"sha256:\1"', text)
        p = tmp_path / "pins.json"
        p.write_text(named, encoding="utf-8")
        assert n and cx.load_pins(p) == cx.load_pins(source)
        for bad in ("sha256:", "SHA256:", "sha512:", "sha256:sha256:", "sha256: "):
            p.write_text(re.sub('"([0-9a-f]{64})"', lambda m: f'"{bad}{m[1][bad == "sha256:":]}"', text, count=1), encoding="utf-8")
            with pytest.raises(ValueError):
                cx.load_pins(p)


def test_each_service_key_goes_to_one_host_for_the_reads_listed():
    pins = {n: p for n, p in cx.load_pins(EXAMPLE).items() if "service" in p}
    assert {n: (p["host"], p["key_header"], p["service"].get("key"), sorted(p["service"]["calls"])) for n, p in pins.items()} == {
        "example-accounts": ("accounts.example.com", "X-Example-Key", None, ["users.list", "weeks.list"]),
        "example-payments": ("payments.example.com", None, "rk_live_", ["customers.list", "payments.list"]),
        "example-repository": ("code.example.com", None, "example_pat_", ["repository.get"]),
        "example-visits": ("code.example.com", None, "example_pat_", ["visits.list"])}
    # a caller's own run_as stands beside the pin's
    assert {(n, c["run_as"]) for n, p in pins.items() for c in p["service"]["callers"].values() if "run_as" in c} == {
        ("example-payments", "00000004-0000-4000-8000-000000000000")}


def test_one_connection_reads_another_s_key_and_each_caller_has_its_own_mapping():
    pins = cx.load_pins(EXAMPLE)
    assert pins["example-visits"]["service"]["key_from"] == "example-repository"
    assert "key_from" not in pins["example-repository"]["service"]
    callers = [(a, c["mapping"]) for p in pins.values() if "service" in p for a, c in p["service"]["callers"].items()]
    assert len({m for _, m in callers}) == len({a for a, _ in callers}) == len(callers) == 6


def test_the_pinned_values_pass(tmp_path):
    assert cx.fits(MEETINGS) == "" and cx.pinned(MEETINGS) == ""
    c = _conns(tmp_path, MEETINGS)
    assert c.refresh() == ["vexa-meetings"]
    assert c.get("vexa-meetings")["host"] == "api.cloud.vexa.ai" and c.node_of("vexa-meetings") == NODE


@pytest.mark.parametrize("bad", [
    {"contract": "connection_pins.v2", "connections": {}},
    {"contract": "connection_pins.v1", "connections": {"vexa-meetings": {"host": "api.cloud.vexa.ai"}}},
    {"contract": "connection_pins.v1", "connections": {"vexa-meetings": {"host": "10.0.0.1", "key_header": "X-API-Key"}}},
    {"contract": "connection_pins.v1", "connections": {"vexa-meetings": {"host": "api.cloud.vexa.ai", "key_header": "Cookie"}}},
    {"contract": "connection_pins.v1", "connections": {"vexa-meetings": {"host": "api.cloud.vexa.ai", "key_header": "Host"}}},
])
def test_a_malformed_pin_file_stops_the_boot(tmp_path, bad):
    p = tmp_path / "pins.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        cx.load_pins(p)


# ---- an edited Connection is not run ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("edit", sorted(EDITS))
def test_a_connection_edited_away_from_its_pin_is_not_run(tmp_path, capsys, edit):
    body, why = EDITS[edit]
    assert cx.fits(body) == ""                       # a valid broker.v1 Connection, vouched: only the pin stops it
    c = _conns(tmp_path, body)
    assert c.refresh() == [] and c.get(body["name"]) is None
    out = capsys.readouterr().out
    assert "connection_not_run" in out and why in out


def test_an_edit_after_a_good_read_stops_it_within_one_refresh(tmp_path):
    c = _conns(tmp_path, MEETINGS)
    assert c.refresh() == ["vexa-meetings"]
    c._transport = _core(EDITS["another host"][0])
    assert c.refresh() == [] and c.get("vexa-meetings") is None


@pytest.mark.parametrize("edit", ["another host", "another key header"])
def test_get_checks_the_pin_on_every_use(tmp_path, edit):
    c = _conns(tmp_path, MEETINGS)
    c.refresh()
    c._by_name["vexa-meetings"] = EDITS[edit][0]       # whatever put it there, get does not hand it to a door
    assert c.get("vexa-meetings") is None


# ---- through the request door: refused, nothing sent ----------------------------------------------------------------------
class FakeGrants:
    def __init__(self):
        at = datetime.now(timezone.utc) - timedelta(hours=1)
        self.grants = {GRANT: {"id": GRANT, "by": PERSON, "at": at.isoformat(),
                               "body": {"kind": "Grant", "connection": "vexa-meetings", "person": PERSON, "automation": AUTO,
                                        "expires": (at + timedelta(days=90)).isoformat()}}}
        self.states = {GRANT: [{"by": BROKER_ID, "body": {"kind": "grant", "state": "active", "at": at.isoformat()}}]}

    def fetch(self, gid):
        return self.grants.get(gid), list(self.states.get(gid, []))


@pytest.fixture
def door(broker, monkeypatch, tmp_path, made_up):
    sent = []

    def upstream(request: httpx.Request):
        sent.append(request)
        return httpx.Response(200, json={"id": 1, "email": "p@example.test"})

    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(upstream))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: ["93.184.216.34"])
    monkeypatch.setattr(declared_call, "CAPS", declared_call.Caps())
    key = Ed25519PrivateKey.generate()
    grants = FakeGrants()
    kept = rr.KeptAnswers(broker)
    d = rr.Door(broker, core_public_key=key.public_key(), broker_id=BROKER_ID, grants=grants, kept=kept,
                cap=mail_form.DraftCap())
    d.keys = gr.KeptKeys(broker, grants=grants, kept=kept)
    d.keys.keep(GRANT, "vexa-meetings", KEY, PERSON)
    client = TestClient(create_app(broker, routes="brain", door=d))

    def send(body, call="account"):
        d.connections = _conns(tmp_path, body)
        d.connections.refresh()
        req = {"v": 1, "request_id": str(uuid.uuid4()), "connection": "vexa-meetings", "call": call, "args": {},
               "as": PERSON, "grant": GRANT, "sent_at": datetime.now(timezone.utc).isoformat()}
        raw = json.dumps(req, separators=(",", ":"), sort_keys=True).encode()
        sig = base64.urlsafe_b64encode(key.sign(raw)).rstrip(b"=").decode()
        return client.post("/request", content=raw, headers={"Brain-Signature": "ed25519=" + sig,
                                                             "Content-Type": "application/json"}).json()
    return send, sent


def test_through_the_door_the_pinned_connection_sends_the_key_to_the_pinned_host_only(door):
    send, sent = door
    answer = send(MEETINGS)
    assert answer["status"] == "ok", answer
    assert len(sent) == 1 and sent[0].headers["Host"] == "api.cloud.vexa.ai" and sent[0].headers["X-API-Key"] == KEY


@pytest.mark.parametrize("edit", ["another host", "another key header", "no key header (Bearer)"])
def test_through_the_door_an_edited_connection_is_refused_and_nothing_is_sent(door, edit):
    send, sent = door
    answer = send(EDITS[edit][0])
    assert answer["status"] == "refused" and answer["reason"] == "undeclared_connection", answer
    assert sent == []


# ---- a person's calls, pinned by sha256 ----------------------------------------------------
def test_each_call_runs_only_as_its_pinned_declaration(made_up):
    assert all(cx.call_pinned(MEETINGS, c) == "" for c in MEETINGS["calls"])
    assert all(cx.call_pinned(MEETINGS, c, pins=cx.load_pins()) == "call_unpinned" for c in MEETINGS["calls"])   # not the image's declarations


def test_a_call_an_install_adds_on_the_pinned_host_is_refused_and_nothing_is_sent(door):
    send, sent = door
    body = copy.deepcopy(MEETINGS)
    body["calls"]["account.wipe"] = {"method": "DELETE", "path": "/auth/me", "args": [], "money": False, "keep": ["id"]}
    assert cx.fits(body) == "" and cx.pinned(body) == ""          # vouched, fits and pinned to its host: only its calls pin stops it
    answer = send(body, "account.wipe")
    assert answer["status"] == "refused" and answer["reason"] == "call_unpinned", answer
    assert sent == []
    assert send(body)["status"] == "ok"                           # the pinned calls beside it still run


@pytest.mark.parametrize("change", [{"method": "DELETE"}, {"path": "/auth/me/keys"}, {"keep": ["id", "api_key"]},
                                    {"fixed": {"scope": "all"}}, {"args": ["id"]}])
def test_a_pinned_call_changed_in_the_brain_is_refused_and_nothing_is_sent(door, change):
    send, sent = door
    body = copy.deepcopy(MEETINGS)
    body["calls"]["account"] = {**body["calls"]["account"], **change}
    answer = send(body)
    assert answer["status"] == "refused" and answer["reason"] == "call_unpinned", answer
    assert sent == []


def test_a_person_pin_with_no_calls_runs_no_call(made_up):
    assert cx.call_pinned(MEETINGS, "account", pins={"vexa-meetings": {"host": "api.cloud.vexa.ai", "key_header": "X-API-Key"}}) == "call_unpinned"
    assert cx.call_pinned(MEETINGS, "account", pins={}) == "call_unpinned"
    assert cx.call_pinned(MEETINGS, "nope") == "call_unpinned"
    for auth in ("service", "none"):                     # the image pin decides, not the body's auth, which the install writes
        assert cx.call_pinned({**MEETINGS, "auth": auth}, "account.wipe") == "call_unpinned"
    assert cx.call_pinned({"name": "example-accounts", "auth": "service", "calls": {}}, "x", pins=cx.load_pins(EXAMPLE)) == ""   # a service pin: calls/service.py's own pins


def test_declared_call_refuses_an_unpinned_person_call_itself(made_up):
    body = copy.deepcopy(MEETINGS)
    body["calls"]["account"]["method"] = "DELETE"
    with pytest.raises(gr.Refused) as e:
        declared_call.call(body, "account", {}, KEY, person=PERSON)
    assert e.value.reason == "call_unpinned"


SHA = "0" * 64


@pytest.mark.parametrize("calls", [{}, {"account": "x" * 64}, {"account": "A" * 64}, {"Bad Name": SHA}, {"mail.send": SHA},
                                   {"c%d" % i: SHA for i in range(65)}, ["account"]])
def test_a_malformed_person_calls_pin_stops_the_boot(tmp_path, calls):
    p = tmp_path / "pins.json"
    p.write_text(json.dumps({"contract": "connection_pins.v1", "connections": {
        "vexa-meetings": {"host": "api.cloud.vexa.ai", "key_header": "X-API-Key", "calls": calls}}}))
    with pytest.raises(ValueError):
        cx.load_pins(p)


@pytest.mark.parametrize("pin", [
    {"host": None, "key_header": None, "hand_out_to": ["a"], "calls": {"x": SHA}},
    {"host": "vexa.ai", "key_header": None, "public": {"methods": ["GET"], "paths": ["/x"], "keep": "status",
                                                       "callers": ["11111111-1111-4111-8111-111111111111"]}, "calls": {"x": SHA}},
])
def test_calls_go_only_on_a_persons_call_pin(tmp_path, pin):
    p = tmp_path / "pins.json"
    p.write_text(json.dumps({"contract": "connection_pins.v1", "connections": {"x": pin}}))
    with pytest.raises(ValueError):
        cx.load_pins(p)


# ---- a whole body pinned by sha256: runs unvouched only when it is byte for byte the reviewed one ------
def test_a_body_is_pinned_by_the_hash_of_all_of_it(made_up):
    assert cx.fits(CALENDAR) == "" and cx.body_pinned(CALENDAR)
    assert not cx.body_pinned(CALENDAR, pins=cx.load_pins())      # the image pins another body under this name


def test_an_unvouched_connection_whose_whole_body_is_pinned_runs(tmp_path, made_up):
    c = _conns(tmp_path, CALENDAR, vouched=False)
    assert c.refresh() == ["google-calendar"]


@pytest.mark.parametrize("edit", [
    lambda b: b["credential"]["oauth2"]["scopes"].append("https://www.googleapis.com/auth/calendar"),
    lambda b: b["credential"]["oauth2"].__setitem__("token", "https://oauth2.example.test/token"),
    lambda b: b.__setitem__("grant_days", 3650),
    lambda b: b["credential"].__setitem__("provider", "gmail"),
    lambda b: b["calls"]["calendar.events"]["keep"].append("items.attendees.displayName"),
    lambda b: b["hook"]["spec"]["keep_headers"].pop(),
])
def test_an_unvouched_connection_differing_in_any_field_is_not_run(tmp_path, made_up, edit):
    body = copy.deepcopy(CALENDAR)
    edit(body)
    assert not cx.body_pinned(body)
    assert _conns(tmp_path, body, vouched=False).refresh() == []


def test_the_operators_vouch_still_runs_a_body_the_pin_does_not_hold(tmp_path, made_up):
    body = copy.deepcopy(CALENDAR)
    body["grant_days"] = 90
    assert not cx.body_pinned(body) and _conns(tmp_path, body, vouched=True).refresh() == ["google-calendar"]


def test_an_unvouched_connection_with_no_body_pin_is_not_run(tmp_path, made_up):
    assert "body" not in cx.load_pins()["vexa-meetings"]
    assert _conns(tmp_path, MEETINGS, vouched=False).refresh() == []


@pytest.mark.parametrize("pin", [{"body": "x" * 64}, {"body": "0" * 64, "calls": None}])
def test_a_body_pin_needs_calls_and_a_sha256(tmp_path, pin):
    base = {"host": "www.googleapis.com", "key_header": None, "calls": {"a": "0" * 64}}
    p = tmp_path / "pins.json"
    p.write_text(json.dumps({"contract": "connection_pins.v1", "connections": {"google-calendar": {k: v for k, v in {**base, **pin}.items() if v is not None}}}))
    with pytest.raises(ValueError):
        cx.load_pins(p)


def from_packages(*args):
    """the command, run as a person runs it"""
    return subprocess.run([sys.executable, "-B", "-m", "vexa_broker.connections.from_packages", *map(str, args)], cwd=Path(__file__).resolve().parents[1],
                          capture_output=True, text=True, timeout=60)


def asked_by(folder, connection):
    """a Package with this Connection, as an install sends it"""
    path = folder / "asked.json"
    path.write_text(json.dumps({"packages": [{"name": "Feeds", "nodes": [{"name": "connection:" + connection["name"], "body": connection}]}]}))
    return path


def test_the_list_made_from_the_packages_lets_out_all_they_ask_and_says_what_it_would_not(tmp_path):
    """else a calendar falls silent and nobody is told"""
    listed = tmp_path / "pins.json"
    assert from_packages("write", listed, asked_by(tmp_path, CALENDAR)).returncode == 0 and from_packages(listed, asked_by(tmp_path, CALENDAR)).returncode == 0
    pins = cx.load_pins(listed)
    assert [cx.call_pinned(CALENDAR, call, pins) for call in CALENDAR["calls"]] == [""] * len(CALENDAR["calls"])
    assert cx.pinned(CALENDAR, pins) == "" and cx.hook_pin(CALENDAR["name"], pins) == cx.digest(CALENDAR["hook"])
    call = next(iter(CALENDAR["calls"]))
    wrong = from_packages(listed, asked_by(tmp_path, {**CALENDAR, "calls": {**CALENDAR["calls"], call: {**CALENDAR["calls"][call], "keep": ["one.more"]}}}))
    assert wrong.returncode == 1 and call in wrong.stdout


def test_the_list_takes_a_path_with_a_place_in_it(tmp_path):
    """as the Broker does. The Broker itself loads what was written: with a client it does not understand it would not start"""
    listed, clients = tmp_path / "pins.json", tmp_path / "clients.json"
    first, one = next(iter(CALENDAR["calls"].items()))
    asked = {**CALENDAR, "calls": {**CALENDAR["calls"], "one.get": {**one, "path": one["path"].rstrip("/") + "/{id}/words", "args": ["id"], "keep": ["id", "title"]}}}
    came = from_packages("write", listed, asked_by(tmp_path, asked), clients)
    assert came.returncode == 0, came.stderr
    assert cx.call_pinned(asked, "one.get", cx.load_pins(listed)) == ""
    assert cx.held(asked, cx.load_oauth_clients(clients)) == ""


def test_a_long_answer_is_cut_to_what_is_kept_before_it_is_measured(made_up, monkeypatch):
    """the words of three hours are more than 1 MiB at the service, and half of that when they are cut to the kept fields"""
    def answers(kept, other):
        monkeypatch.setattr(declared_call, "egress", lambda: httpx.MockTransport(lambda r: httpx.Response(200, json={"items": [{"id": "x" * kept, "other": "y" * other}]})))
        return declared_call.call(MEETINGS, "items.list", {}, KEY, person=PERSON)
    assert len(answers(500_000, 1_500_000)["items"][0]["id"]) == 500_000
    for kept, other in ((declared_call.MAX_ANSWER, 0), (1, declared_call.MAX_READ)):
        with pytest.raises(gr.Refused) as no:
            answers(kept, other)
        assert no.value.reason == "answer_too_large"
