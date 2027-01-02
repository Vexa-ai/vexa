"""e2e/runner.py: the requests the production test-account runner picks up and the answers it leaves, through a fake Kubernetes
API (httpx.MockTransport). No network, no cluster.
"""
from __future__ import annotations

import base64
import json

import httpx
import pytest

from vexa_broker.e2e import runner as er
from vexa_broker.connections.grants import Failed, Refused

NS = "vexa-test-accounts-io"
TP = "22222222-2222-4222-8222-222222222222"
RID = "0123456789abcdef0123456789abcdef"
KEY = "vx-fixture-key-not-real"
TOKEN = "fixture-token-not-real"


def b64(s):
    return base64.b64encode(s.encode()).decode()


class Api:
    def __init__(self):
        self.seen, self.secrets, self.status = [], {}, {}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.seen.append((req.method, req.url.path, req.headers.get("authorization"),
                          json.loads(req.content) if req.content else None))
        if (req.method, req.url.path) in self.status:
            return httpx.Response(self.status[(req.method, req.url.path)], json={"kind": "Status"})
        if req.method == "POST" and req.url.path == "/api/v1/namespaces/%s/configmaps" % NS:
            return httpx.Response(201, json={"kind": "ConfigMap"})
        name = req.url.path.rsplit("/", 1)[-1]
        if req.method == "GET":
            s = self.secrets.get(name)
            return httpx.Response(200, json=s) if s else httpx.Response(404, json={"kind": "Status"})
        if req.method == "DELETE":
            return httpx.Response(200 if self.secrets.pop(name, None) else 404, json={"kind": "Status"})
        return httpx.Response(405)


@pytest.fixture
def kube(tmp_path):
    tok = tmp_path / "token"
    tok.write_text(TOKEN + "\n")
    api = Api()
    r = er.KubeRunner("https://10.128.0.1:443", NS, str(tok), str(tmp_path / "ca.crt"),
                      client=httpx.Client(transport=httpx.MockTransport(api)))
    return r, api, tok


def answer(data, person=TP, **labels):
    lab = {"vexa.ai/e2e-answer": "v1", "vexa.ai/e2e-person": person}
    lab.update(labels)
    return {"kind": "Secret", "metadata": {"name": "e2e-key-" + RID, "labels": lab}, "data": data}


def test_a_create_request_is_exactly_the_runners_shape(kube):
    r, api, _ = kube
    r.ask_create(RID, TP)
    method, path, auth, body = api.seen[-1]
    assert (method, path, auth) == ("POST", "/api/v1/namespaces/%s/configmaps" % NS, "Bearer " + TOKEN)
    assert body == {"apiVersion": "v1", "kind": "ConfigMap",
                    "metadata": {"name": "e2e-req-" + RID, "labels": {"vexa.ai/e2e-request": "v1"}},
                    "data": {"id": RID, "op": "create", "test_person_ref": TP}}


def test_a_delete_request_names_the_test_person(kube):
    r, api, _ = kube
    r.ask_delete(RID, TP)
    assert api.seen[-1][3]["data"] == {"id": RID, "op": "delete", "test_person_ref": TP}


def test_the_same_ask_again_is_the_same_request(kube):
    r, api, _ = kube
    api.status[("POST", "/api/v1/namespaces/%s/configmaps" % NS)] = 409
    r.ask_create(RID, TP)                                              # already made under this id


@pytest.mark.parametrize("st,err", [(403, Refused), (422, Refused), (401, Failed), (429, Failed), (500, Failed), (503, Failed)])
def test_an_ask_not_taken(kube, st, err):
    r, api, _ = kube
    api.status[("POST", "/api/v1/namespaces/%s/configmaps" % NS)] = st
    with pytest.raises(err):
        r.ask_create(RID, TP)


@pytest.mark.parametrize("rid,ref", [("0123", TP), (RID.upper(), TP), (RID, "Owner"), (RID, TP + "-x" * 20), (RID, "")])
def test_only_its_own_ids_go_out(kube, rid, ref):
    r, api, _ = kube
    with pytest.raises(Refused):
        r.ask_create(rid, ref)
    assert api.seen == []


def test_no_answer_yet(kube):
    r, api, _ = kube
    assert r.reply(RID, TP) is None
    assert [s[0] for s in api.seen] == ["GET"]


def test_an_answer_is_read_and_deleted_at_once(kube):
    r, api, _ = kube
    api.secrets["e2e-key-" + RID] = answer({"key": b64(KEY), "user_id": b64("4242")})
    assert r.reply(RID, TP) == (4242, KEY)
    assert [(s[0], s[1]) for s in api.seen] == [("GET", "/api/v1/namespaces/%s/secrets/e2e-key-%s" % (NS, RID)),
                                                ("DELETE", "/api/v1/namespaces/%s/secrets/e2e-key-%s" % (NS, RID))]
    assert api.secrets == {}


