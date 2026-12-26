"""`POST /recap` (calls/recap.py) and the contract recap.v1 (broker/contracts): off by default, the caller sends the words and
nothing else, one call to one address with the operator's key, two budgets a day, each way it can go wrong told apart, nothing in a
recap but text, and no text or key in any log. The model is an invented one."""
from __future__ import annotations

import base64
import json
import re
import threading
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from conftest import PQ_KEY, PQ_OTHER, pq_header
from test_config import env_for
from vexa_broker import main
from vexa_broker.calls import declared_call, recap, request as rr
from vexa_broker.config_preflight import ConfigError
from vexa_broker.connect import own_key
from vexa_broker.settings import RECAP_PRICES, Recap, load
from vexa_broker.store.metadata import open_schema

CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "recap.v1"
SCHEMA = json.loads((CONTRACT / "recap.schema.json").read_text())
GOLDEN = {p.stem: json.loads(p.read_text()) for p in sorted((CONTRACT / "golden").glob("*.json"))}
ASKED = GOLDEN["accept-01-a-call-to-recap"]["value"]
MADE = GOLDEN["accept-02-a-recap-with-its-cost"]["value"]["body"]["answer"]
KEY = "made-up-operator-key-0123456789"
ME, YOU = ASKED["as"], "22222222-2222-4222-8222-222222222222"
SECRET = "pineapple"                                     # stands in every transcript and every recap here, and in no log


def fits(part, value):
    errors = list(Draft202012Validator({**SCHEMA, "$ref": "#/$defs/" + part}).iter_errors(value))
    assert not errors, errors[0].message


def says(answer=None, *, stop="end_turn", usage=None, code=200, headers=None, text=None):
    """what the model's service answers"""
    text = json.dumps({**MADE, "title": SECRET} if answer is None else answer) if text is None else text
    raw = json.dumps({"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}], "stop_reason": stop,
                      "usage": {"input_tokens": 900, "output_tokens": 100} if usage is None else usage}).encode()
    return lambda request: httpx.Response(code, stream=httpx.ByteStream(raw), headers=headers or {})


class Model:
    def __init__(self):
        self.seen, self.answer, self.ip = [], says(), "93.184.216.34"

    def handler(self, request):
        self.seen.append(request)
        return self.answer(request)


@pytest.fixture
def model(monkeypatch):
    m = Model()
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(m.handler))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: [m.ip])
    return m


@pytest.fixture
def world(broker, model, tmp_path):
    core = Ed25519PrivateKey.generate()
    file = tmp_path / "recap.key"
    file.write_text(KEY + "\n")

    class Door:
        pub, _seen_sigs, _state_lock = core.public_key(), {}, threading.Lock()
        now = staticmethod(lambda: datetime.now(timezone.utc))
        verify = rr.Door.verify
        pq_mode, pq_keys = "off", []

    class World:
        at = 1_798_100_000.0
        door = Door()

        def set(self, **over):
            broker.settings = replace(broker.settings, recap=Recap(**{"on": True, "not_before": 0.0, "key_file": str(file), **over}))
            app = FastAPI()
            app.include_router(recap.build(broker, self.door, own_key._holds, clock=lambda: self.at))
            self.http = TestClient(app)
            return self

        def raw(self, body, *, sign=core, pq=None):
            headers = {"brain-signature": "ed25519=" + base64.urlsafe_b64encode(sign.sign(body)).decode().rstrip("=")}
            if pq is not None:
                headers["brain-signature-pq"] = pq_header(body, key=pq)
            return self.http.post("/recap", content=body, headers=headers)

        def ask(self, body=None, **over):
            value = {**(body or {**ASKED, "transcript": "Ana: " + SECRET}), "sent_at": datetime.now(timezone.utc).isoformat(), **over}
            r = self.raw(json.dumps(value, ensure_ascii=False).encode())
            assert KEY not in r.text
            fits("response", {"http": r.status_code, "body": r.json()})
            return r

        @staticmethod
        def used():
            rows = broker.sql("SELECT who, amount FROM recap_use", rows=True)
            return {r["who"]: r["amount"] for r in rows if not r["who"].startswith("sent:") and (r["amount"] or r["who"] == "all")}
    return World().set()


