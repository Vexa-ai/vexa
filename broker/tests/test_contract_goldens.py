"""The contracts' own examples, given to the broker's code: broker.v1 (a request, a stream, a file, and what the broker asks the Brain),
gateway-identity.v1 (who is calling) and e2e-runner.v1 (the ask for a test account and its answer). An example changed on one side only fails here."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import jsonschema
import pytest

from vexa_broker.calls import file, lines, request
from vexa_broker.connections import catalog, limits
from vexa_broker.connections.grants import CoreWriter, Refused
from vexa_broker.door import identity_token
from vexa_broker.e2e import runner
from vexa_broker.google import link_hosts
from vexa_broker.hooks.facts import CoreFacts

ROOT = Path(__file__).resolve().parents[2]
BROKER = ROOT / "brain" / "shared" / "contracts" / "broker" / "golden"
IDENTITY = ROOT / "meetings" / "shared" / "contracts" / "gateway-identity.v1" / "golden"
RUNNER = ROOT / "broker" / "contracts" / "e2e-runner.v1"
SHAPES = {"request": request._shape, "stream": lines.shape, "bytes": file.shape}


def _examples(folder: Path, shapes) -> list:
    all_ = [(p.name, json.loads(p.read_text())) for p in sorted(folder.glob("*.json"))]
    return [pytest.param(d["schema"].rsplit("/", 1)[-1], d, id=name) for name, d in all_ if isinstance(d, dict) and d["schema"].rsplit("/", 1)[-1] in shapes]


@pytest.mark.parametrize("shape,example", _examples(BROKER, SHAPES))
def test_the_doors_take_and_refuse_what_broker_v1_says(shape, example):
    if example["title"] == "a send call":             # refused a step later: no Connection can list a call of that name
        body = json.loads(next(BROKER.glob("accept-09-*.json")).read_text())["value"]
        assert catalog.fits(body) == ""
        body["calls"][example["value"]["call"]] = next(iter(body["calls"].values()))
        assert catalog.fits(body) != ""
        return
    assert (SHAPES[shape](example["value"]) == "") == (example["verdict"] == "accept"), example["title"]


@pytest.mark.parametrize("path", sorted(IDENTITY.glob("vector-*.json")), ids=lambda p: p.stem)
def test_the_gateways_signed_identity_reads_as_its_contract_says(path):
    v = json.loads(path.read_text())
    got = identity_token.verify(identity_token.load_verify_key(v["public_key"]), v["token"], now=v["now"] + 1)
    assert got == json.loads((IDENTITY / path.name.replace("vector-", "claims-")).read_text())


@pytest.mark.parametrize("path", sorted(IDENTITY.glob("refused-*.json")), ids=lambda p: p.stem)
def test_an_identity_the_contract_refuses_is_refused_for_the_same_reason(path):
    v = json.loads(path.read_text())
    with pytest.raises(identity_token.IdentityError) as e:
        identity_token.verify(identity_token.load_verify_key(v["public_key"]), v["token"], now=v["now"])
    assert e.value.reason == v["reason"], v["what"]


def _kube(tmp_path, api) -> runner.KubeRunner:
    token = tmp_path / "token"
    token.write_text("example")
    return runner.KubeRunner("https://10.128.0.1:443", "tests", str(token), "", client=httpx.Client(transport=httpx.MockTransport(api)))


def test_an_ask_is_the_request_of_e2e_runner_v1(tmp_path):
    sent = []

    def api(req):
        sent.append(json.loads(req.content))
        return httpx.Response(201, json={})
    asked = [p.values[1]["value"] for p in _examples(RUNNER / "golden", {"request"}) if p.values[1]["verdict"] == "accept"]
    assert {a["data"]["op"] for a in asked} == {"create", "delete"}
    for want in asked:
        kube, d = _kube(tmp_path, api), want["data"]
        (kube.ask_create if d["op"] == "create" else kube.ask_delete)(d["id"], d["test_person_ref"])
        assert sent[-1] == want
        schema = json.loads((RUNNER / "e2e-runner.schema.json").read_text())
        jsonschema.validate(sent[-1], {"$ref": "#/$defs/request", "$defs": schema["$defs"]})


@pytest.mark.parametrize("shape,example", _examples(RUNNER / "golden", {"answer"}))
def test_an_answer_is_taken_as_e2e_runner_v1_says(tmp_path, shape, example):
    body = example["value"]
    kube = _kube(tmp_path, lambda req: httpx.Response(200, json=body))
    rid = body["metadata"]["name"].removeprefix("e2e-key-")
    person = body["metadata"]["labels"]["vexa.ai/e2e-person"]
    if example["verdict"] == "accept" and "refused" not in body["data"]:
        assert kube.reply(rid, person) == (4242, "example-key-of-an-invented-account")
        return
    with pytest.raises(Refused) as e:
        kube.reply(rid, person)
    assert e.value.reason == ("e2e_runner_refused" if example["verdict"] == "accept" else "e2e_bad_reply")


# ---- What the Broker asks the Brain
#: each example of it that is taken, by its title. The refused ones are for the form alone: the Brain's side and shared/checks/examples hold them
ASKED = {one["title"]: one["value"] for one in json.loads((BROKER / "asked-of-the-brain.json").read_text()) if one["verdict"] == "accept"}
FEED, HOSTS = "44444444-4444-4444-8444-444444444444", "99999999-9999-4999-8999-999999999999"
ANNA, STRANGER = "22222222-2222-4222-8222-222222222222", "77777777-7777-4777-8777-777777777777"
GRANT, LOGIN = "88888888-8888-4888-8888-888888888888", "abababab-abab-4bab-8bab-abababababab"


def _connections(brain):
    """what runs after the list and its one Connection were read, and the limits that were heard with them"""
    feed = json.loads(ASKED["a Connection whose text can be trusted"]["answers"]["body"]["body"])
    here = brain(catalog.Connections)
    assert here.refresh() == [feed["name"]] and here.get(feed["name"]) == feed and here.node_of(feed["name"]) == FEED
    return limits._said


def _grant(brain, id):
    """the Grant's person, and the states of it"""
    node, states = brain(request.CoreGrantSource).fetch(id, strict=True)
    return node and node["body"]["person"], [fact["body"]["state"] for fact in states]


