"""The contracts' own examples, given to the broker's code: broker.v1 (a request, a stream, a file), gateway-identity.v1 (who is
calling) and e2e-runner.v1 (the ask for a test account and its answer). An example changed on one side only fails here."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import jsonschema
import pytest

from vexa_broker.calls import file, lines, request
from vexa_broker.connections import catalog
from vexa_broker.connections.grants import Refused
from vexa_broker.door import identity_token
from vexa_broker.e2e import runner

ROOT = Path(__file__).resolve().parents[2]
BROKER = ROOT / "brain" / "shared" / "contracts" / "broker.v1" / "golden"
IDENTITY = ROOT / "meetings" / "shared" / "contracts" / "gateway-identity.v1" / "golden"
RUNNER = ROOT / "broker" / "contracts" / "e2e-runner.v1"
SHAPES = {"request": request._shape, "stream": lines.shape, "bytes": file.shape}


def _examples(folder: Path, shapes) -> list:
    all_ = [(p.name, json.loads(p.read_text())) for p in sorted(folder.glob("*.json"))]
    return [pytest.param(d["schema"].rsplit("/", 1)[-1], d, id=name) for name, d in all_ if d["schema"].rsplit("/", 1)[-1] in shapes]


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