def why(response):
    return response.status_code, response.json()["reason"]


# ---- the contract --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("golden", [pytest.param(g, id=n) for n, g in GOLDEN.items()])
def test_each_example_has_its_verdict(golden):
    part = golden["schema"].split("/")[-1]
    ok = Draft202012Validator({**SCHEMA, "$ref": "#/$defs/" + part}).is_valid(golden["value"])
    assert ok == (golden["verdict"] == "accept")


@pytest.mark.parametrize("golden", [pytest.param(g, id=n) for n, g in GOLDEN.items() if "answered" in g])
def test_a_refused_request_reaches_no_model(world, model, golden):
    assert world.ask(golden["value"]).status_code == golden["answered"]["http"]
    assert not model.seen and not world.used()


def test_every_reason_is_in_the_contract():
    source = Path(recap.__file__).read_text()
    given = set(re.findall(r'NoRecap\("(\w+)"', source)) | set(re.findall(r'(?:TRIES|LOST - 1|tokens_\w+), "(\w+)"\)', source))
    assert given == {*SCHEMA["$defs"]["refused_reason"]["enum"], *SCHEMA["$defs"]["failed_reason"]["enum"]}


def test_the_contract_names_no_one_who_serves_a_model():
    text = " ".join(p.read_text() for p in CONTRACT.rglob("*") if p.is_file()).lower()
    served = {part for name in RECAP_PRICES for part in name.split("-") if part.isalpha()} | {"anthropic"}
    assert not [word for word in served if word in text]