def _sent(title):
    """node, body and source of the Fact that this example writes"""
    fact = ASKED[title]["asks"]["body"]
    return fact["node"], fact["body"], fact["source"]


#: the examples in the order they are asked in, what the Broker does for them, and what comes of it
ASKS = [
    (["the Connections it may go out through", "a Connection whose text can be trusted"], _connections, ASKED["the Connections it may go out through"]["answers"]["body"]["limits"]),
    (["a Grant and how it stands"], lambda brain: _grant(brain, GRANT), (ANNA, ["active"])),
    (["the Grant of a login kept for a program: its `connection` is an id"], lambda brain: _grant(brain, LOGIN), (ANNA, [])),
    (["a Node that is not there, or is not for the Broker"], lambda brain: _grant(brain, GRANT), (None, [])),
    (["somebody of the team asks by the key that is shared with it"], lambda brain: brain(request.CoreGrantSource).may_use(FEED, ANNA), True),
    (["the same of somebody who is not in the team"], lambda brain: brain(request.CoreGrantSource).may_use(FEED, STRANGER), False),
    (["of a Connection that the Broker does not read"], lambda brain: brain(request.CoreGrantSource).may_use(FEED, ANNA), False),
    (["which Account speaks for the whole Brain", "the hosts a link to a meeting may lead to, as a Package declares them"], lambda brain: brain(link_hosts.LinkHosts).hosts(), ("meet.example",)),
    (["which Account speaks for the whole Brain", "no Package declares such hosts"], lambda brain: brain(link_hosts.LinkHosts).hosts(), ()),
    (["an event came"], lambda brain: brain(CoreFacts).write(*_sent("an event came")), "written"),
    (["the same event once more: it counts as written"], lambda brain: brain(CoreFacts).write(*_sent("the same event once more: it counts as written")), "already"),
    (["somebody connected"], lambda brain: brain(CoreWriter).add_fact(*_sent("somebody connected")), None),
    (["a login kept for a program has expired"], lambda brain: brain(CoreWriter).add_fact(*_sent("a login kept for a program has expired")), None),
]


@pytest.mark.parametrize("titles,do,comes", ASKS, ids=[one[0][-1] for one in ASKS])
def test_the_broker_asks_the_brain_in_these_words_and_takes_its_answers(tmp_path, monkeypatch, titles, do, comes):
    feed, left = json.loads(ASKED["a Connection whose text can be trusted"]["answers"]["body"]["body"]), list(titles)
    monkeypatch.setattr(catalog, "PINS", {feed["name"]: {"host": feed["host"], "key_header": None}})
    monkeypatch.setattr(limits, "_said", {})
    monkeypatch.setattr(link_hosts, "key_id", lambda owner, key: HOSTS)          # how this id is made: test_link_hosts.py
    (tmp_path / "token").write_text("example-token")

    def answer(req):
        one = ASKED[left.pop(0)]
        asks = {"method": req.method, "path": req.url.raw_path.decode(), **({"body": json.loads(req.content)} if req.content else {})}
        assert asks == one["asks"] and req.headers["authorization"] == "Bearer example-token"
        return httpx.Response(one["answers"]["status"], json=one["answers"]["body"])

    def brain(kind):
        """a reader or a writer of the Broker, in front of this Brain"""
        return kind("http://core.example", str(tmp_path / "token"), transport=httpx.MockTransport(answer))
    assert do(brain) == comes
    assert left == []


def test_every_question_of_the_examples_is_one_the_broker_asks():
    assert {title for titles, _, _ in ASKS for title in titles} == set(ASKED)