def test_a_refusal_is_deleted_and_refused(kube):
    r, api, _ = kube
    api.secrets["e2e-key-" + RID] = answer({"refused": b64("a live account already exists")})
    with pytest.raises(Refused) as e:
        r.reply(RID, TP)
    assert e.value.reason == "e2e_runner_refused" and api.secrets == {}


@pytest.mark.parametrize("doc", [
    answer({"key": b64(KEY), "user_id": b64("4242"), "extra": b64("x")}),
    answer({"key": b64(KEY)}),
    answer({"key": b64(KEY), "user_id": b64("0")}),
    answer({"key": b64(KEY), "user_id": b64("-1")}),
    answer({"key": b64(KEY), "user_id": b64("42 ")}),
    answer({"key": b64("short"), "user_id": b64("4242")}),
    answer({"key": b64("has space in it"), "user_id": b64("4242")}),
    answer({"key": "%%%not-base64", "user_id": b64("4242")}),
    answer({"key": b64(KEY), "user_id": b64("4242")}, person="33333333-3333-4333-8333-333333333333"),
    answer({"key": b64(KEY), "user_id": b64("4242")}, **{"vexa.ai/e2e-answer": "v2"}),
    {"kind": "Secret", "metadata": {"name": "e2e-key-" + RID}, "data": {"key": b64(KEY), "user_id": b64("4242")}},
    {"kind": "Secret", "metadata": {"name": "e2e-key-" + RID, "labels": {"vexa.ai/e2e-answer": "v1"}},     # no person label
     "data": {"key": b64(KEY), "user_id": b64("4242")}},
    answer({"key": b64(KEY), "user_id": b64("4242"), "pad": b64("x" * 70000)}),                             # past MAX_BODY
    {"kind": "Secret"},
])
def test_anything_but_an_answer_is_refused_and_still_deleted(kube, doc):
    r, api, _ = kube
    api.secrets["e2e-key-" + RID] = doc
    with pytest.raises(Refused) as e:
        r.reply(RID, TP)
    assert e.value.reason == "e2e_bad_reply" and api.secrets == {}


def test_a_delete_that_fails_still_answers(kube):
    r, api, _ = kube
    api.secrets["e2e-key-" + RID] = answer({"key": b64(KEY), "user_id": b64("4242")})
    api.status[("DELETE", "/api/v1/namespaces/%s/secrets/e2e-key-%s" % (NS, RID))] = 500
    assert r.reply(RID, TP) == (4242, KEY)                             # the runner's 10-minute tidy deletes it


def test_the_token_is_read_at_each_call(kube):
    r, api, tok = kube
    r.ask_create(RID, TP)
    tok.write_text("rotated-fixture-token")
    r.ask_create(RID, TP)
    assert [s[2] for s in api.seen] == ["Bearer " + TOKEN, "Bearer rotated-fixture-token"]


def test_no_token_is_failed_not_refused(kube):
    r, api, tok = kube
    tok.unlink()
    with pytest.raises(Failed):
        r.ask_create(RID, TP)


def test_the_key_and_token_are_in_no_log_line(kube, capsys):
    r, api, _ = kube
    api.secrets["e2e-key-" + RID] = answer({"key": b64(KEY), "user_id": b64("424242424")})
    api.status[("DELETE", "/api/v1/namespaces/%s/secrets/e2e-key-%s" % (NS, RID))] = 500
    r.reply(RID, TP)
    api.status[("POST", "/api/v1/namespaces/%s/configmaps" % NS)] = 403
    with pytest.raises(Refused):
        r.ask_create(RID, TP)
    out = capsys.readouterr()
    for s in (KEY, TOKEN, RID, "424242424", TP):
        assert s not in out.out + out.err


def test_from_env():
    assert er.from_env(None, {}) is None
    r = er.from_env(None, {"VEXA_BROKER_E2E_NAMESPACE": NS, "KUBERNETES_SERVICE_HOST": "10.128.0.1",
                           "KUBERNETES_SERVICE_PORT": "443"})
    assert (r.base, r.ns, r.token_file, r.ca_file) == ("https://10.128.0.1:443", NS, er.TOKEN_FILE, er.CA_FILE)
    r = er.from_env(None, {"VEXA_BROKER_E2E_NAMESPACE": NS, "KUBERNETES_SERVICE_HOST": "fd00::1",
                           "VEXA_BROKER_E2E_TOKEN_FILE": "/var/run/secrets/e2e/token"})
    assert r.base == "https://[fd00::1]:443" and r.token_file == "/var/run/secrets/e2e/token"
    for env in ({"VEXA_BROKER_E2E_NAMESPACE": NS},
                {"VEXA_BROKER_E2E_NAMESPACE": "Bad_NS", "KUBERNETES_SERVICE_HOST": "10.128.0.1"},
                {"VEXA_BROKER_E2E_NAMESPACE": NS, "KUBERNETES_SERVICE_HOST": "evil.example/x"},
                {"VEXA_BROKER_E2E_NAMESPACE": NS, "KUBERNETES_SERVICE_HOST": "10.128.0.1", "KUBERNETES_SERVICE_PORT": "0"}):
        with pytest.raises(ValueError):
            er.from_env(None, env)