# ---- the call ------------------------------------------------------------------------------------------------------------
def test_a_recap(world, model, capsys):
    r = world.ask()
    got = r.json()
    assert r.status_code == 200 and got["answer"] == {**MADE, "title": SECRET}
    usage = got["usage"]
    assert usage.pop("seconds") >= 0
    assert usage == {"model": "claude-sonnet-5-6", "input_tokens": 900, "output_tokens": 100, "micro_usd": (900 * 2 + 100 * 10) * 11 // 10}
    assert world.used() == {"all": 1000, "person:" + ME: 1000, "job:" + ASKED["job"]: 1}
    out = capsys.readouterr().out
    assert SECRET not in out and KEY not in out and '"input_tokens":900' in out and ASKED["job"] in out


def test_what_is_sent(world, model):
    world.ask()
    [request] = model.seen
    assert request.method == "POST" and request.headers["host"] == "api.anthropic.com" and request.url.path == "/v1/messages"
    assert request.headers["x-api-key"] == KEY and "authorization" not in request.headers
    sent = json.loads(request.content)
    assert set(sent) == {"model", "max_tokens", "system", "messages", "output_config", "inference_geo"}      # no tools, no stream
    assert sent["messages"] == [{"role": "user", "content": "Ana: " + SECRET}] and SECRET not in sent["system"]
    assert (sent["model"], sent["max_tokens"], sent["system"], sent["inference_geo"]) == ("claude-sonnet-5-6", 12000, recap.INSTRUCTION, "us")
    assert sent["output_config"] == {"effort": "medium", "format": {"type": "json_schema", "schema": recap.ANSWER}}


def test_the_effort_asked_is_the_setting(world, model):
    world.set(effort="low").ask()
    assert json.loads(model.seen[0].content)["output_config"]["effort"] == "low"


def test_the_form_asked_of_the_model_is_the_contracts():
    mine, theirs = recap.ANSWER, SCHEMA["$defs"]["recap"]
    assert mine["required"] == theirs["required"]
    for name in ("decisions", "actions"):
        assert mine["properties"][name]["items"]["required"] == theirs["properties"][name]["items"]["required"]


def test_the_model_is_told_to_keep_conditions():
    assert "Never leave out a condition, a maybe or an estimate" in recap.INSTRUCTION and "only_if" in recap.INSTRUCTION


@pytest.mark.parametrize("written,read", [
    ("https://example.org/pay", "example.org/pay"), ("see HTTPS://example.org now", "see example.org now"),
    ("hthttps://tps://example.org", "example.org"), ("://", None), ("[[Ana|1]]", "[Ana|1]"), ("[\u200b[Ana]]", "[Ana]"),
    ("[pay](example.org)", "[pay] (example.org)"), ("one\ntwo\u2028three\x00", "one two three"), ("\u202eabc\u2066", "abc"),
    ("\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645", "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645")])
def test_a_recap_holds_text_and_nothing_else(world, model, written, read):
    model.answer = says({**MADE, "actions": [{"what": written, "who": None, "due": " "}]})
    r = world.ask()                                                                     # the contract is checked there too
    if read is None:
        assert why(r) == (409, "bad_form")
    else:
        assert r.json()["answer"]["actions"] == [{"what": read, "who": None, "due": None}]


# ---- off, and who may ask ------------------------------------------------------------------------------------------------
def test_off_unless_switched_on(world, model):
    assert Recap().on is False
    assert why(world.set(on=False).ask()) == (409, "switched_off")
    assert not model.seen and not world.used()


def test_nothing_is_sent_before_the_time(world, model):
    assert Recap().not_before is None
    assert why(world.set(not_before=None).ask()) == (409, "not_yet")
    assert why(world.set(not_before=world.at + 1).ask()) == (409, "not_yet")
    assert not model.seen and not world.used()
    world.at += 1
    assert world.ask().status_code == 200


@pytest.mark.parametrize("file", ["", "/nonexistent/key"])
def test_no_key(world, model, file):
    assert why(world.set(key_file=file).ask()) == (409, "no_key") and not model.seen


@pytest.mark.parametrize("held", ["", "\n", "two words", "two\nlines", "cl\u00e9"])
def test_a_key_file_without_a_key(world, model, tmp_path, held):
    file = tmp_path / "other.key"
    file.write_text(held, encoding="utf-8")
    assert why(world.set(key_file=str(file)).ask()) == (409, "no_key") and not model.seen


def test_only_the_cores_signature_and_once(world, model):
    body = json.dumps({**ASKED, "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert world.raw(body, sign=Ed25519PrivateKey.generate()).status_code == 401
    assert world.http.post("/recap", content=body).status_code == 401
    assert world.raw(json.dumps(ASKED).encode()).status_code == 401                     # signed, and long ago
    assert not model.seen
    assert world.raw(body).status_code == 200 and world.raw(body).status_code == 401
    assert len(model.seen) == 1


def test_a_request_is_not_sent_again_after_a_restart(world, model):
    body = json.dumps({**ASKED, "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert world.raw(body).status_code == 200
    before = world.used()
    world.door._seen_sigs.clear()                                                       # what a restart forgets
    world.at += 86400                                                                   # and midnight does not help
    assert world.set().raw(body).status_code == 401 and len(model.seen) == 1 and world.used() == before


def test_the_second_signature_where_it_is_required(world, model):
    world.door.pq_mode, world.door.pq_keys = "require", [PQ_KEY.public_key()]

    def body():
        return json.dumps({**ASKED, "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert [world.raw(body(), pq=pq).status_code for pq in (None, PQ_OTHER, PQ_KEY)] == [401, 401, 200]


def test_a_broker_with_no_core(client):
    assert client.post("/recap", content=b"{}").status_code == 503


# ---- how much ------------------------------------------------------------------------------------------------------------
def test_a_long_call_in_any_script(world, model):
    world.set(characters=100_000, tokens_person=1_000_000)
    assert world.ask(transcript="\u0436" * 100_000).status_code == 200                        # past the size other calls may have
    escaped = json.dumps({**ASKED, "transcript": "\u0436" * 100_000, "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert len(escaped) > 600_000 and world.raw(escaped).status_code == 200              # as the core writes its calls
    assert why(world.ask(transcript="\u0436" * 100_001)) == (409, "too_long")
    assert world.raw(b"x" * (6 * 100_000 + 64 * 1024 + 1)).status_code == 413
    assert len(model.seen) == 2


def test_a_call_that_fits_in_no_day_is_too_long(world, model):
    world.set(tokens_person=100_000)
    r = world.ask(transcript="\u0436" * 50_000)
    assert why(r) == (409, "too_long") and "retry_after" not in r.json() and not model.seen and not world.used()


def test_a_long_call_fits_the_day_of_a_person():
    plain = Recap()
    assert plain.characters + recap.FRAMING + plain.tokens_out <= plain.tokens_person


def test_a_text_that_is_not_text(world, model):
    body = json.dumps({**ASKED, "transcript": "\ud800", "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert world.raw(body).status_code == 400 and not model.seen


def test_a_persons_day(world, model):
    world.set(tokens_person=17000)                      # the most one call can cost is a little over 16,000
    assert world.ask().status_code == 200
    r = world.ask(job=YOU)
    assert why(r) == (409, "person_budget_spent") and r.json()["retry_after"] == 86400 - int(world.at) % 86400
    assert world.ask(**{"as": YOU}).status_code == 200                                   # another person's day is their own
    world.at += 86400
    assert world.ask(job=YOU).status_code == 200


def test_the_deployments_day(world, model):
    world.set(tokens_all=17000)
    assert world.ask().status_code == 200
    before = world.used()
    r = world.ask(**{"as": YOU, "job": YOU})
    assert why(r) == (409, "budget_spent") and world.used() == before                    # refused: nothing is taken anywhere
    assert len(model.seen) == 1


def test_the_operator_is_told_before_the_day_is_spent(world, model, capsys):
    world.set(tokens_all=22000)
    world.ask()
    assert "budget_nearly_spent" not in capsys.readouterr().out
    model.answer = says(usage={"input_tokens": 5000, "output_tokens": 100})
    world.ask(job=YOU)
    assert "budget_nearly_spent" not in capsys.readouterr().out                         # 17,100 of 22,000 held
    assert why(world.ask(job=ME)) == (409, "budget_spent") and '"budget_spent"' in capsys.readouterr().out
    world.set(tokens_all=26000).ask(job=ME)
    assert "budget_nearly_spent" in capsys.readouterr().out


def test_a_job_is_sent_three_times_a_day(world, model):
    assert [world.ask().status_code for _ in range(3)] == [200] * 3
    assert why(world.ask()) == (409, "job_spent") and len(model.seen) == 3


def test_old_days_are_forgotten(world, broker):
    world.ask()
    world.at += 4 * 86400
    world.ask()
    assert len(broker.sql("SELECT DISTINCT day FROM recap_use", rows=True)) == 1


def test_two_at_once_for_a_person(world, model):
    inside, go = threading.Barrier(3), threading.Event()

    def slow(request):
        inside.wait(10)
        go.wait(10)
        return says()(request)
    model.answer = slow
    got = []
    running = [threading.Thread(target=lambda n=n: got.append(world.ask(job=n).status_code)) for n in (ME, YOU)]
    for t in running:
        t.start()
    inside.wait(10)
    third = world.ask()
    go.set()
    for t in running:
        t.join(10)
    model.answer = says()
    assert why(third) == (503, "too_many") and got == [200, 200] and world.ask().status_code == 200


# ---- what can go wrong ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("code,said,again", [(429, "7", 7), (529, None, 30), (500, "soon", 30), (503, "999999", 3600)])
def test_the_provider_is_busy(world, model, code, said, again):
    model.answer = says(code=code, headers={"retry-after": said} if said else {})
    r = world.ask()
    assert why(r) == (503, "provider_busy") and r.json()["retry_after"] == again
    assert not any(world.used().values())                                                # nothing was charged


@pytest.mark.parametrize("fault", [httpx.ConnectError("x"), httpx.ConnectTimeout("x")])
def test_the_provider_is_not_reached(world, model, fault):
    def fail(request):
        raise fault
    model.answer = fail
    assert why(world.ask()) == (503, "provider_busy") and not any(world.used().values())


def test_an_address_inside_is_never_called(world, model):
    model.ip = "10.0.0.1"
    assert why(world.ask()) == (503, "provider_busy") and not model.seen


def test_an_answer_that_was_lost_stays_counted(world, model):
    def fail(request):
        raise httpx.ReadTimeout("x")
    model.answer = fail
    assert why(world.ask()) == (503, "no_answer")
    most = len("Ana: " + SECRET) + recap.FRAMING + 12000
    assert world.used() == {"all": most, "person:" + ME: most, "job:" + ASKED["job"]: 1, "lost:" + ME: 1}
    model.answer = says(code=504)
    assert why(world.ask()) == (503, "no_answer") and world.used()["all"] == 2 * most
    assert why(world.ask(job=YOU)) == (503, "no_answer")
    assert why(world.ask(job=ME)) == (409, "person_budget_spent") and len(model.seen) == 3
    model.answer = says()
    assert world.ask(**{"as": YOU, "job": ME}).status_code == 200                        # another person's are their own


def test_an_answer_without_end(world, model, monkeypatch):
    monkeypatch.setattr(recap, "MOST_ANSWER", 100)
    assert why(world.ask()) == (503, "no_answer")


@pytest.mark.parametrize("code", [400, 404, 413, 302])
def test_the_provider_refuses(world, model, code, capsys):
    model.answer = says(code=code, headers={"location": "https://example.org/"})
    r = world.ask()
    assert why(r) == (409, "request_refused") and "usage" not in r.json() and len(model.seen) == 1
    assert world.used()["all"] == 0 and '"request_refused"' in capsys.readouterr().out


@pytest.mark.parametrize("code", [401, 402, 403])
def test_a_key_the_provider_does_not_take(world, model, code, tmp_path, capsys):
    model.answer = says(code=code)
    r = world.ask()
    assert why(r) == (409, "key_refused") and r.json()["retry_after"] == recap.KEY_REST and world.used() == {"all": 0}
    out = capsys.readouterr().out
    assert '"broker_fault"' in out and '"key_refused"' in out and KEY not in out
    assert why(world.ask(**{"as": YOU, "job": YOU})) == (409, "key_refused") and len(model.seen) == 1       # nobody else's is sent
    model.answer = says()
    (tmp_path / "recap.key").write_text("another-made-up-key")
    assert world.ask().status_code == 200                                               # a new key at once
    (tmp_path / "recap.key").write_text(KEY)
    world.at += recap.KEY_REST
    assert world.ask().status_code == 200                                               # the same one after its rest


def test_the_model_declines(world, model):
    model.answer = says(stop="refusal", text="")
    r = world.ask()
    assert why(r) == (409, "content_refused") and r.json()["usage"]["input_tokens"] == 900 and world.used()["all"] == 1000


BAD = {"no text": "", "not json": "Here is the recap", "a list": [], "a key more": {**MADE, "note": "x"}, "a blank title": {**MADE, "title": " "},
       "a key less": {k: v for k, v in MADE.items() if k != "questions"}, "a long summary": {**MADE, "summary": "x" * 2001}, "a long title": {**MADE, "title": "x" * 201},
       "a long entry": {**MADE, "questions": ["x" * 501]}, "a bare decision": {**MADE, "decisions": ["x"]},
       "too many": {**MADE, "questions": ["x"] * 51}, "no person": {**MADE, "actions": [{"what": "x", "due": None}]},
       "a number": {**MADE, "questions": [1]}, "the key": {**MADE, "summary": KEY}}


@pytest.mark.parametrize("bad", BAD.values(), ids=BAD)
def test_an_answer_not_in_the_form(world, model, bad, capsys):
    model.answer = says(text=bad) if isinstance(bad, str) else says(bad)
    r = world.ask()
    assert why(r) == (409, "bad_form") and r.json()["usage"]["output_tokens"] == 100 and world.used()["all"] == 1000
    assert KEY not in capsys.readouterr().out


@pytest.mark.parametrize("stop", ["max_tokens", "model_context_window_exceeded"])
def test_an_answer_that_was_cut(world, model, stop):
    model.answer = says(stop=stop)                                                      # a whole recap in it is still no recap
    r = world.ask()
    assert why(r) == (409, "answer_cut") and r.json()["usage"]["output_tokens"] == 100 and world.used()["all"] == 1000


@pytest.mark.parametrize("stop", ["schema_enforcement_failed", SECRET, None])
def test_an_answer_that_did_not_end(world, model, stop, capsys):
    model.answer = says(stop=stop)
    assert why(world.ask()) == (409, "bad_form") and SECRET not in capsys.readouterr().out


@pytest.mark.parametrize("usage", [{}, {"input_tokens": -1, "output_tokens": 1}, {"input_tokens": True, "output_tokens": 1}, []])
def test_a_cost_nobody_says_stays_counted(world, model, usage):
    model.answer = says(usage=usage)
    r = world.ask()
    assert why(r) == (409, "bad_form") and "usage" not in r.json() and world.used()["all"] > 16000


def test_cached_tokens_are_counted(world, model):
    model.answer = says(usage={"input_tokens": 1, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 4})
    assert world.ask().json()["usage"]["input_tokens"] == 6 and world.used()["all"] == 10


def test_the_brokers_database_does_not_answer(world, model, broker):
    broker.sql("DROP TABLE recap_use")
    assert why(world.ask()) == (503, "store_unavailable") and not model.seen


# ---- the settings --------------------------------------------------------------------------------------------------------
def test_the_settings(tmp_path):
    env, _ = env_for(tmp_path)
    assert load(env).recap == Recap()
    got = load({**env, "VEXA_CONNECTIONS_RECAP": "on", "VEXA_CONNECTIONS_RECAP_MODEL": "claude-opus-5-6",
                "VEXA_CONNECTIONS_RECAP_CHARACTERS": "10", "VEXA_CONNECTIONS_RECAP_REGION": "global", "VEXA_CONNECTIONS_RECAP_EFFORT": "low",
                "VEXA_CONNECTIONS_RECAP_NOT_BEFORE": "2030-01-31T09:00:00Z"}).recap
    assert (got.on, got.key_file, got.characters, got.not_before) == (True, "", 10, 1_896_080_400.0)    # no key: refused at the call
    assert got.effort == "low"
    assert got.cost(1, 1) == 24 and replace(got, region="us").cost(1, 1) == 27           # 26.4, rounded up


@pytest.mark.parametrize("key,value", [("", "yes"), ("_MODEL", "another"), ("_REGION", "eu"), ("_EFFORT", "max"), ("_NOT_BEFORE", "2030-01-31"),
                                       ("_NOT_BEFORE", "2030-02-31T09:00:00Z"), ("_NOT_BEFORE", "2030-01-31T09:00:00+02:00"), ("_CHARACTERS", "0"), ("_CHARACTERS", "1000001"),
                                       ("_TOKENS_OUT", "32001"), ("_TOKENS_PERSON", "1e6"), ("_TOKENS_ALL", "all")])
def test_a_setting_that_cannot_be_read(tmp_path, key, value):
    env, _ = env_for(tmp_path, **{"VEXA_CONNECTIONS_RECAP" + key: value})
    with pytest.raises(ConfigError, match="VEXA_CONNECTIONS_RECAP" + key):
        main.build_app(env)


@pytest.mark.parametrize("person,everyone,starts", [("500", "1000", True), ("501", "1000", False), (None, "999999", False),
                                                    ("2500001", None, False), ("2500000", None, True)])
def test_one_persons_day_is_at_most_half_of_the_deployments(tmp_path, person, everyone, starts):
    env, _ = env_for(tmp_path, VEXA_CONNECTIONS_RECAP_TOKENS_PERSON=person, VEXA_CONNECTIONS_RECAP_TOKENS_ALL=everyone)
    if starts:
        load(env)
    else:
        with pytest.raises(ConfigError, match="at most half of VEXA_CONNECTIONS_RECAP_TOKENS_ALL"):
            load(env)


def test_the_operator_reads_how_many_people_use_up_a_day():
    lines = {k["key"]: k for k in json.loads((Path(main.__file__).parent / "config.v1.json").read_text())["keys"]}
    line = lines["VEXA_CONNECTIONS_RECAP_TOKENS_ALL"]
    assert line["default"] == f"`{Recap().tokens_all}`"
    assert f"{Recap().tokens_all // Recap().tokens_person} with the defaults" in line["description"]
    for name in ("model", "effort", "tokens_out"):
        assert lines["VEXA_CONNECTIONS_RECAP_" + name.upper()]["default"] == f"`{getattr(Recap(), name)}`"


def test_an_older_database_gains_the_table(broker):
    broker.sql("DROP TABLE recap_use")
    c = broker.db()
    open_schema(c)
    c.commit()
    c.close()
    assert broker.sql("SELECT count(*) AS n FROM recap_use", one=True) == {"n": 0}
